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
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

import psutil

from app.core.config import settings
from app.core.crypto import redact_secrets
from app.modules.codegen.events import CodegenEvent, error_event
from app.modules.codegen.parsers import EngineEventParser, OpenCodeEventParser
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask
from app.modules.codegen.templates import build_prompt, write_large_prompt_to_file, write_workspace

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
    normalized_provider = (provider or "").strip().lower()
    normalized_model = (model or "").strip()
    if not normalized_provider or not normalized_model:
        return ""
    if normalized_provider == "deepseek":
        if normalized_model in ("deepseek-chat", "deepseek-v4-flash", "deepseek-flash"):
            return "deepseek/deepseek-flash"
        if normalized_model in ("deepseek-reasoner", "deepseek-v4-pro"):
            return "deepseek/deepseek-v4-pro"
    if "/" in normalized_model:
        return normalized_model
    return f"{normalized_provider}/{normalized_model}"


_HTTP_402_RE = re.compile(
    r"(?:\bstatus(?:code)?\s*[:=]\s*402\b|\bhttp/?\d*(?:\.\d+)?\s+402\b|\b402\s+(?:payment|required)\b)",
    re.IGNORECASE,
)
_HTTP_401_RE = re.compile(
    r"(?:\bstatus(?:code)?\s*[:=]\s*401\b|\bhttp/?\d*(?:\.\d+)?\s+401\b)",
    re.IGNORECASE,
)
_AUTH_ERROR_PHRASES = (
    "authentication fails",
    "incorrect api key",
    "invalid x-api-key",
    "api key not valid",
    "api_key_invalid",
    "invalid_api_key",
    "unauthorized api key",
    "your api key has expired",
    "expired api key",
)
_BALANCE_ERROR_PHRASES = (
    "insufficient balance",
    "credit balance is too low",
    "billing hard limit",
)
_MODEL_UNAVAILABLE_PHRASES = (
    "has been deprecated",
    "is deprecated",
    "decommissioned",
    "has been retired",
    "model_not_found",
    "model not found",
    "is not found for api version",
)
# Tope soportado por OpenCode (`MAX_TIMEOUT_MS = 600000`, 10 min) y alineado con SandboxVerifier.
OPENCODE_BASH_TIMEOUT_MS = "600000"


def remediation_variant_args(
    model_flag: str,
    prompt_override: str | None,
    *,
    allow_low: bool = True,
) -> list[str]:
    """Devuelve `--variant low` en remediaciones acotadas cuando `allow_low` está habilitado."""
    import re

    if not prompt_override or not model_flag or not allow_low:
        return []
    lower = model_flag.strip().lower()
    if lower.startswith("deepseek/"):
        return ["--variant", "low"]
    if lower.startswith("openai/"):
        model_id = lower.split("/", 1)[1]
        if re.match(r"^(?:o[1-9]\d*|gpt-(?:[5-9]|\d{2,}))(?:$|[.-])", model_id) and "chat-latest" not in model_id:
            return ["--variant", "low"]
    return []


def _extract_error_status_code(exc: BaseException) -> Any:
    for attr in ("status_code", "code"):
        attr_value = getattr(exc, attr, None)
        if isinstance(attr_value, int):
            return attr_value
    error_response = getattr(exc, "response", None)
    if error_response is not None:
        response_status_code = getattr(error_response, "status_code", None)
        if isinstance(response_status_code, int):
            return response_status_code
    return None


def classify_provider_error(raw_msg: str, status_code: Any = None) -> tuple[str, str] | None:
    msg_lower = (raw_msg or "").lower()
    if (
        status_code == 402
        or any(phrase in msg_lower for phrase in _BALANCE_ERROR_PHRASES)
        or _HTTP_402_RE.search(raw_msg or "")
    ):
        return (
            "insufficient_balance",
            "Saldo o créditos insuficientes en el proveedor de IA. Por favor recargue créditos en la plataforma del proveedor para continuar.",
        )
    if (
        status_code == 401
        or any(phrase in msg_lower for phrase in _AUTH_ERROR_PHRASES)
        or ("invalid" in msg_lower and "api key" in msg_lower)
    ):
        return (
            "invalid_api_key",
            "Clave de API de IA inválida o rechazada por el proveedor. Por favor verifique su API Key en la configuración.",
        )
    if (
        status_code in (404, 410)
        or any(phrase in msg_lower for phrase in _MODEL_UNAVAILABLE_PHRASES)
        or ("deprecated" in msg_lower and "model" in msg_lower)
        or ("does not exist" in msg_lower and "model" in msg_lower and "access" not in msg_lower)
    ):
        return (
            "model_not_found",
            "El modelo seleccionado no está disponible o fue deprecado por el proveedor. Verifica la configuración del agente o selecciona otro modelo.",
        )
    return None


