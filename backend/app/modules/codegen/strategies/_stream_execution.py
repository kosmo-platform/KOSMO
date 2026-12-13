"""Helpers compartidos de ejecución por stream y limpieza para estrategias de Codegen."""
from __future__ import annotations

import asyncio
import contextlib
import shutil
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from app.modules.codegen.engine import OpenCodeEngine
from app.modules.codegen.events import CodegenEvent, error_event
from app.modules.codegen.schemas import CodegenArtifacts


async def await_remaining_events_and_worker(
    event_queue: asyncio.Queue[CodegenEvent | None],
    worker_future: Any,
) -> None:
    """Espera los eventos pendientes hasta el centinela `None` y aguarda al hilo trabajador."""
    try:
        while True:
            queued_event = await event_queue.get()
            if queued_event is None:
                break
    finally:
        with contextlib.suppress(Exception):
            await worker_future


async def stream_worker_events_with_timeout(
    *,
    event_queue: asyncio.Queue[CodegenEvent | None],
    completion_event: asyncio.Event,
    worker_future: Any,
    timeout_minutes: int,
    on_finish: Callable[[bool, bool], None],
) -> AsyncIterator[CodegenEvent]:
    """Consume eventos de la cola con timeout y garantiza limpieza sin tareas ni procesos huérfanos."""
    event_loop = asyncio.get_running_loop()
    timed_out = False
    aborted = False
    try:
        async with asyncio.timeout(timeout_minutes * 60):
            while True:
                queued_event = await event_queue.get()
                if queued_event is None:
                    break
                yield queued_event
    except TimeoutError:
        timed_out = True
        yield error_event("timeout", f"Tiempo máximo superado ({timeout_minutes} min)")
    except asyncio.CancelledError:
        aborted = True
        raise
    finally:
        if not completion_event.is_set():
            cleanup_task = event_loop.create_task(
                await_remaining_events_and_worker(event_queue, worker_future)
            )
            cleanup_task.add_done_callback(lambda _completed_task: None)
        on_finish(timed_out, aborted)


def collect_opencode_artifacts(workspace_dir: Path) -> CodegenArtifacts:
    """Recolecta los artefactos generados en el workspace usando OpenCodeEngine."""
    return OpenCodeEngine().collect(workspace_dir)


def remove_workspace_if_not_retained(workspace_dir: Path, *, retain_files: bool) -> None:
    """Elimina el directorio del workspace si `retain_files` es False."""
    if not retain_files:
        shutil.rmtree(workspace_dir, ignore_errors=True)
