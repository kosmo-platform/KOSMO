"""Módulo interno: utilidades de runtime para ContainerStrategy.

Gestiona la detección del SO anfitrión, resolución de sockets y volúmenes Docker (incluido
soporte Docker-out-of-Docker / DooD), y la construcción de especificaciones de contenedores.
NO es API pública; solo debe consumirse desde `app.modules.codegen.strategies.container`.
"""
from __future__ import annotations

import logging
import ntpath
import os
import re
import sys
from pathlib import Path
from typing import Any, Literal

from app.core.config import settings
from app.modules.codegen.engine import (
    OPENCODE_BASH_TIMEOUT_MS,
    build_prompt,
    normalize_opencode_model,
    remediation_variant_args,
)
from app.modules.codegen.schemas import CodegenTask

logger = logging.getLogger("kosmo.codegen.container")

FORBIDDEN_ENV_KEYS = frozenset({
    "DATABASE_URL",
    "DATABASE_URL_SYNC",
    "JWT_SECRET_KEY",
    "SECRET_KEY",
    "POSTGRES_PASSWORD",
    "POSTGRES_USER",
    "POSTGRES_DB",
    "PYTHONHOME",
    "PYTHONPATH",
    "VIRTUAL_ENV",
})


class RuntimeEnvironment:
    """Detecta las propiedades del entorno anfitrión y del daemon de Docker."""

    @staticmethod
    def get_os() -> Literal["windows", "linux", "darwin"]:
        plat = sys.platform.lower()
        if plat.startswith("win"):
            return "windows"
        if plat.startswith("darwin"):
            return "darwin"
        return "linux"

    @staticmethod
    def is_inside_docker() -> bool:
        """Determina si el backend está ejecutándose dentro de un contenedor Docker (DooD)."""
        if os.environ.get("KOSMO_IN_CONTAINER", "").lower() in ("true", "1", "yes"):
            return True
        if Path("/.dockerenv").exists():
            return True
        cgroup = Path("/proc/1/cgroup")
        if cgroup.exists():
            try:
                content = cgroup.read_text(encoding="utf-8", errors="ignore")
                if "docker" in content or "containerd" in content:
                    return True
            except OSError:
                pass
        return False

    @classmethod
    def detect_docker_url(cls) -> str | None:
        """Devuelve la URL del socket Docker adecuada o None para delegar al cliente."""
        env_host = os.environ.get("DOCKER_HOST")
        if env_host:
            return env_host

        if cls.is_inside_docker():
            # Si estamos dentro de un contenedor, el socket suele montarse en /var/run/docker.sock
            sock_path = Path("/var/run/docker.sock")
            if sock_path.exists():
                return "unix:///var/run/docker.sock"

        return None

    @classmethod
    def get_docker_client(cls) -> Any:
        """Inicializa y verifica la conexión con el daemon de Docker.

        Raises:
            RuntimeError si el SDK no está disponible o el daemon no responde.
        """
        try:
            import docker
        except ImportError as exc:
            raise RuntimeError(
                "La librería 'docker' no está instalada en el entorno. "
                "Instálala con 'pip install docker' para utilizar ContainerStrategy."
            ) from exc

        base_url = cls.detect_docker_url()
        try:
            client = (
                docker.DockerClient(base_url=base_url, timeout=5)
                if base_url
                else docker.from_env(timeout=5)
            )
            client.ping()
            return client
        except Exception as exc:
            raise RuntimeError(
                f"No se pudo establecer comunicación con el daemon de Docker: {exc}. "
                "Verifique que el servicio de Docker esté iniciado y que el socket/pipe sea accesible."
            ) from exc


def _detect_docker_volume(container_dir: Path) -> str | None:
    """Detecta el volumen de Docker que respalda el directorio montado en el backend."""
    env_vol = os.environ.get("CODEGEN_DOCKER_VOLUME")
    if env_vol:
        return env_vol

    try:
        mountinfo = Path("/proc/self/mountinfo")
        if mountinfo.exists():
            for line in mountinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                parts = line.split()
                if len(parts) >= 5 and str(container_dir).rstrip("/") in parts[4]:
                    m = re.search(r"/volumes/([^/]+)/_data", line)
                    if m:
                        return m.group(1)
    except Exception:
        pass

    if os.environ.get("KOSMO_IN_CONTAINER"):
        return "kosmo_generated_projects"
    return None


def ensure_runner_image(client: Any, image_name: str) -> None:
    """Garantiza que la imagen runner esté disponible en el daemon Docker activo."""
    try:
        client.images.get(image_name)
        return
    except Exception:
        runner_dir = Path(__file__).resolve().parent.parent / "runner"
        dockerfile = runner_dir / "Dockerfile"
        if dockerfile.exists():
            try:
                logger.info("Construyendo imagen runner %s...", image_name)
                client.images.build(path=str(runner_dir), tag=image_name, rm=True)
            except Exception as build_err:
                logger.warning("No se pudo auto-construir la imagen %s: %s", image_name, build_err)


