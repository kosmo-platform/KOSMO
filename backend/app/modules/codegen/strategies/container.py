"""Estrategia de ejecución en contenedor Docker/Podman (ContainerStrategy).

Aísla la generación de código dentro de un contenedor efímero con las herramientas necesarias
(Node, Bun, uv, opencode). Los archivos se mapean bidireccionalmente mediante un bind mount
del workspace del proyecto.
"""
from __future__ import annotations

import asyncio
import contextlib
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
from app.modules.codegen.strategies._stream_execution import (
    collect_opencode_artifacts,
    remove_workspace_if_not_retained,
    stream_worker_events_with_timeout,
)
from app.modules.codegen.strategies.base import CodegenStrategy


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
        *,
        prepare_workspace: bool | None = None,
        status_message: str | None = None,
    ) -> AsyncIterator[CodegenEvent]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[CodegenEvent | None] = asyncio.Queue()
        done = asyncio.Event()

        should_prepare = (prompt_override is None) if prepare_workspace is None else prepare_workspace
        if should_prepare:
            engine.prepare(handle.workspace_dir, task)
            yield status_event("running", status_message or "iniciando contenedor de ejecución...")
        else:
            yield status_event("running", status_message or "reutilizando contenedor para autocorrección...")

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
            recent_diagnostic_lines: list[str] = []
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
                    recent_diagnostic_lines.append(clean)
                    if len(recent_diagnostic_lines) > 40:
                        recent_diagnostic_lines.pop(0)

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
                        recent_diagnostic_lines[-25:],
                        session_id=task.session_id,
                        since_ms=run_started_ms,
                        extra_secrets=task.api_keys.values(),
                        provider=task.provider,
                    )
                    emit(error_event(err_code, err_msg))
            except Exception as exc:
                if task.cancel_requested:
                    return
                emit(error_event("internal", f"Error en runtime de contenedor: {type(exc).__name__}: {exc}"))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)
                loop.call_soon_threadsafe(done.set)

        worker_future = loop.run_in_executor(None, runner)

        def cleanup_container_after_stream(timed_out: bool, aborted: bool) -> None:
            if timed_out or aborted or task.cancel_requested:
                adapter.kill()
                handle.container_id = None
            task.process = None

        async for codegen_event in stream_worker_events_with_timeout(
            event_queue=queue,
            completion_event=done,
            worker_future=worker_future,
            timeout_minutes=task.timeout_minutes,
            on_finish=cleanup_container_after_stream,
        ):
            yield codegen_event

    def collect(self, handle: RuntimeHandle) -> CodegenArtifacts:
        return collect_opencode_artifacts(handle.workspace_dir)

    def cleanup(self, handle: RuntimeHandle, retain_files: bool = True) -> None:
        if handle.container_id:
            try:
                client = RuntimeEnvironment.get_docker_client()
                container = client.containers.get(handle.container_id)
                with contextlib.suppress(Exception):
                    container.stop(timeout=2)
                with contextlib.suppress(Exception):
                    container.remove(force=True)
            except Exception:
                pass
            handle.container_id = None

        remove_workspace_if_not_retained(handle.workspace_dir, retain_files=retain_files)
