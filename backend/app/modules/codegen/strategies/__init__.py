"""Capa CodegenStrategy — DÓNDE corre la generación.

Patrón Strategy sobre el ciclo de vida del entorno:
    provision -> execute(engine) -> collect -> cleanup(handle, retain_files)
"""
from __future__ import annotations

from .base import CodegenStrategy
from .cloud import CloudSandboxStrategy
from .local import LocalStrategy

try:
    from .container import ContainerStrategy
    DockerStrategy = ContainerStrategy
except ImportError:
    class DockerStrategy(CodegenStrategy):  # type: ignore[no-redef]
        def provision(self, task):
            raise NotImplementedError("DockerStrategy no implementada")
        async def execute(self, handle, engine, task):
            raise NotImplementedError("DockerStrategy no implementada")
        def collect(self, handle):
            raise NotImplementedError("DockerStrategy no implementada")
        def cleanup(self, handle, retain_files=True):
            raise NotImplementedError("DockerStrategy no implementada")
    ContainerStrategy = DockerStrategy  # type: ignore[misc]


_STRATEGY_MAP: dict[str, type[CodegenStrategy]] = {
    "local": LocalStrategy,
    "container": ContainerStrategy,
    "docker": ContainerStrategy,
    "cloud": CloudSandboxStrategy,
}


def strategy_for(kind: str = "container") -> CodegenStrategy:
    target = (kind or "container").strip().lower()
    cls = _STRATEGY_MAP.get(target)
    if cls is None:
        raise ValueError(f"Estrategia desconocida: {kind}")
    return cls()


__all__ = [
    "CloudSandboxStrategy",
    "CodegenStrategy",
    "ContainerStrategy",
    "DockerStrategy",
    "LocalStrategy",
    "strategy_for",
]
