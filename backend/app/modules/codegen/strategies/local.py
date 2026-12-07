"""Estrategia de ejecución local (V1): subprocess en el host."""
from __future__ import annotations

import asyncio
import contextlib
import shutil
from collections.abc import AsyncIterator
from typing import Any

from app.modules.codegen.engine import CodegenEngine, OpenCodeEngine
from app.modules.codegen.events import CodegenEvent, error_event, status_event
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle
from app.modules.codegen.strategies.base import CodegenStrategy


class LocalStrategy(CodegenStrategy):
    def provision(self, task: CodegenTask) -> RuntimeHandle:
        task.workspace_dir.mkdir(parents=True, exist_ok=True)
        return RuntimeHandle(workspace_dir=task.workspace_dir)

    async def execute(
        self,
        handle: RuntimeHandle,
        engine: CodegenEngine,
        task: CodegenTask,
        prompt_override: str | None = None,
    ) -> AsyncIterator[CodegenEvent]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[CodegenEvent | None] = asyncio.Queue()
        done = asyncio.Event()

        def emit(codegen_event: CodegenEvent) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, codegen_event)

        def runner() -> None:
            try:
                engine.run(task, emit, prompt_override=prompt_override)
            except Exception as exc:  # el runner nunca debe morir sin señalizar
                emit(error_event("internal", f"{type(exc).__name__}: {exc}"))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)
                loop.call_soon_threadsafe(done.set)

        if prompt_override is None:
            engine.prepare(handle.workspace_dir, task)
            yield status_event("running", "opencode iniciado")
        else:
            yield status_event("running", "opencode iniciado para autocorrección")

        future = loop.run_in_executor(None, runner)
        try:
            async with asyncio.timeout(task.timeout_minutes * 60):
                while True:
                    codegen_event = await queue.get()
                    if codegen_event is None:
                        break
                    yield codegen_event
        except TimeoutError:
            engine.terminate(task.process)
            yield error_event("timeout", f"Tiempo máximo superado ({task.timeout_minutes} min)")
        finally:
            # El consumidor (pipeline en background) no puede ser cancelado por el
            # cliente. Si aun así se cancela (shutdown del backend), drenar la cola
            # y matar el proceso: nada queda huérfano.
            if not done.is_set():
                drain_task = loop.create_task(self._drain(queue, future))
                drain_task.add_done_callback(lambda _t: None)
            engine.terminate(task.process)

    @staticmethod
    async def _drain(queue: asyncio.Queue[CodegenEvent | None], future: Any) -> None:
        try:
            while True:
                codegen_event = await queue.get()
                if codegen_event is None:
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
