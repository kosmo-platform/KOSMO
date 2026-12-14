"""Estrategia de ejecución local (V1): subprocess en el host."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from app.modules.codegen.engine import CodegenEngine
from app.modules.codegen.events import CodegenEvent, error_event, status_event
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle
from app.modules.codegen.strategies._stream_execution import (
    collect_opencode_artifacts,
    remove_workspace_if_not_retained,
    stream_worker_events_with_timeout,
)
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
        *,
        prepare_workspace: bool | None = None,
        status_message: str | None = None,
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

        should_prepare = (prompt_override is None) if prepare_workspace is None else prepare_workspace
        if should_prepare:
            engine.prepare(handle.workspace_dir, task)
            yield status_event("running", status_message or "opencode iniciado")
        else:
            yield status_event("running", status_message or "opencode iniciado para autocorrección")

        worker_future = loop.run_in_executor(None, runner)
        async for codegen_event in stream_worker_events_with_timeout(
            event_queue=queue,
            completion_event=done,
            worker_future=worker_future,
            timeout_minutes=task.timeout_minutes,
            on_finish=lambda _timed_out, _aborted: engine.terminate(task.process),
        ):
            yield codegen_event

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        return collect_opencode_artifacts(handle.workspace_dir)

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        # El proceso se mata vía cancel()/timeout/shutdown (task.process); aquí solo
        # se gestionan los archivos del workspace.
        remove_workspace_if_not_retained(handle.workspace_dir, retain_files=retain_files)