def resolve_volume_binding(
    workspace_dir: Path,
    is_dood: bool = False,
    host_workspace_root: str | None = None,
) -> dict[str, dict[str, str]]:
    """Resuelve el mapeo de volúmenes entre el host y el contenedor runner (/workspace).

    Args:
        workspace_dir: Ruta local al workspace en el filesystem accesible por el backend.
        is_dood: True si el backend corre dentro de Docker y monta el runner via DooD.
        host_workspace_root: Ruta en el host que corresponde a la carpeta de workspaces.
    """
    resolved_path = workspace_dir.resolve()

    if is_dood:
        host_root = host_workspace_root or os.environ.get("CODEGEN_HOST_WORKSPACE_ROOT")
        if not host_root:
            raise ValueError(
                "CODEGEN_HOST_WORKSPACE_ROOT must be configured in Docker-out-of-Docker mode. "
                "Si usas Docker Compose, recrea el backend con "
                "'docker compose up -d --force-recreate backend' o define la variable "
                "con la ruta del host que corresponde a generated_projects."
            )
        generated_root = (
            os.environ["GENERATED_CODE_ROOT"]
            if "GENERATED_CODE_ROOT" in os.environ
            else getattr(settings, "generated_code_root", "")
        )
        if generated_root:
            try:
                relative = resolved_path.relative_to(Path(generated_root).resolve()).as_posix()
            except ValueError as exc:
                raise ValueError("workspace is outside GENERATED_CODE_ROOT") from exc
        else:
            relative = resolved_path.name
        host_path = (
            ntpath.normpath(
                ntpath.join(host_root.replace("/", "\\"), relative.replace("/", "\\"))
            )
            if re.match(r"^[A-Za-z]:[\\/]", host_root)
            else f"{host_root.rstrip('/')}/{relative}"
        )
        return {
            host_path: {
                "bind": "/workspace",
                "mode": "rw",
            }
        }

    return {
        str(resolved_path): {
            "bind": "/workspace",
            "mode": "rw",
        }
    }


def build_opencode_command(
    task: CodegenTask,
    work_dir: str,
    prompt_override: str | None = None,
) -> list[str]:
    """Construye los argumentos CLI para `opencode` dentro del contenedor."""
    command = [
        "run",
        "--format", "json",
        "--dir", work_dir,
        "--auto",
        "--print-logs",
    ]
    if prompt_override and task.session_id:
        command[1:1] = ["--session", task.session_id]
    model_flag = normalize_opencode_model(task.provider, task.model) if (task.provider and task.model) else ""
    variant_args = remediation_variant_args(model_flag, prompt_override)
    if variant_args:
        # En remediaciones puntuales el diagnóstico ya viene acotado: esfuerzo bajo acelera la corrección.
        command[1:1] = variant_args
    if task.provider and task.model:
        if model_flag:
            command = ["--model", model_flag, *command]
        else:
            command = ["--model", f"{task.provider}/{task.model}", *command]

    command.append(prompt_override or build_prompt(task))
    return command


