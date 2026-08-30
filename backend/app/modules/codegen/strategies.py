"""Capa CodegenStrategy — DÓNDE corre la generación.

Patrón Strategy sobre el ciclo de vida del entorno:
    provision → execute(engine) → collect → cleanup(handle, retain_files)

- LocalStrategy (V1): subprocess en el servidor, workspace bajo GENERATED_CODE_ROOT.
- DockerStrategy / CloudSandboxStrategy: firmas futuras (mismo contrato; el engine
  viaja dentro del entorno — p.ej. OpenCodeEngine dentro del contenedor).

Reglas de seguridad: cleanup(retain_files=False) solo se invoca tras un push exitoso;
kill de procesos con psutil (multiplataforma).
"""
from __future__ import annotations

import asyncio
import shutil
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from app.modules.codegen.engine import CodegenEngine, OpenCodeEngine, kill_process_tree
from app.modules.codegen.events import CodegenEvent, error_event, status_event
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle


class CodegenStrategy(ABC):
    @abstractmethod
    def provision(self, task: CodegenTask) -> RuntimeHandle:
        """Prepara el entorno y devuelve su handle (workspace/proceso/VM)."""

    @abstractmethod
    async def execute(
        self, handle: RuntimeHandle, engine: CodegenEngine, task: CodegenTask
    ) -> AsyncIterator[CodegenEvent]:
        """Ejecuta la generación streameando eventos; único punto que toca al engine."""

    @abstractmethod
    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        """Extrae el resultado del entorno ANTES de destruirlo."""

    @abstractmethod
    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        """Desmonta el entorno (siempre en finally). retain_files=False borra el workspace."""


class LocalStrategy(CodegenStrategy):
    def provision(self, task: CodegenTask) -> RuntimeHandle:
        task.workspace_dir.mkdir(parents=True, exist_ok=True)
        return RuntimeHandle(workspace_dir=task.workspace_dir)

    async def execute(
        self, handle: RuntimeHandle, engine: CodegenEngine, task: CodegenTask
    ) -> AsyncIterator[CodegenEvent]:
        try:
            engine.prepare(handle.workspace_dir, task)
            yield status_event("running", "opencode iniciado")
            timeout = task.timeout_minutes * 60
            try:
                async with asyncio.timeout(timeout):
                    async for ev in engine.run(task):
                        yield ev
            except TimeoutError:
                engine.terminate(task.process)
                yield error_event("timeout", f"Tiempo máximo superado ({task.timeout_minutes} min)")
        finally:
            engine.terminate(task.process)

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        engine: CodegenEngine = OpenCodeEngine()
        return engine.collect(handle.workspace_dir)

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        kill_process_tree(handle.process)
        if not retain_files:
            shutil.rmtree(handle.workspace_dir, ignore_errors=True)


class DockerStrategy(CodegenStrategy):
    """Firma futura: contenedor efímero por tarea con volumen al workspace."""

    def provision(self, task: CodegenTask) -> RuntimeHandle:
        raise NotImplementedError("DockerStrategy no implementada (firma)")

    async def execute(
        self, handle: RuntimeHandle, engine: CodegenEngine, task: CodegenTask
    ) -> AsyncIterator[CodegenEvent]:
        raise NotImplementedError("DockerStrategy no implementada (firma)")
        yield status_event("unused")  # pragma: no cover

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        raise NotImplementedError("DockerStrategy no implementada (firma)")

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        raise NotImplementedError("DockerStrategy no implementada (firma)")


class CloudSandboxStrategy(CodegenStrategy):
    """Firma futura: proveedor genérico de sandbox remoto (upload specs / download artifacts)."""

    def provision(self, task: CodegenTask) -> RuntimeHandle:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")

    async def execute(
        self, handle: RuntimeHandle, engine: CodegenEngine, task: CodegenTask
    ) -> AsyncIterator[CodegenEvent]:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")
        yield status_event("unused")  # pragma: no cover

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        raise NotImplementedError("CloudSandboxStrategy no implementada (firma)")


def strategy_for(kind: str = "local") -> CodegenStrategy:
    if kind == "local":
        return LocalStrategy()
    if kind == "docker":
        return DockerStrategy()
    if kind == "cloud":
        return CloudSandboxStrategy()
    raise ValueError(f"Estrategia desconocida: {kind}")
