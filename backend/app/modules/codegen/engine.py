"""Capa CodegenEngine — QUIÉN genera el código.

Patrón Adapter (Engine façade): la estrategia no conoce los internals de opencode;
solo prepara el workspace, ejecuta y recolecta. RemoteSandboxEngine queda como firma
reutilizable para sandboxes futuros (mismo Protocol, sin cambios en estrategias/router).

Concurrencia: el runner es SÍNCRONO (subprocess.Popen + readline) y se ejecuta en un
hilo del executor de la estrategia — no depende del transporte de subprocesos de
asyncio (funciona con y sin --reload en Windows/Linux/mac).
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import psutil

from app.core.config import settings
from app.modules.codegen.events import CodegenEvent, error_event
from app.modules.codegen.parsers import EngineEventParser, OpenCodeEventParser
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask
from app.modules.codegen.templates import build_prompt, write_workspace

MAX_FILE_BYTES = 500_000
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache"}
LOCAL_ENV_ALLOWLIST = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TMPDIR",
        "TEMP",
        "TMP",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
    }
)

EmitFn = Callable[[CodegenEvent], None]


class CodegenEngine(Protocol):
    def prepare(self, workspace: Path, task: CodegenTask) -> None: ...

    def run(self, task: CodegenTask, emit: EmitFn, prompt_override: str | None = None) -> None: ...

    def collect(self, workspace: Path) -> CodegenArtifacts: ...

    def terminate(self, process: Any) -> None: ...


def kill_process_tree(process: Any) -> None:
    """Kill multiplataforma (psutil / docker): mata el proceso o contenedor efímero."""
    if process is None:
        return
    if hasattr(process, "kill") and callable(process.kill):
        with contextlib.suppress(Exception):
            process.kill()
    try:
        parent = psutil.Process(process.pid)
        children = parent.children(recursive=True)
        for child in reversed(children):
            child.kill()
        parent.kill()
    except Exception:
        pass


def resolve_binary() -> str | None:
    binary = settings.opencode_binary
    if os.path.isabs(binary) and Path(binary).exists():
        return binary
    return shutil.which(binary)


def _drain_stderr(pipe: Any, sink: list[str]) -> None:
    """Drena stderr en un hilo para evitar deadlocks por pipe lleno (guarda la cola)."""
    try:
        while True:
            raw = pipe.readline()
            if not raw:
                break
            sink.append(raw.decode("utf-8", "replace").strip())
            if len(sink) > 20:
                sink.pop(0)
    except Exception:
        pass


def normalize_opencode_model(provider: str, model: str) -> str:
    """Traduce identificadores internos de KOSMO al formato esperado por OpenCode CLI."""
    p = (provider or "").strip().lower()
    m = (model or "").strip()
    if not p or not m:
        return ""
    if p == "deepseek":
        if m in ("deepseek-chat", "deepseek-v4-flash", "deepseek-flash"):
            return "deepseek/deepseek-flash"
        if m in ("deepseek-reasoner", "deepseek-v4-pro"):
            return "deepseek/deepseek-v4-pro"
    if "/" in m:
        return m
    return f"{p}/{m}"


def resolve_workspace_session_id(workspace: Path) -> str | None:
    """Obtiene la última sesión de OpenCode persistida dentro del workspace."""
    import sqlite3

    home = workspace / ".kosmo" / "opencode-home"
    candidates = (
        home / ".local" / "share" / "opencode" / "opencode.db",
        home / ".config" / "opencode" / "opencode.db",
    )
    for db_path in candidates:
        if not db_path.exists():
            continue
        try:
            with sqlite3.connect(str(db_path)) as conn:
                cur = conn.cursor()
                folder_pattern = f"%{workspace.name}%"
                cur.execute(
                    "SELECT id FROM session WHERE directory LIKE ? OR directory = '/workspace' "
                    "ORDER BY time_updated DESC LIMIT 1",
                    (folder_pattern,),
                )
                row = cur.fetchone()
                if row and row[0]:
                    return str(row[0])
        except Exception:
            continue
    return None


class OpenCodeEngine:
    """V1 — opencode one-shot: `opencode run --format json --dir <ws> --auto <prompt>`.

    El formato NDJSON se adapta con un `EngineEventParser` inyectable (default
    `OpenCodeEventParser`): un motor futuro solo cambia el parser, nunca el contrato.
    """

    def __init__(self, binary: str | None = None, parser: EngineEventParser | None = None) -> None:
        self.binary = binary or resolve_binary() or settings.opencode_binary
        self.parser = parser or OpenCodeEventParser()

    def prepare(self, workspace: Path, task: CodegenTask) -> None:
        write_workspace(workspace, task, task.documents)

    @staticmethod
    def _inspect_opencode_diagnostic(workspace: Path, returncode: int, stderr_tail: list[str]) -> tuple[str, str]:
        """Diagnóstico enriquecido: detecta fallos de saldo, cuota o red de proveedores LLM."""
        err_text = "; ".join(stderr_tail[-20:]).strip()
        home = workspace / ".kosmo" / "opencode-home"
        db_paths = (
            home / ".local" / "share" / "opencode" / "opencode.db",
            Path.home() / ".local" / "share" / "opencode" / "opencode.db",
        )
        for db_path in db_paths:
            try:
                if not db_path.exists():
                    continue
                import sqlite3
                with sqlite3.connect(str(db_path)) as conn:
                    cur = conn.cursor()
                    folder_pattern = f"%{workspace.name}%"
                    if db_path.is_relative_to(home):
                        cur.execute(
                            "SELECT id FROM session WHERE directory LIKE ? OR directory = '/workspace' "
                            "ORDER BY time_updated DESC LIMIT 1",
                            (folder_pattern,),
                        )
                    else:
                        cur.execute(
                            "SELECT id FROM session WHERE directory LIKE ? ORDER BY time_updated DESC LIMIT 1",
                            (folder_pattern,),
                        )
                    row = cur.fetchone()
                    if row:
                        cur.execute(
                            "SELECT data FROM message WHERE session_id = ? ORDER BY time_created DESC LIMIT 1",
                            (row[0],),
                        )
                        msg_row = cur.fetchone()
                        if msg_row and msg_row[0]:
                            msg_data = json.loads(msg_row[0])
                            err_obj = msg_data.get("error")
                            if isinstance(err_obj, dict):
                                err_data = err_obj.get("data") or {}
                                raw_msg = str(err_data.get("message") or err_obj.get("message") or "")
                                status_code = err_data.get("statusCode")
                                if "Insufficient Balance" in raw_msg or status_code == 402:
                                    return (
                                        "insufficient_balance",
                                        "Saldo o créditos insuficientes en el proveedor de IA. Por favor recargue créditos en la plataforma del proveedor para continuar.",
                                    )
                                if "Authentication Fails" in raw_msg or ("invalid" in raw_msg.lower() and "api key" in raw_msg.lower()):
                                    return (
                                        "invalid_api_key",
                                        "Clave de API de IA inválida o rechazada por el proveedor. Por favor verifique su API Key en la configuración.",
                                    )
                                if raw_msg:
                                    return ("provider_error", f"Proveedor de IA: {raw_msg}")
            except Exception:
                continue

        if "Insufficient Balance" in err_text or "402" in err_text:
            return (
                "insufficient_balance",
                "Saldo o créditos insuficientes en el proveedor de IA. Por favor recargue créditos en la plataforma del proveedor para continuar.",
            )
        if "Authentication Fails" in err_text or ("invalid" in err_text.lower() and "api key" in err_text.lower()):
            return (
                "invalid_api_key",
                "Clave de API de IA inválida o rechazada por el proveedor. Por favor verifique su API Key en la configuración.",
            )
        fallback_msg = f"opencode terminó con código {returncode}." + (f" {err_text}" if err_text else "")
        return ("agent_error", fallback_msg)

    def run(self, task: CodegenTask, emit: EmitFn, prompt_override: str | None = None) -> None:
        args = [
            "run",
            "--format", "json",
            "--dir", str(task.workspace_dir),
            "--auto",
            "--print-logs",
        ]
        if prompt_override and task.session_id:
            args[1:1] = ["--session", task.session_id]
        if task.provider and task.model:
            model_flag = normalize_opencode_model(task.provider, task.model)
            if model_flag:
                args = ["--model", model_flag, *args]
        args.append(prompt_override or build_prompt(task))

        # Windows: los shims npm (.cmd/.bat) requieren cmd.exe /c
        if self.binary.lower().endswith((".cmd", ".bat")):
            cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/c", self.binary, *args]
        else:
            cmd = [self.binary, *args]

        env = {
            key: value
            for key, value in os.environ.items()
            if key in LOCAL_ENV_ALLOWLIST or key.startswith("LC_")
        }
        env.update(task.env_extra)
        opencode_home = task.workspace_dir / ".kosmo" / "opencode-home"
        opencode_home.mkdir(parents=True, exist_ok=True)
        env["HOME"] = str(opencode_home)
        env["XDG_DATA_HOME"] = str(opencode_home / ".local" / "share")
        env["XDG_CONFIG_HOME"] = str(opencode_home / ".config")
        env["XDG_CACHE_HOME"] = str(opencode_home / ".cache")
        env["XDG_STATE_HOME"] = str(opencode_home / ".local" / "state")
        skills_path = getattr(settings, "codegen_skills_path", "")
        if skills_path:
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"skills": [skills_path]})
        # Anti-cuelgues: ningún tool call bash puede superar este timeout (ms).
        # Sin esto, un proceso en segundo plano que hereda los pipes del tool
        # (p.ej. uvicorn) deja a opencode esperando EOF para siempre.
        env.setdefault("OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS", "120000")

        proc = subprocess.Popen(
            cmd,
            cwd=str(task.workspace_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        task.process = proc

        # PID en disco: permite matar el proceso huérfano si el backend se reinicia.
        pid_file = task.workspace_dir / ".run.pid"
        try:
            pid_file.write_text(str(proc.pid), encoding="utf-8")
        except OSError:
            pid_file = None

        stderr_tail: list[str] = []
        stderr_thread = threading.Thread(target=_drain_stderr, args=(proc.stderr, stderr_tail), daemon=True)
        stderr_thread.start()

        try:
            if proc.stdout is None:
                return
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                for ev in self.parser.parse_line(line):
                    emit(ev)
            proc.wait()
            stderr_thread.join(timeout=1.0)
            if proc.returncode != 0:
                err_code, err_msg = self._inspect_opencode_diagnostic(task.workspace_dir, proc.returncode, stderr_tail)
                emit(error_event(err_code, err_msg))
        finally:
            task.process = None
            if pid_file is not None:
                with contextlib.suppress(OSError):
                    pid_file.unlink(missing_ok=True)

    def collect(self, workspace: Path) -> CodegenArtifacts:
        files: list[str] = []
        src = workspace / "src"
        if not src.exists():
            return CodegenArtifacts(files=files)
        for path in sorted(src.rglob("*")):
            if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
                files.append(str(path.relative_to(workspace)).replace("\\", "/"))
            except OSError:
                continue
        return CodegenArtifacts(files=files)

    def terminate(self, process: Any) -> None:
        kill_process_tree(process)


class RemoteSandboxEngine:
    """Firma futura — mismo Protocol que OpenCodeEngine (sin implementar)."""

    def prepare(self, workspace: Path, task: CodegenTask) -> None:
        raise NotImplementedError("RemoteSandboxEngine.prepare no implementado")

    def run(self, task: CodegenTask, emit: EmitFn) -> None:
        raise NotImplementedError("RemoteSandboxEngine.run no implementado")

    def collect(self, workspace: Path) -> CodegenArtifacts:
        raise NotImplementedError("RemoteSandboxEngine.collect no implementado")

    def terminate(self, process: Any) -> None:
        raise NotImplementedError("RemoteSandboxEngine.terminate no implementado")