def build_container_config(
    task: CodegenTask,
    image: str,
    cpus: float,
    memory: str,
    workspace_dir: Path,
    is_dood: bool = False,
    host_workspace_root: str | None = None,
    prompt_override: str | None = None,
) -> dict[str, Any]:
    """Construye el diccionario de parámetros para docker.containers.run()."""
    volumes = resolve_volume_binding(
        workspace_dir=workspace_dir,
        is_dood=is_dood,
        host_workspace_root=host_workspace_root,
    )
    pkg_cache_vol = str(getattr(settings, "codegen_pkg_cache_volume", "") or "").strip()
    if pkg_cache_vol:
        volumes[pkg_cache_vol] = {"bind": "/kosmo-cache", "mode": "rw"}

    # Determinar el directorio de trabajo efectivo en el contenedor runner
    work_dir = "/workspace"
    ws_str = str(workspace_dir.resolve()).replace("\\", "/")
    ws_posix = ws_str[2:] if re.match(r"^[a-zA-Z]:", ws_str) else ws_str
    for target in volumes.values():
        target_bind = target.get("bind", "")
        if target_bind and target_bind != "/workspace":
            if ws_posix.startswith(target_bind):
                work_dir = ws_posix
                break
            if ws_str.startswith(target_bind):
                work_dir = ws_str
                break

    # Filtrar variables de entorno sensibles
    env: dict[str, str] = {}
    for k, v in task.env_extra.items():
        if k not in FORBIDDEN_ENV_KEYS:
            env[k] = str(v)

    env.setdefault("OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS", OPENCODE_BASH_TIMEOUT_MS)
    opencode_home = f"{work_dir.rstrip('/')}/.kosmo/opencode-home"
    env["HOME"] = opencode_home
    env["XDG_DATA_HOME"] = f"{opencode_home}/.local/share"
    env["XDG_CONFIG_HOME"] = f"{opencode_home}/.config"
    env["XDG_CACHE_HOME"] = f"{opencode_home}/.cache"
    env["XDG_STATE_HOME"] = f"{opencode_home}/.local/state"
    env.setdefault("TMPDIR", "/tmp")
    env.setdefault("TMP", "/tmp")
    env.setdefault("TEMP", "/tmp")
    env.setdefault("BUN_INSTALL", "/tmp/.bun")
    if pkg_cache_vol:
        env.setdefault("BUN_INSTALL_CACHE_DIR", "/kosmo-cache/bun")
        env.setdefault("npm_config_cache", "/kosmo-cache/npm")
        env.setdefault("NPM_CONFIG_CACHE", "/kosmo-cache/npm")
        env.setdefault("UV_CACHE_DIR", "/kosmo-cache/uv")
        env.setdefault("PIP_CACHE_DIR", "/kosmo-cache/pip")
    else:
        env.setdefault("BUN_INSTALL_CACHE_DIR", f"{work_dir.rstrip('/')}/.kosmo/.bun-cache")
        env.setdefault("npm_config_cache", "/tmp/npm-cache")
        env.setdefault("NPM_CONFIG_CACHE", "/tmp/npm-cache")
        env.setdefault("UV_CACHE_DIR", "/tmp/uv-cache")
        env.setdefault("PIP_CACHE_DIR", "/tmp/pip-cache")
    env.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/playwright")
    env.setdefault("PATH", "/root/.bun/bin:/root/.local/bin:/usr/local/bin:/usr/bin:/bin")

    skills_path = getattr(settings, "codegen_skills_path", "")
    if skills_path:
        try:
            rel_skills = Path(skills_path).resolve().relative_to(workspace_dir.resolve()).as_posix()
            import json

            env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"skills": [f"{work_dir.rstrip('/')}/{rel_skills}"]})
        except Exception:
            # En contenedor solo /workspace está montado; las skills ya están vendored en .opencode/skills/.
            pass

    command = build_opencode_command(task, work_dir, prompt_override=prompt_override)

    config: dict[str, Any] = {
        "image": image,
        "command": command,
        "volumes": volumes,
        "working_dir": work_dir,
        "environment": env,
        "mem_limit": memory,
        "detach": True,
        "network_mode": "bridge",
        "labels": {
            "kosmo_managed": "true",
            "run_id": task.run_id,
            "project_id": task.project_id,
        },
    }

    if cpus and cpus > 0:
        config["nano_cpus"] = int(cpus * 1_000_000_000)

    config.update(
        {
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges"],
            "pids_limit": 512,
            "shm_size": "256m",
            "read_only": True,
            "tmpfs": {"/tmp": "rw,exec,nosuid,nodev"},
        }
    )

    # En Linux no-DooD, pasar uid:gid para preservar permisos en los archivos generados
    current_os = RuntimeEnvironment.get_os()
    if current_os == "linux" and not is_dood and hasattr(os, "getuid") and hasattr(os, "getgid"):
        config["user"] = f"{os.getuid()}:{os.getgid()}"

    return config


def build_persistent_container_config(
    task: CodegenTask,
    image: str,
    cpus: float,
    memory: str,
    workspace_dir: Path,
    is_dood: bool = False,
    host_workspace_root: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Configuración del contenedor persistente para una corrida completa de OpenCode.

    Se mantiene vivo con `sleep <timeout>` mientras KOSMO invoca `docker exec`
    para la generación inicial y eventuales remediaciones, conservando `/tmp`
    y sin recrear el contenedor entre rondas.
    """
    config = build_container_config(
        task=task,
        image=image,
        cpus=cpus,
        memory=memory,
        workspace_dir=workspace_dir,
        is_dood=is_dood,
        host_workspace_root=host_workspace_root,
    )
    if extra_env:
        env = config.setdefault("environment", {})
        for key, value in extra_env.items():
            if key not in FORBIDDEN_ENV_KEYS and value is not None:
                env[key] = str(value)
    max_sleep = max(600, int(task.timeout_minutes * 60) * 3 + 900)
    config["entrypoint"] = ["/bin/sh", "-lc"]
    config["command"] = [f"sleep {max_sleep}"]
    return config
