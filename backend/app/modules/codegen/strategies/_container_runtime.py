"""Módulo interno: utilidades de runtime para ContainerStrategy.

Gestiona la detección del SO anfitrión, resolución de sockets y volúmenes Docker (incluido
soporte Docker-out-of-Docker / DooD), y la construcción de especificaciones de contenedores.
NO es API pública; solo debe consumirse desde `app.modules.codegen.strategies.container`.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal

from app.modules.codegen.engine import build_prompt
from app.modules.codegen.schemas import CodegenTask

logger = logging.getLogger("kosmo.codegen.container")

FORBIDDEN_ENV_KEYS = frozenset({
    "DATABASE_URL",
    "DATABASE_URL_SYNC",
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_KEY",
    "SUPABASE_JWT_SECRET",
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
            client = docker.DockerClient(base_url=base_url) if base_url else docker.from_env()
            client.ping()
            return client
        except Exception as exc:
            raise RuntimeError(
                f"No se pudo establecer comunicación con el daemon de Docker: {exc}. "
                "Verifique que el servicio de Docker esté iniciado y que el socket/pipe sea accesible."
            ) from exc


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
        # En DooD, la ruta a montar debe ser la ruta que ve el daemon de Docker en el host
        host_root = host_workspace_root or os.environ.get("CODEGEN_HOST_WORKSPACE_ROOT")
        if host_root:
            # Reemplazar el prefijo del contenedor por el prefijo del host
            host_path = f"{host_root.rstrip('/')}/{resolved_path.name}"
        else:
            host_path = str(resolved_path)
    else:
        host_path = str(resolved_path)

    return {
        host_path: {
            "bind": "/workspace",
            "mode": "rw",
        }
    }


def build_container_config(
    task: CodegenTask,
    image: str,
    cpus: float,
    memory: str,
    workspace_dir: Path,
    is_dood: bool = False,
    host_workspace_root: str | None = None,
) -> dict[str, Any]:
    """Construye el diccionario de parámetros para docker.containers.run()."""
    volumes = resolve_volume_binding(
        workspace_dir=workspace_dir,
        is_dood=is_dood,
        host_workspace_root=host_workspace_root,
    )

    # Filtrar variables de entorno sensibles
    env: dict[str, str] = {}
    for k, v in task.env_extra.items():
        if k not in FORBIDDEN_ENV_KEYS:
            env[k] = str(v)

    if task.api_keys:
        for k, v in task.api_keys.items():
            if k not in FORBIDDEN_ENV_KEYS:
                env[k] = str(v)

    env.setdefault("OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS", "120000")

    command = [
        "run",
        "--format", "json",
        "--dir", "/workspace",
        "--auto",
    ]
    if task.provider and task.model:
        command = ["--model", f"{task.provider}/{task.model}", *command]

    command.append(build_prompt(task))

    config: dict[str, Any] = {
        "image": image,
        "command": command,
        "volumes": volumes,
        "working_dir": "/workspace",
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

    # En Linux no-DooD, pasar uid:gid para preservar permisos en los archivos generados
    current_os = RuntimeEnvironment.get_os()
    if current_os == "linux" and not is_dood and hasattr(os, "getuid") and hasattr(os, "getgid"):
        config["user"] = f"{os.getuid()}:{os.getgid()}"

    return config
