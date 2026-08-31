"""Capa CodegenStrategy — DÓNDE corre la generación.

Patrón Strategy sobre el ciclo de vida del entorno:
    provision → execute(engine) → collect → cleanup(handle, retain_files)

- LocalStrategy (V1): subprocess en el servidor, workspace bajo GENERATED_CODE_ROOT.
  Concurrencia: el runner síncrono del engine corre en un hilo del executor; los eventos
  cruzan el puente hilo→async con asyncio.Queue + call_soon_threadsafe (mismo patrón que
  agents/router.py). El event loop de FastAPI nunca se bloquea.
- DockerStrategy / CloudSandboxStrategy: firmas futuras (mismo contrato; el engine
  viaja dentro del entorno — p.ej. OpenCodeEngine dentro del contenedor).

Reglas de seguridad: cleanup(retain_files=False) solo se invoca tras un push exitoso;
kill de procesos con psutil (multiplataforma).
"""
from __future__ import annotations

import asyncio
import contextlib
import shutil
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from app.modules.codegen.engine import CodegenEngine, OpenCodeEngine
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
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[CodegenEvent | None] = asyncio.Queue(maxsize=200)
        done = asyncio.Event()

        def emit(ev: CodegenEvent) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, ev)

        def runner() -> None:
            try:
                engine.run(task, emit)
            except Exception as exc:  # el runner nunca debe morir sin señalizar
                emit(error_event("internal", f"{type(exc).__name__}: {exc}"))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)
                loop.call_soon_threadsafe(done.set)

        engine.prepare(handle.workspace_dir, task)
        yield status_event("running", "opencode iniciado")

        future = loop.run_in_executor(None, runner)
        try:
            async with asyncio.timeout(task.timeout_minutes * 60):
                while True:
                    ev = await queue.get()
                    if ev is None:
                        break
                    yield ev
        except TimeoutError:
            engine.terminate(task.process)
            yield error_event("timeout", f"Tiempo máximo superado ({task.timeout_minutes} min)")
        finally:
            # El consumidor (pipeline en background) no puede ser cancelado por el
            # cliente. Si aun así se cancela (shutdown del backend), drenar la cola
            # y matar el proceso: nada queda huérfano.
            if not done.is_set():
                drain_task = loop.create_task(self._drain(queue, future))
                drain_task.add_done_callback(lambda t: None)
            engine.terminate(task.process)

    @staticmethod
    async def _drain(queue: asyncio.Queue[CodegenEvent | None], future: Any) -> None:
        try:
            while True:
                ev = await queue.get()
                if ev is None:
                    break
        finally:
            with contextlib.suppress(Exception):
                await future

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        engine: CodegenEngine = OpenCodeEngine()
        return engine.collect(handle.workspace_dir)

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        # El proceso se mata vía cancel()/timeout/shutdown (task.process); aquí solo
        # se gestionan los archivos del workspace.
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
