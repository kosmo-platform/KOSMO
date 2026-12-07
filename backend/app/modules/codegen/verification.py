"""Sandboxed verification for generated code.

Generated projects are untrusted. This module runs the deterministic verification
toolchain inside disposable containers without backend secrets or Docker access.
When migrations are present, the containers join an internal-only network with a
disposable PostgreSQL sidecar; otherwise they run without network access. The host
only orchestrates the containers and reads their logs.
"""

from __future__ import annotations

import contextlib
import logging
import posixpath
import secrets
import shlex
import tempfile
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy.engine import make_url

from app.core.config import settings
from app.modules.codegen.db_profiles import resolve_db_engine
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.strategies._container_runtime import (
    RuntimeEnvironment,
    build_container_config,
    ensure_runner_image,
)

logger = logging.getLogger("codegen.verification")

VERIFICATION_TIMEOUT_SECONDS = 600
MAX_LOG_TAIL = 800

_ALLOWED_SANDBOX_ENV_NAMES: frozenset[str] = frozenset(
    {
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
        "UV_CACHE_DIR",
        "RUFF_CACHE_DIR",
        "PLAYWRIGHT_BROWSERS_PATH",
        "NODE_PATH",
        "NODE_ENV",
        "CI",
    }
)


def _is_python_binary(binary: str) -> bool:
    name = Path(binary).name.lower()
    return name.startswith("python") or "/.venv/" in binary.replace("\\", "/")


def _is_ruff_command(command: Sequence[str]) -> bool:
    if not command:
        return False
    if Path(command[0]).name.lower().startswith("ruff"):
        return True
    return len(command) >= 3 and command[1:3] == ["-m", "ruff"]


class DatabaseSandbox(Protocol):
    """Contrato común para sandboxes efímeros de BD (SQLite / PostgreSQL)."""

    network_name: str | None
    database_url: str
    dev_database_url: str

    def start(self) -> DatabaseSandbox: ...
    def reset_verify_database(self) -> None: ...
    def reset_dev_database(self) -> None: ...
    def attach_container(self, container: Any) -> None: ...
    def close(self) -> None: ...


class SqliteSandbox:
    """SQLite efímero y aislado para validar migraciones, pytest y E2E sin red."""

    def __init__(self, task: CodegenTask, *, container_mode: bool | None = None) -> None:
        self.task = task
        self.container_mode = (
            settings.codegen_strategy.strip().lower() in ("container", "docker")
            if container_mode is None
            else bool(container_mode)
        )
        self.network_name: str | None = None
        self.database_url = ""
        self.dev_database_url = ""
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None

    def start(self) -> SqliteSandbox:
        if self.container_mode:
            # Cada contenedor Docker tiene su propio tmpfs en /tmp (RAM pura y sin tocar /workspace).
            self.database_url = "sqlite:////tmp/kosmo_verify.db"
            self.dev_database_url = "sqlite:////tmp/kosmo_dev.db"
            return self
        self._temp_dir = tempfile.TemporaryDirectory(
            prefix=f"kosmo-sqlite-{self.task.run_id[:8] or 'run'}-"
        )
        root = Path(self._temp_dir.name)
        self.database_url = f"sqlite:///{(root / 'verify.db').as_posix()}"
        self.dev_database_url = f"sqlite:///{(root / 'dev.db').as_posix()}"
        return self

    @staticmethod
    def _unlink_sqlite_files(raw_url: str) -> None:
        if not raw_url.startswith("sqlite"):
            return
        db_name = make_url(raw_url).database or ""
        if not db_name or db_name == ":memory:":
            return
        base = Path(db_name)
        for suffix in ("", "-wal", "-shm"):
            with contextlib.suppress(OSError):
                Path(f"{base}{suffix}").unlink(missing_ok=True)

    def reset_verify_database(self) -> None:
        if not self.container_mode:
            self._unlink_sqlite_files(self.database_url)

    def reset_dev_database(self) -> None:
        if self.container_mode:
            task_process = getattr(self.task, "process", None)
            container = getattr(task_process, "container", None)
            if container is not None:
                with contextlib.suppress(Exception):
                    container.exec_run(
                        ["sh", "-c", "rm -f /tmp/kosmo_dev.db /tmp/kosmo_dev.db-wal /tmp/kosmo_dev.db-shm"]
                    )
            return
        self._unlink_sqlite_files(self.dev_database_url)

    def attach_container(self, container: Any) -> None:
        return None

    def close(self) -> None:
        if self._temp_dir is not None:
            with contextlib.suppress(OSError):
                self._temp_dir.cleanup()
            self._temp_dir = None


