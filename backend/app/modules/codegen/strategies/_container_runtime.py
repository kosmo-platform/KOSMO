"""Módulo interno: utilidades de runtime para ContainerStrategy.

Gestiona la detección del SO anfitrión, resolución de sockets y volúmenes Docker (incluido
soporte Docker-out-of-Docker / DooD), y la construcción de especificaciones de contenedores.
NO es API pública; solo debe consumirse desde `app.modules.codegen.strategies.container`.
"""
from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Literal

from app.core.config import settings
from app.core.provider_catalog import LLM_PROVIDERS
from app.modules.codegen.engine import build_prompt, normalize_opencode_model
from app.modules.codegen.schemas import CodegenTask

logger = logging.getLogger("kosmo.codegen.container")

CONTAINER_API_KEY_ENV_NAMES = frozenset(
    {
        *LLM_PROVIDERS,
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY",
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GROQ_API_KEY",
    }
)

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
        # En DooD, si se especificó host_root explícito (p.ej. bind mount del host)
        host_root = host_workspace_root or os.environ.get("CODEGEN_HOST_WORKSPACE_ROOT")
        if host_root:
            # A dedicated Docker daemon sees /workspaces too. Preserve the user /
            # project hierarchy, and bind only the project's workspace to its runner.
            generated_root = os.environ.get("GENERATED_CODE_ROOT")
            relative = (
                resolved_path.relative_to(Path(generated_root).resolve()).as_posix()
                if generated_root
                else resolved_path.name
            )
            host_path = f"{host_root.rstrip('/')}/{relative}"
            return {
                host_path: {
                    "bind": "/workspace",
                    "mode": "rw",
                }
            }

        # En DooD sin host_root explícito, montar el volumen Docker compartido
        docker_vol = _detect_docker_volume(resolved_path) or "kosmo_generated_projects"
        gen_root = os.environ.get("GENERATED_CODE_ROOT", "/workspaces").rstrip("/")
        resolved_str = str(resolved_path).replace("\\", "/")
        resolved_posix = resolved_str[2:] if re.match(r"^[a-zA-Z]:", resolved_str) else resolved_str

        if resolved_posix.startswith(gen_root) or resolved_str.startswith(gen_root):
            return {
                docker_vol: {
                    "bind": gen_root,
                    "mode": "rw",
                }
            }

        host_path = docker_vol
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
    prompt_override: str | None = None,
) -> dict[str, Any]:
    """Construye el diccionario de parámetros para docker.containers.run()."""
    volumes = resolve_volume_binding(
        workspace_dir=workspace_dir,
        is_dood=is_dood,
        host_workspace_root=host_workspace_root,
    )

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

    if task.api_keys:
        for k, v in task.api_keys.items():
            if k in CONTAINER_API_KEY_ENV_NAMES and k not in FORBIDDEN_ENV_KEYS:
                env[k] = str(v)

    env.setdefault("OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS", "120000")
    env.setdefault("HOME", "/tmp")
    env.setdefault("XDG_DATA_HOME", "/tmp/.local/share")
    env.setdefault("XDG_CONFIG_HOME", "/tmp/.config")
    env.setdefault("XDG_STATE_HOME", "/tmp/.local/state")
    env.setdefault("PATH", "/root/.bun/bin:/root/.local/bin:/usr/local/bin:/usr/bin:/bin")

    skills_path = getattr(settings, "codegen_skills_path", "")
    if skills_path:
        import json
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"skills": [skills_path]})

    command = [
        "run",
        "--format", "json",
        "--dir", work_dir,
        "--auto",
        "--print-logs",
    ]
    if task.provider and task.model:
        model_flag = normalize_opencode_model(task.provider, task.model)
        if model_flag:
            command = ["--model", model_flag, *command]
        else:
            command = ["--model", f"{task.provider}/{task.model}", *command]

    command.append(prompt_override or build_prompt(task))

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

    # En Linux no-DooD, pasar uid:gid para preservar permisos en los archivos generados
    current_os = RuntimeEnvironment.get_os()
    if current_os == "linux" and not is_dood and hasattr(os, "getuid") and hasattr(os, "getgid"):
        config["user"] = f"{os.getuid()}:{os.getgid()}"

    return config
