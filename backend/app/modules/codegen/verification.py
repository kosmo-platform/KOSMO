"""Sandboxed verification for generated code.

Generated projects are untrusted. This module runs the deterministic verification
toolchain inside a disposable container without backend secrets, Docker access or
network access. The host only orchestrates the container and reads its logs.
"""

from __future__ import annotations

import contextlib
import logging
import posixpath
import shlex
from collections.abc import Sequence
from pathlib import Path

from app.core.config import settings
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.strategies._container_runtime import (
    RuntimeEnvironment,
    build_container_config,
)

logger = logging.getLogger("codegen.verification")

VERIFICATION_TIMEOUT_SECONDS = 600
MAX_LOG_TAIL = 800


def _is_python_binary(binary: str) -> bool:
    name = Path(binary).name.lower()
    return name.startswith("python") or "/.venv/" in binary.replace("\\", "/")


def _is_ruff_command(cmd: Sequence[str]) -> bool:
    if not cmd:
        return False
    if Path(cmd[0]).name.lower().startswith("ruff"):
        return True
    return len(cmd) >= 3 and cmd[1:3] == ["-m", "ruff"]


class SandboxVerifier:
    def __init__(self, task: CodegenTask, checks: Sequence[tuple[str, str, list[str]]]) -> None:
        self.task = task
        self.checks = checks
        self.workspace = task.workspace_dir
        self.config = build_container_config(
            task=task,
            image=settings.codegen_container_image,
            cpus=settings.codegen_container_cpus,
            memory=settings.codegen_container_memory,
            workspace_dir=self.workspace,
            is_dood=RuntimeEnvironment.is_inside_docker(),
        )
        self.work_dir = str(self.config.get("working_dir") or "/workspace")

    def _container_python(self) -> str:
        for rel in (".venv/bin/python", ".venv/bin/python3"):
            if (self.workspace / "src" / "backend" / rel).exists():
                return posixpath.join(self.work_dir, "src", "backend", rel)
        return "python3"

    def _translate_command(self, cmd: Sequence[str]) -> list[str]:
        if not cmd:
            return []
        if _is_ruff_command(cmd):
            rest = cmd[3:] if len(cmd) >= 3 and cmd[1:3] == ["-m", "ruff"] else cmd[1:]
            return ["ruff", *rest]
        if _is_python_binary(cmd[0]):
            return [self._container_python(), *cmd[1:]]
        return list(cmd)

    def _environment(self) -> dict[str, str]:
        return {
            "PATH": "/usr/local/bin:/usr/bin:/bin:/root/.bun/bin",
            "HOME": "/tmp",
            "TMPDIR": "/tmp",
            "TEMP": "/tmp",
            "TMP": "/tmp",
            "XDG_DATA_HOME": "/tmp/.local/share",
            "XDG_CONFIG_HOME": "/tmp/.config",
            "XDG_CACHE_HOME": "/tmp/.cache",
            "XDG_STATE_HOME": "/tmp/.local/state",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "BUN_INSTALL": "/tmp/bun",
            "BUN_INSTALL_CACHE_DIR": "/tmp/bun-cache",
            "npm_config_cache": "/tmp/npm-cache",
            "RUFF_CACHE_DIR": "/tmp/ruff-cache",
            "PLAYWRIGHT_BROWSERS_PATH": "/opt/playwright",
            "NODE_PATH": "/root/.bun/install/cache",
            "NODE_ENV": "test",
            "CI": "1",
        }

    def run_check(self, name: str, cwd_rel: str, cmd: Sequence[str]) -> tuple[bool, str]:
        if not (self.workspace / cwd_rel).exists():
            return True, f"{name}: omitido (directorio {cwd_rel} no existe)"
        try:
            client = RuntimeEnvironment.get_docker_client()
        except Exception as exc:
            logger.warning("Verificación %s no disponible: Docker no disponible: %s", name, exc)
            return False, f"{name}: sandbox_unavailable: {exc}"

        cwd = posixpath.join(self.work_dir, cwd_rel)
        translated = self._translate_command(cmd)
        script = f"cd {shlex.quote(cwd)} && exec {shlex.join(translated)}"
        container = None
        try:
            container = client.containers.run(
                image=settings.codegen_container_image,
                command=[script],
                entrypoint=["/bin/sh", "-lc"],
                detach=True,
                remove=False,
                working_dir=self.work_dir,
                volumes=self.config.get("volumes") or {},
                environment=self._environment(),
                mem_limit=settings.codegen_container_memory,
                shm_size="256m",
                nano_cpus=int(settings.codegen_container_cpus * 1_000_000_000)
                if settings.codegen_container_cpus > 0
                else None,
                network_mode="none",
                read_only=True,
                tmpfs={"/tmp": "rw,exec,nosuid,nodev"},
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                pids_limit=256,
                user=self.config.get("user"),
                labels={
                    "kosmo_managed": "true",
                    "kosmo_role": "verifier",
                    "run_id": self.task.run_id,
                    "project_id": self.task.project_id,
                },
            )
        except Exception as exc:
            logger.warning("Verificación %s no pudo iniciar el sandbox: %s", name, exc)
            return False, f"{name}: sandbox_start_failed: {exc}"
        try:
            result = container.wait(timeout=VERIFICATION_TIMEOUT_SECONDS)
            status_code = int(result.get("StatusCode", 1)) if isinstance(result, dict) else int(result)
            logs = container.logs(stdout=True, stderr=True)
            text = logs.decode("utf-8", "replace") if isinstance(logs, bytes) else str(logs)
            if status_code != 0:
                return False, text[-MAX_LOG_TAIL:].strip() or f"{name} falló (exit={status_code})"
            return True, ""
        except Exception as exc:
            logger.warning("Verificación %s falló en el sandbox: %s", name, exc)
            return False, f"{name}: sandbox_failed: {exc}"
        finally:
            with contextlib.suppress(Exception):
                container.remove(force=True)


def sandbox_environment_names() -> set[str]:
    """Expose the verifier allowlist for tests without instantiating Docker."""
    return {
        "PATH",
        "HOME",
        "TMPDIR",
        "TEMP",
        "TMP",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONUNBUFFERED",
        "BUN_INSTALL",
        "BUN_INSTALL_CACHE_DIR",
        "npm_config_cache",
        "RUFF_CACHE_DIR",
        "PLAYWRIGHT_BROWSERS_PATH",
        "NODE_PATH",
        "NODE_ENV",
        "CI",
    }