class PostgresSandbox:
    """PostgreSQL efímero para validar migraciones y tests generados."""

    def __init__(self, task: CodegenTask) -> None:
        self.task = task
        self.client = None
        self.network = None
        self.container = None
        self.network_name = ""
        self.container_name = ""
        self.database_url = ""
        self.dev_database_url = ""

    def start(self) -> PostgresSandbox:
        self.client = RuntimeEnvironment.get_docker_client()
        suffix = uuid.uuid4().hex[:10]
        self.network_name = f"kosmo-verify-{suffix}"
        try:
            self.network = self.client.networks.create(
                self.network_name,
                driver="bridge",
                internal=True,
                labels={
                    "kosmo_managed": "true",
                    "kosmo_role": "postgres-verifier",
                    "run_id": self.task.run_id,
                    "project_id": self.task.project_id,
                },
            )
            image = settings.codegen_postgres_image
            try:
                self.client.images.get(image)
            except Exception:
                self.client.images.pull(image)
            container_name = f"kosmo-pg-{suffix}"
            verify_password = secrets.token_hex(12)
            dev_password = secrets.token_hex(12)
            self._admin_password = verify_password
            postgres_memory_limit = str(getattr(settings, "codegen_postgres_memory", "768m") or "768m").strip()
            postgres_cpu_limit = float(getattr(settings, "codegen_postgres_cpus", 1.0) or 1.0)
            self.container = self.client.containers.run(
                image=image,
                name=container_name,
                command=[
                    "postgres",
                    "-c", "fsync=off",
                    "-c", "synchronous_commit=off",
                    "-c", "full_page_writes=off",
                    "-c", "checkpoint_timeout=1h",
                    "-c", "max_wal_size=256MB",
                    "-c", "shared_buffers=128MB",
                ],
                detach=True,
                remove=False,
                network=self.network_name,
                environment={
                    "POSTGRES_USER": "postgres",
                    "POSTGRES_PASSWORD": verify_password,
                    "POSTGRES_DB": "kosmo_verify",
                },
                tmpfs={"/var/lib/postgresql/data": "rw,noexec,nosuid,size=384m"},
                mem_limit=postgres_memory_limit,
                nano_cpus=int(postgres_cpu_limit * 1_000_000_000) if postgres_cpu_limit > 0 else None,
                pids_limit=128,
                labels={
                    "kosmo_managed": "true",
                    "kosmo_role": "postgres-verifier",
                    "run_id": self.task.run_id,
                    "project_id": self.task.project_id,
                },
            )
            for _ in range(60):
                # `-h 127.0.0.1` evita falso positivo con el Postgres temporal del
                # docker-entrypoint.sh (que solo escucha por socket Unix durante initdb).
                result = self.container.exec_run(
                    ["pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "kosmo_verify"]
                )
                if result.exit_code == 0:
                    self.container_name = container_name
                    self.database_url = (
                        f"postgresql://postgres:{verify_password}@{container_name}:5432/kosmo_verify"
                    )
                    # En psql, múltiples sentencias en un único `-c` corren en transacción
                    # implícita y CREATE DATABASE falla dentro de una transacción.
                    role_sql = (
                        f"DO $$ BEGIN CREATE USER kosmo_dev WITH PASSWORD '{dev_password}' "
                        "NOSUPERUSER NOCREATEDB NOCREATEROLE; "
                        "EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
                    )
                    dev_db_result = None
                    for _retry in range(4):
                        dev_db_result = self.container.exec_run(
                            [
                                "psql",
                                "-h",
                                "127.0.0.1",
                                "-v",
                                "ON_ERROR_STOP=1",
                                "-U",
                                "postgres",
                                "-d",
                                "postgres",
                                "-c",
                                role_sql,
                                "-c",
                                "CREATE DATABASE kosmo_dev OWNER kosmo_dev;",
                                "-c",
                                "REVOKE ALL ON DATABASE kosmo_verify FROM PUBLIC;",
                            ],
                            environment={"PGPASSWORD": verify_password},
                        )
                        if getattr(dev_db_result, "exit_code", 1) == 0:
                            break
                        time.sleep(0.5)
                    if getattr(dev_db_result, "exit_code", 1) != 0:
                        raw_out = getattr(dev_db_result, "output", b"")
                        err_detail = (
                            raw_out.decode("utf-8", "replace").strip()
                            if isinstance(raw_out, bytes)
                            else str(raw_out or "").strip()
                        )
                        suffix_err = f": {err_detail[-300:]}" if err_detail else ""
                        raise RuntimeError(
                            f"No se pudo crear la base de datos kosmo_dev en PostgresSandbox{suffix_err}"
                        )
                    self.dev_database_url = (
                        f"postgresql://kosmo_dev:{dev_password}@{container_name}:5432/kosmo_dev"
                    )
                    return self
                time.sleep(0.5)
            raise RuntimeError("PostgreSQL de verificación no estuvo disponible")
        except Exception:
            self.close()
            raise

    def _reset_database(self, database: str, *, owner: str | None = None) -> None:
        if self.container is None:
            return
        sql = (
            f"DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public AUTHORIZATION {owner};"
            if owner
            else "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"
        )
        with contextlib.suppress(Exception):
            self.container.exec_run(
                [
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    database,
                    "-c",
                    sql,
                ],
                environment={"PGPASSWORD": getattr(self, "_admin_password", "")},
            )

    def reset_verify_database(self) -> None:
        """Limpia el esquema público de kosmo_verify entre pasadas de verificación."""
        self._reset_database("kosmo_verify")

    def reset_dev_database(self) -> None:
        """Limpia el esquema público de kosmo_dev antes de reintentos de OpenCode."""
        self._reset_database("kosmo_dev", owner="kosmo_dev")

    def attach_container(self, container: Any) -> None:
        """Conecta un contenedor existente a la red interna de PostgresSandbox."""
        if self.network is None or container is None:
            return
        with contextlib.suppress(Exception):
            self.network.connect(container)

    def close(self) -> None:
        if self.container is not None:
            with contextlib.suppress(Exception):
                self.container.remove(force=True)
            self.container = None
        if self.network is not None:
            with contextlib.suppress(Exception):
                self.network.remove()
            self.network = None


def create_db_sandbox(task: CodegenTask, db_engine: str | None = None) -> DatabaseSandbox:
    """Fábrica simple de sandbox de verificación según ``CODEGEN_DB_ENGINE``."""
    resolved = resolve_db_engine(db_engine)
    if resolved == "postgres":
        return PostgresSandbox(task)
    return SqliteSandbox(task)


class SandboxVerifier:
    def __init__(
        self,
        task: CodegenTask,
        checks: Sequence[tuple[str, str, list[str]]],
        *,
        network_name: str | None = None,
        extra_environment: dict[str, str] | None = None,
    ) -> None:
        self.task = task
        self.checks = checks
        self.workspace = task.workspace_dir
        self.network_name = network_name
        self.extra_environment = extra_environment or {}
        self.config = build_container_config(
            task=task,
            image=settings.codegen_container_image,
            cpus=settings.codegen_container_cpus,
            memory=settings.codegen_container_memory,
            workspace_dir=self.workspace,
            is_dood=RuntimeEnvironment.is_inside_docker(),
        )
        self.work_dir = str(self.config.get("working_dir") or "/workspace")
        self._container: Any = None
        self._client: Any = None

    def __enter__(self) -> SandboxVerifier:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def start(self) -> SandboxVerifier:
        """Arranca 1 contenedor sandbox persistente para ejecutar todas las etapas de verificación."""
        if self._container is not None:
            return self
        self._client = RuntimeEnvironment.get_docker_client()
        ensure_runner_image(self._client, settings.codegen_container_image)
        self._container = self._client.containers.run(
            image=settings.codegen_container_image,
            command=[f"sleep {VERIFICATION_TIMEOUT_SECONDS * 6}"],
            entrypoint=["/bin/sh", "-lc"],
            detach=True,
            remove=False,
            working_dir=self.work_dir,
            volumes=self.config.get("volumes") or {},
            environment=self.container_environment(),
            mem_limit=settings.codegen_container_memory,
            shm_size="256m",
            nano_cpus=int(settings.codegen_container_cpus * 1_000_000_000)
            if settings.codegen_container_cpus > 0
            else None,
            network_mode=self.network_name or "none",
            read_only=True,
            tmpfs={"/tmp": "rw,exec,nosuid,nodev"},
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            pids_limit=512,
            user=self.config.get("user"),
            labels={
                "kosmo_managed": "true",
                "kosmo_role": "verifier",
                "run_id": self.task.run_id,
                "project_id": self.task.project_id,
            },
        )
        return self

    def close(self) -> None:
        if self._container is not None:
            with contextlib.suppress(Exception):
                self._container.stop(timeout=2)
            with contextlib.suppress(Exception):
                self._container.remove(force=True)
            self._container = None

    def _container_python(self) -> str:
        backend = self.workspace / "src" / "backend"
        if (backend / ".venv" / "pyvenv.cfg").exists() or (backend / "pyproject.toml").exists():
            # El enlace se repara en run_check antes de ejecutar el comando.
            return posixpath.join(self.work_dir, "src", "backend", ".venv", "bin", "python")
        for relative_python_path in (".venv/bin/python", ".venv/bin/python3"):
            if (backend / relative_python_path).exists():
                return posixpath.join(self.work_dir, "src", "backend", relative_python_path)
        return "python3"

    def _translate_command(self, command: Sequence[str]) -> list[str]:
        if not command:
            return []
        if _is_ruff_command(command):
            rest = command[3:] if len(command) >= 3 and command[1:3] == ["-m", "ruff"] else command[1:]
            return ["ruff", *rest]
        if _is_python_binary(command[0]):
            return [self._container_python(), *command[1:]]
        return list(command)

    def _environment(self) -> dict[str, str]:
        package_cache_volume = str(getattr(settings, "codegen_pkg_cache_volume", "") or "").strip()
        bun_cache = "/kosmo-cache/bun" if package_cache_volume else posixpath.join(self.work_dir.rstrip("/"), ".kosmo", ".bun-cache")
        npm_cache = "/kosmo-cache/npm" if package_cache_volume else "/tmp/npm-cache"
        uv_cache = "/kosmo-cache/uv" if package_cache_volume else "/tmp/uv-cache"
        sandbox_environment = {
            "PATH": "/root/.bun/bin:/root/.local/bin:/usr/local/bin:/usr/bin:/bin",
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
            "BUN_INSTALL_CACHE_DIR": bun_cache,
            "npm_config_cache": npm_cache,
            "UV_CACHE_DIR": uv_cache,
            "RUFF_CACHE_DIR": "/tmp/ruff-cache",
            "PLAYWRIGHT_BROWSERS_PATH": "/opt/playwright",
            "NODE_PATH": "/usr/lib/node_modules",
            "NODE_ENV": "test",
            "CI": "1",
        }
        return {key: value for key, value in sandbox_environment.items() if key in _ALLOWED_SANDBOX_ENV_NAMES}

    def container_environment(self) -> dict[str, str]:
        return {**self._environment(), **self.extra_environment}

    def run_check(self, name: str, check_directory_rel: str, command: Sequence[str]) -> tuple[bool, str]:
        if not (self.workspace / check_directory_rel).exists():
            return True, f"{name}: omitido (directorio {check_directory_rel} no existe)"

        cwd = posixpath.join(self.work_dir, check_directory_rel)
        translated = self._translate_command(command)
        # Reparación determinista del enlace de Python del venv. No hace red ni
        # sincroniza paquetes; solo restaura .venv/bin/python si uv lo omitió.
        repair = (
            "if [ -f pyproject.toml ] && [ ! -x .venv/bin/python ]; then "
            "uv venv --allow-existing --system-site-packages --python /usr/local/bin/python >/dev/null 2>&1 || true; "
            "fi; "
        )
        script = f"cd {shlex.quote(cwd)} && {repair}exec {shlex.join(translated)}"

        check_env = self.container_environment()
        if name == "build frontend":
            check_env["NODE_ENV"] = "production"

        if self._container is not None:
            try:
                exec_result = self._container.exec_run(
                    ["/bin/sh", "-lc", f"timeout {VERIFICATION_TIMEOUT_SECONDS} /bin/sh -lc {shlex.quote(script)}"],
                    environment=check_env,
                    workdir=self.work_dir,
                )
                raw_code = getattr(exec_result, "exit_code", None)
                status_code = 1 if raw_code is None else int(raw_code)
                logs = getattr(exec_result, "output", b"")
                text = logs.decode("utf-8", "replace") if isinstance(logs, bytes) else str(logs)
                if status_code == 124:
                    return False, f"{name}: timeout ({VERIFICATION_TIMEOUT_SECONDS}s)"
                if status_code != 0:
                    return False, text[-MAX_LOG_TAIL:].strip() or f"{name} falló (exit={status_code})"
                return True, ""
            except Exception as error:
                logger.warning("Verificación %s falló en el sandbox: %s", name, error)
                return False, f"{name}: sandbox_failed: {error}"

        try:
            client = RuntimeEnvironment.get_docker_client()
            ensure_runner_image(client, settings.codegen_container_image)
        except Exception as error:
            logger.warning("Verificación %s no disponible: Docker no disponible: %s", name, error)
            return False, f"{name}: sandbox_unavailable: {error}"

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
                environment=check_env,
                mem_limit=settings.codegen_container_memory,
                shm_size="256m",
                nano_cpus=int(settings.codegen_container_cpus * 1_000_000_000)
                if settings.codegen_container_cpus > 0
                else None,
                network_mode=self.network_name or "none",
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
        except Exception as error:
            logger.warning("Verificación %s no pudo iniciar el sandbox: %s", name, error)
            return False, f"{name}: sandbox_start_failed: {error}"
        try:
            result = container.wait(timeout=VERIFICATION_TIMEOUT_SECONDS)
            status_code = int(result.get("StatusCode", 1)) if isinstance(result, dict) else int(result)
            logs = container.logs(stdout=True, stderr=True)
            text = logs.decode("utf-8", "replace") if isinstance(logs, bytes) else str(logs)
            if status_code != 0:
                return False, text[-MAX_LOG_TAIL:].strip() or f"{name} falló (exit={status_code})"
            return True, ""
        except Exception as error:
            logger.warning("Verificación %s falló en el sandbox: %s", name, error)
            return False, f"{name}: sandbox_failed: {error}"
        finally:
            with contextlib.suppress(Exception):
                container.remove(force=True)


def sandbox_environment_names() -> set[str]:
    """Expose the verifier allowlist for tests without instantiating Docker."""
    return set(_ALLOWED_SANDBOX_ENV_NAMES)
