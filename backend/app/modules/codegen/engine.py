"""Capa CodegenEngine — QUIÉN genera el código.

Patrón Adapter (Engine façade): la estrategia no conoce los internals de opencode;
solo prepara el workspace, ejecuta y recolecta. DeepAgentsEngine queda como firma
futura (mismo Protocol, sin cambios en estrategias/router).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

import psutil

from app.core.config import settings
from app.modules.codegen.events import CodegenEvent, error_event, event, parse_ndjson
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask
from app.modules.codegen.templates import build_prompt, write_workspace

MAX_FILE_BYTES = 500_000
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache"}


class CodegenEngine(Protocol):
    def prepare(self, workspace: Path, task: CodegenTask) -> None: ...

    async def run(self, task: CodegenTask) -> AsyncIterator[CodegenEvent]: ...

    def collect(self, workspace: Path) -> CodegenArtifacts: ...

    def terminate(self, process: Any) -> None: ...


def kill_process_tree(process: Any) -> None:
    """Kill multiplataforma (psutil): mata el árbol completo del subprocess."""
    if process is None:
        return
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


class OpenCodeEngine:
    """V1 — opencode one-shot: `opencode run --format json -d <ws> --auto <prompt>`."""

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or resolve_binary() or settings.opencode_binary

    def prepare(self, workspace: Path, task: CodegenTask) -> None:
        write_workspace(workspace, task, task.documents)

    async def run(self, task: CodegenTask) -> AsyncIterator[CodegenEvent]:
        args = [
            "run",
            "--format", "json",
            "-d", str(task.workspace_dir),
            "--auto",
        ]
        if task.provider and task.model:
            args = ["--model", f"{task.provider}/{task.model}", *args]
        args.append(build_prompt(task))

        # Windows: los shims npm (.cmd/.bat) requieren cmd.exe /c
        if self.binary.lower().endswith((".cmd", ".bat")):
            cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/c", self.binary, *args]
        else:
            cmd = [self.binary, *args]

        env = {**os.environ, **task.env_extra}
        if settings.codegen_skills_path:
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"skills": [settings.codegen_skills_path]})

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(task.workspace_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        task.process = proc

        try:
            if proc.stdout is None:
                return
            async for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                for ev in parse_ndjson(line):
                    yield ev
            await proc.wait()
            if proc.returncode != 0:
                stderr = (await proc.stderr.read()).decode("utf-8", "replace")[:500] if proc.stderr else ""
                yield error_event("agent_error", f"opencode terminó con código {proc.returncode}. {stderr}")
        finally:
            task.process = None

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


class DeepAgentsEngine:
    """Firma futura — mismo Protocol que OpenCodeEngine (sin implementar)."""

    def prepare(self, workspace: Path, task: CodegenTask) -> None:
        raise NotImplementedError("DeepAgentsEngine.prepare no implementado")

    async def run(self, task: CodegenTask) -> AsyncIterator[CodegenEvent]:
        raise NotImplementedError("DeepAgentsEngine.run no implementado")
        yield event("status", phase="unused")  # pragma: no cover
