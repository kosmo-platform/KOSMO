"""Estrategia de ejecución en contenedor Docker/Podman (ContainerStrategy).

Aísla la generación de código dentro de un contenedor efímero con las herramientas necesarias
(Node, Bun, uv, opencode). Los archivos se mapean bidireccionalmente mediante un bind mount
del workspace del proyecto.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.modules.codegen.engine import CodegenEngine, OpenCodeEngine
from app.modules.codegen.events import CodegenEvent, error_event, status_event
from app.modules.codegen.parsers import OpenCodeEventParser
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle
from app.modules.codegen.strategies._container_runtime import (
    RuntimeEnvironment,
    build_container_config,
)
from app.modules.codegen.strategies.base import CodegenStrategy

logger = logging.getLogger("kosmo.codegen.container")


class _ContainerProcessAdapter:
    """Adapta el contenedor Docker a la interfaz esperada por task.process para terminación unificada."""

    def __init__(self, container: Any) -> None:
        self.container = container
        self.pid = getattr(container, "id", 0)

    def kill(self) -> None:
        with contextlib.suppress(Exception):
            self.container.stop(timeout=5)
            self.container.remove(force=True)

    def terminate(self) -> None:
        self.kill()


class ContainerStrategy(CodegenStrategy):
    """Ejecuta opencode dentro de un contenedor Docker efímero con aislamiento de recursos."""

    def provision(self, task: CodegenTask) -> RuntimeHandle:
        task.workspace_dir.mkdir(parents=True, exist_ok=True)
        # Verificar conectividad con Docker daemon antes de encolar o proceder
        client = RuntimeEnvironment.get_docker_client()
        image_name = settings.codegen_container_image
        try:
            client.images.get(image_name)
        except Exception:
            runner_dir = Path(__file__).resolve().parent.parent / "runner"
            dockerfile = runner_dir / "Dockerfile"
            if dockerfile.exists():
                try:
                    logger.info("Construyendo imagen runner %s...", image_name)
                    client.images.build(path=str(runner_dir), tag=image_name, rm=True)
                except Exception as build_err:
                    logger.warning("No se pudo auto-construir la imagen %s: %s", image_name, build_err)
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

        if prompt_override is None:
            engine.prepare(handle.workspace_dir, task)
            yield status_event("running", "iniciando contenedor de ejecución...")
        else:
            yield status_event("running", "iniciando contenedor para autocorrección...")

        client = RuntimeEnvironment.get_docker_client()
        try:
            config = build_container_config(
                task=task,
                image=settings.codegen_container_image,
                cpus=settings.codegen_container_cpus,
                memory=settings.codegen_container_memory,
                workspace_dir=handle.workspace_dir,
                is_dood=RuntimeEnvironment.is_inside_docker(),
                prompt_override=prompt_override,
            )
        except ValueError as exc:
            yield error_event("docker_config", str(exc))
            return

        try:
            container = client.containers.run(**config)
        except Exception as exc:
            yield error_event("container_start_failed", f"Error al iniciar el contenedor runner: {exc}")
            return

        handle.container_id = container.id
        adapter = _ContainerProcessAdapter(container)
        task.process = adapter

        yield status_event("running", f"contenedor {container.short_id} en ejecución")

        parser = getattr(engine, "parser", None) or OpenCodeEventParser()

        def emit(ev: CodegenEvent) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, ev)

        def runner() -> None:
            try:
                buffer = ""
                for raw_chunk in container.logs(stream=True, follow=True, stdout=True, stderr=True):
                    text = raw_chunk.decode("utf-8", "replace") if isinstance(raw_chunk, bytes) else str(raw_chunk)
                    buffer += text
                    lines = buffer.split("\n")
                    buffer = lines.pop()
                    for line in lines:
                        clean = line.strip()
                        if not clean:
                            continue
                        for ev in parser.parse_line(clean):
                            emit(ev)
                if buffer.strip():
                    for ev in parser.parse_line(buffer.strip()):
                        emit(ev)

                wait_res = container.wait()
                status_code = (
                    wait_res.get("StatusCode", 0)
                    if isinstance(wait_res, dict)
                    else int(wait_res)
                )
                if status_code == 137:
                    emit(
                        error_event(
                            "container_oom",
                            "El contenedor fue detenido por el sistema debido a agotamiento de memoria RAM (límite de 2.5GB superado).",
                        )
                    )
                elif status_code != 0:
                    err_code, err_msg = OpenCodeEngine._inspect_opencode_diagnostic(
                        task.workspace_dir, status_code, []
                    )
                    emit(error_event(err_code, err_msg))
            except Exception as exc:
                emit(error_event("internal", f"Error en runtime de contenedor: {type(exc).__name__}: {exc}"))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)
                loop.call_soon_threadsafe(done.set)

        future = loop.run_in_executor(None, runner)
        try:
            async with asyncio.timeout(task.timeout_minutes * 60):
                while True:
                    ev = await queue.get()
                    if ev is None:
                        break
                    yield ev
        except TimeoutError:
            adapter.kill()
            yield error_event("timeout", f"Tiempo máximo superado ({task.timeout_minutes} min)")
        finally:
            if not done.is_set():
                drain_task = loop.create_task(self._drain(queue, future))
                drain_task.add_done_callback(lambda t: None)
            adapter.kill()
            task.process = None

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
        if handle.container_id:
            with contextlib.suppress(Exception):
                client = RuntimeEnvironment.get_docker_client()
                cont = client.containers.get(handle.container_id)
                cont.stop(timeout=2)
                cont.remove(force=True)

        if not retain_files:
            shutil.rmtree(handle.workspace_dir, ignore_errors=True)
