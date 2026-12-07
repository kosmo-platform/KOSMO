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
import time
from collections.abc import AsyncIterator
from typing import Any

from app.core.config import settings
from app.modules.codegen.engine import CodegenEngine, OpenCodeEngine
from app.modules.codegen.events import CodegenEvent, error_event, status_event
from app.modules.codegen.parsers import OpenCodeEventParser
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle
from app.modules.codegen.strategies._container_runtime import (
    RuntimeEnvironment,
    build_opencode_command,
    build_persistent_container_config,
    ensure_runner_image,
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
        with contextlib.suppress(Exception):
            self.container.remove(force=True)

    def terminate(self) -> None:
        self.kill()


class ContainerStrategy(CodegenStrategy):
    """Ejecuta opencode dentro de un contenedor Docker efímero con aislamiento de recursos."""

    def provision(self, task: CodegenTask) -> RuntimeHandle:
        task.workspace_dir.mkdir(parents=True, exist_ok=True)
        # Verificar conectividad con Docker daemon antes de encolar o proceder
        client = RuntimeEnvironment.get_docker_client()
        ensure_runner_image(client, settings.codegen_container_image)
        return RuntimeHandle(workspace_dir=task.workspace_dir)

    def _attach_network(self, client: Any, container: Any, network_name: str | None) -> None:
        """Conecta el contenedor runner a una red interna adicional (ej. PostgresSandbox)."""
        if not network_name:
            return
        networks_api = getattr(client, "networks", None)
        if networks_api is None:
            return
        try:
            network = networks_api.get(network_name)
            attrs = getattr(container, "attrs", None)
            attached = (
                attrs.get("NetworkSettings", {}).get("Networks", {})
                if isinstance(attrs, dict)
                else {}
            )
            if isinstance(attached, dict) and network_name in attached:
                return
            network.connect(container.id)
        except Exception as exc:
            if "already exists" not in str(exc).lower():
                raise RuntimeError(f"No se pudo conectar contenedor a red {network_name}: {exc}") from exc

    def _ensure_container(
        self,
        client: Any,
        handle: RuntimeHandle,
        task: CodegenTask,
    ) -> tuple[Any, dict[str, Any]]:
        """Reutiliza el contenedor vivo de la corrida o crea uno persistente nuevo."""
        is_dood = RuntimeEnvironment.is_inside_docker()
        config = build_persistent_container_config(
            task=task,
            image=settings.codegen_container_image,
            cpus=settings.codegen_container_cpus,
            memory=settings.codegen_container_memory,
            workspace_dir=handle.workspace_dir,
            is_dood=is_dood,
            extra_env=handle.extra_env or None,
        )
        if handle.container_id:
            try:
                existing = client.containers.get(handle.container_id)
                existing.reload()
                if getattr(existing, "status", "") == "running":
                    self._attach_network(client, existing, handle.network_name)
                    return existing, config
            except Exception:
                handle.container_id = None
        container = client.containers.run(**config)
        handle.container_id = container.id
        self._attach_network(client, container, handle.network_name)
        return container, config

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
            yield status_event("running", "reutilizando contenedor para autocorrección...")

        if task.cancel_requested:
            yield error_event("cancelled", "Cancelado por el usuario")
            return
        client = RuntimeEnvironment.get_docker_client()
        reused = bool(handle.container_id)
        try:
            container, config = self._ensure_container(client, handle, task)
        except ValueError as exc:
            yield error_event("docker_config", str(exc))
            return
        except Exception as exc:
            yield error_event("container_start_failed", f"Error al iniciar el contenedor runner: {exc}")
            return

        adapter = _ContainerProcessAdapter(container)
        task.process = adapter
        if task.cancel_requested:
            adapter.kill()
            handle.container_id = None
            task.process = None
            yield error_event("cancelled", "Cancelado por el usuario")
            return
        from app.modules.codegen.templates import build_prompt, write_large_prompt_to_file

        work_dir = str(config.get("working_dir") or "/workspace")
        effective_prompt = write_large_prompt_to_file(
            task.workspace_dir, prompt_override or build_prompt(task)
        )
        opencode_cmd = [
            "opencode",
            *build_opencode_command(task, work_dir, prompt_override=effective_prompt),
        ]
        exec_env = config.get("environment") or {}

        action_label = "reutilizado" if (reused and handle.container_id == container.id) else "en ejecución"
        yield status_event("running", f"contenedor {container.short_id} {action_label}")

        parser = getattr(engine, "parser", None) or OpenCodeEventParser()

        def emit(codegen_event: CodegenEvent) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, codegen_event)

        def runner() -> None:
            output_tail: list[str] = []
            run_started_ms = int(time.time() * 1000)

            def handle_output_line(clean: str) -> None:
                emitted = False
                saw_error = False
                for codegen_event in parser.parse_line(clean):
                    if codegen_event.kind == "error":
                        saw_error = True
                    emit(codegen_event)
                    emitted = True
                if not emitted or saw_error:
                    output_tail.append(clean)
                    if len(output_tail) > 40:
                        output_tail.pop(0)

            try:
                exec_created = client.api.exec_create(
                    container.id,
                    opencode_cmd,
                    stdout=True,
                    stderr=True,
                    workdir=work_dir,
                    environment=exec_env,
                )
                exec_id = exec_created["Id"]
                buffer = ""
                for raw_chunk in client.api.exec_start(exec_id, stream=True, demux=False):
                    text = raw_chunk.decode("utf-8", "replace") if isinstance(raw_chunk, bytes) else str(raw_chunk)
                    buffer += text
                    lines = buffer.split("\n")
                    buffer = lines.pop()
                    for line in lines:
                        clean = line.strip()
                        if clean:
                            handle_output_line(clean)
                if buffer.strip():
                    handle_output_line(buffer.strip())

                if task.cancel_requested:
                    return
                inspect_info = client.api.exec_inspect(exec_id)
                status_code = int(inspect_info.get("ExitCode") or 0)
                if status_code == 137:
                    oom_killed = True
                    with contextlib.suppress(Exception):
                        container.reload()
                        oom_killed = bool((container.attrs.get("State") or {}).get("OOMKilled", True))
                    if oom_killed:
                        mem_label = str(getattr(settings, "codegen_container_memory", "2.5g") or "2.5g")
                        emit(
                            error_event(
                                "container_oom",
                                f"El contenedor fue detenido por el sistema debido a agotamiento de memoria RAM (límite de {mem_label} superado).",
                            )
                        )
                    else:
                        emit(
                            error_event(
                                "agent_error",
                                "El proceso de OpenCode fue terminado abruptamente (exit=137 / SIGKILL).",
                            )
                        )
                elif status_code != 0:
                    err_code, err_msg = OpenCodeEngine._inspect_opencode_diagnostic(
                        task.workspace_dir,
                        status_code,
                        output_tail[-25:],
                        session_id=task.session_id,
                        since_ms=run_started_ms,
                        extra_secrets=task.api_keys.values(),
                    )
                    emit(error_event(err_code, err_msg))
            except Exception as exc:
                if task.cancel_requested:
                    return
                emit(error_event("internal", f"Error en runtime de contenedor: {type(exc).__name__}: {exc}"))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)
                loop.call_soon_threadsafe(done.set)

        future = loop.run_in_executor(None, runner)
        timed_out = False
        aborted = False
        try:
            async with asyncio.timeout(task.timeout_minutes * 60):
                while True:
                    codegen_event = await queue.get()
                    if codegen_event is None:
                        break
                    yield codegen_event
        except TimeoutError:
            timed_out = True
            yield error_event("timeout", f"Tiempo máximo superado ({task.timeout_minutes} min)")
        except asyncio.CancelledError:
            aborted = True
            raise
        finally:
            if not done.is_set():
                drain_task = loop.create_task(self._drain(queue, future))
                drain_task.add_done_callback(lambda _t: None)
            if timed_out or aborted or task.cancel_requested:
                adapter.kill()
                handle.container_id = None
            task.process = None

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
        if handle.container_id:
            try:
                client = RuntimeEnvironment.get_docker_client()
                cont = client.containers.get(handle.container_id)
                with contextlib.suppress(Exception):
                    cont.stop(timeout=2)
                with contextlib.suppress(Exception):
                    cont.remove(force=True)
            except Exception:
                pass
            handle.container_id = None

        if not retain_files:
            shutil.rmtree(handle.workspace_dir, ignore_errors=True)
