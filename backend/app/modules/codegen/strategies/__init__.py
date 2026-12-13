"""Capa CodegenStrategy — DÓNDE corre la generación.

Patrón Strategy sobre el ciclo de vida del entorno:
    provision -> execute(engine) -> collect -> cleanup(handle, retain_files)
"""
from __future__ import annotations

from .base import CodegenStrategy
from .cloud import CloudSandboxStrategy
from .container import ContainerStrategy
from .local import LocalStrategy

DockerStrategy = ContainerStrategy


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