_classify_provider_error = classify_provider_error


def _has_symlink(path: Path, stop_at: Path | None = None) -> bool:
    """True si ``path`` o alguno de sus ancestros (hasta ``stop_at``) es symlink."""
    cur = path
    while True:
        if cur.is_symlink():
            return True
        if stop_at is not None and cur == stop_at:
            return False
        parent = cur.parent
        if parent == cur:
            return False
        cur = parent


def resolve_workspace_session_id(workspace: Path, *, since_ms: int | None = None) -> str | None:
    """Obtiene la última sesión de OpenCode persistida dentro del workspace."""
    import sqlite3

    home = workspace / ".kosmo" / "opencode-home"
    if _has_symlink(home, workspace):
        return None
    candidates = (
        home / ".local" / "share" / "opencode" / "opencode.db",
        home / ".config" / "opencode" / "opencode.db",
    )
    resolved_ws = str(workspace.resolve())
    for db_path in candidates:
        if _has_symlink(db_path, workspace) or not db_path.exists():
            continue
        try:
            with sqlite3.connect(str(db_path)) as conn:
                cur = conn.cursor()
                params: list[Any] = [str(workspace), resolved_ws]
                query = (
                    "SELECT id FROM session "
                    "WHERE (directory = '/workspace' OR directory = ? OR directory = ?)"
                )
                if since_ms is not None:
                    query += " AND time_updated >= ?"
                    params.append(since_ms)
                query += " ORDER BY time_updated DESC LIMIT 1"
                cur.execute(query, params)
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
    def _inspect_opencode_diagnostic(
        workspace: Path,
        returncode: int,
        stderr_tail: list[str],
        *,
        session_id: str | None = None,
        since_ms: int | None = None,
        extra_secrets: Iterable[str] | None = None,
    ) -> tuple[str, str]:
        """Diagnóstico enriquecido: detecta fallos de saldo, cuota o red de proveedores LLM."""
        tail_lines = stderr_tail[-25:]
        err_text = redact_secrets("; ".join(tail_lines[-20:]).strip(), extra_secrets)
        generic_provider_msg = ""
        for raw_line in reversed(tail_lines):
            try:
                parsed = json.loads(raw_line)
            except Exception:
                classified = _classify_provider_error(raw_line, None)
                if classified:
                    return classified
                continue
            if not isinstance(parsed, dict):
                continue
            err_obj = parsed.get("error") or (parsed.get("properties") or {}).get("error")
            if isinstance(err_obj, dict):
                raw_data = err_obj.get("data")
                err_data = raw_data if isinstance(raw_data, dict) else {}
                raw_msg = str(
                    err_data.get("message")
                    or err_obj.get("message")
                    or (raw_data if isinstance(raw_data, str) else "")
                    or ""
                )
                status_code = err_data.get("statusCode") or err_obj.get("statusCode")
                classified = _classify_provider_error(raw_msg, status_code)
                if classified:
                    return classified
                if raw_msg and not generic_provider_msg:
                    generic_provider_msg = redact_secrets(f"Proveedor de IA: {raw_msg}", extra_secrets)

        home = workspace / ".kosmo" / "opencode-home"
        db_paths = (
            home / ".local" / "share" / "opencode" / "opencode.db",
            Path.home() / ".local" / "share" / "opencode" / "opencode.db",
        )
        resolved_ws = str(workspace.resolve())
        for db_path in db_paths:
            try:
                if _has_symlink(db_path, workspace if db_path.is_relative_to(home) else None) or not db_path.exists():
                    continue
                import sqlite3

                with sqlite3.connect(str(db_path)) as conn:
                    cur = conn.cursor()
                    target_session_id = session_id
                    if not target_session_id:
                        params: list[Any] = [str(workspace), resolved_ws]
                        if db_path.is_relative_to(home):
                            query = (
                                "SELECT id FROM session "
                                "WHERE (directory = '/workspace' OR directory = ? OR directory = ?)"
                            )
                        else:
                            query = "SELECT id FROM session WHERE (directory = ? OR directory = ?)"
                        if since_ms is not None:
                            query += " AND time_updated >= ?"
                            params.append(since_ms)
                        query += " ORDER BY time_updated DESC LIMIT 1"
                        cur.execute(query, params)
                        row = cur.fetchone()
                        target_session_id = str(row[0]) if row and row[0] else None
                    if target_session_id:
                        msg_params: list[Any] = [target_session_id]
                        msg_query = "SELECT data FROM message WHERE session_id = ?"
                        if since_ms is not None:
                            msg_query += " AND time_created >= ?"
                            msg_params.append(since_ms)
                        msg_query += " ORDER BY time_created DESC LIMIT 1"
                        cur.execute(msg_query, msg_params)
                        msg_row = cur.fetchone()
                        if msg_row and msg_row[0]:
                            msg_data = json.loads(msg_row[0])
                            err_obj = msg_data.get("error")
                            if isinstance(err_obj, dict):
                                raw_data = err_obj.get("data")
                                err_data = raw_data if isinstance(raw_data, dict) else {}
                                raw_msg = str(
                                    err_data.get("message")
                                    or err_obj.get("message")
                                    or (raw_data if isinstance(raw_data, str) else "")
                                    or ""
                                )
                                status_code = err_data.get("statusCode") or err_obj.get("statusCode")
                                classified = _classify_provider_error(raw_msg, status_code)
                                if classified:
                                    return classified
                                if raw_msg and not generic_provider_msg:
                                    generic_provider_msg = redact_secrets(
                                        f"Proveedor de IA: {raw_msg}", extra_secrets
                                    )
            except Exception:
                continue

        classified = _classify_provider_error(
            err_text,
            402 if _HTTP_402_RE.search(err_text) else (401 if _HTTP_401_RE.search(err_text) else None),
        )
        if classified:
            return classified
        if generic_provider_msg:
            return ("provider_error", generic_provider_msg)
        fallback_msg = f"opencode terminó con código {returncode}." + (f" {err_text}" if err_text else "")
        return ("agent_error", redact_secrets(fallback_msg, extra_secrets))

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
        model_flag = normalize_opencode_model(task.provider, task.model) if (task.provider and task.model) else ""
        variant_args = remediation_variant_args(
            model_flag,
            prompt_override,
            allow_low=getattr(task, "_remediation_use_low_variant", True),
        )
        if variant_args:
            args[1:1] = variant_args
        if model_flag:
            args = ["--model", model_flag, *args]
        raw_prompt = prompt_override or build_prompt(task)
        args.append(write_large_prompt_to_file(task.workspace_dir, raw_prompt))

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
        env.setdefault("OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS", OPENCODE_BASH_TIMEOUT_MS)

        if task.cancel_requested:
            return
        opencode_process = subprocess.Popen(
            cmd,
            cwd=str(task.workspace_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        task.process = opencode_process
        if task.cancel_requested:
            kill_process_tree(opencode_process)
            task.process = None
            return

        # PID en disco: permite matar el proceso huérfano si el backend se reinicia.
        pid_file = task.workspace_dir / ".run.pid"
        try:
            pid_file.write_text(str(opencode_process.pid), encoding="utf-8")
        except OSError:
            pid_file = None

        stderr_tail: list[str] = []
        stderr_thread = threading.Thread(target=_drain_stderr, args=(opencode_process.stderr, stderr_tail), daemon=True)
        stderr_thread.start()
        run_started_ms = int(time.time() * 1000)

        try:
            if opencode_process.stdout is None:
                return
            for raw_line in opencode_process.stdout:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line:
                    continue
                emitted = False
                saw_error = False
                for codegen_event in self.parser.parse_line(line):
                    if codegen_event.kind == "error":
                        saw_error = True
                    emit(codegen_event)
                    emitted = True
                if not emitted or saw_error:
                    stderr_tail.append(line)
                    if len(stderr_tail) > 25:
                        stderr_tail.pop(0)
            opencode_process.wait()
            stderr_thread.join(timeout=1.0)
            if opencode_process.returncode != 0 and not task.cancel_requested:
                err_code, err_msg = self._inspect_opencode_diagnostic(
                    task.workspace_dir,
                    opencode_process.returncode,
                    stderr_tail,
                    session_id=task.session_id,
                    since_ms=run_started_ms,
                    extra_secrets=task.api_keys.values(),
                )
                emit(error_event(err_code, err_msg))
        finally:
            task.process = None
            if pid_file is not None:
                with contextlib.suppress(OSError):
                    pid_file.unlink(missing_ok=True)

    def collect(self, workspace: Path) -> CodegenArtifacts:
        files: list[str] = []
        source_dir = workspace / "src"
        if not source_dir.exists():
            return CodegenArtifacts(files=files)
        for path in sorted(source_dir.rglob("*")):
            if path.is_symlink() or not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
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
