"""CodegenService — orquestador (Façade) del módulo de generación de código.

Responsabilidades (en orden):
  1. prepare_generation_task: credenciales (ApiKeysService), slot "code" (AgentConfigService) con
      fallback del catálogo único, artefactos (documents/specs) y contexto del proyecto.
  2. _validate_generation_prerequisites: lock → binario opencode → keys LLM → slot code → GitHub (si aplica).
  3. _run_generation_pipeline (background task): cola + semáforo global + lock por proyecto →
     provision → (clone restore si retention=delete) → ejecución → collect →
     commit/push (backend) → doc_key="code" → cleanup(retain_files según retention).

Broadcast/reconexión (estándar SSE):
  - `start_generation()` registra el run y lanza `_run_generation_pipeline()` como tarea de background: la
    desconexión del cliente NUNCA cancela la generación. El streaming (inicial y
    reconexiones) lee de `subscribe_generation_events()`, que hace replay del `event_log` (últimos 500,
    con `seq` monótono) y luego transmite en vivo vía colas de suscriptores.
  - El resultado final SIEMPRE se persiste en BD (doc_key="code") con su `status`
    (completed|error|timeout|cancelled|internal) y `duration_minutes`.
  - Gracia post-fin: el run permanece consultable 10 min tras terminar.
  - `cleanup_orphaned_generation_processes()` (al arrancar la app) mata procesos opencode huérfanos de
    reinicios previos del backend vía los archivos `.run.pid` del workspace.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import threading
import time
import traceback
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar

from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import redact_secrets
from app.core.provider_catalog import LLM_PROVIDERS
from app.core.workspace import project_workspace
from app.db.session import get_sync_session
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser
from app.modules.codegen import (
    regeneration_plan,
    regeneration_prompts,
    requirements_audit,
    static_gates,
    technical_planning,
    telemetry_and_persistence,
    verification_orchestrator,
    workspace_git,
)
from app.modules.codegen.db_profiles import get_db_target
from app.modules.codegen.engine import (
    OpenCodeEngine,
    resolve_binary,
    resolve_workspace_session_id,
)
from app.modules.codegen.events import (
    CodegenEvent,
    done_event,
    error_event,
    event,
    status_event,
)
from app.modules.codegen.regeneration_changes import (
    SpecRegenerationChanges,
    analyze_spec_changes_for_regeneration,
)
from app.modules.codegen.schemas import CodegenArtifacts, CodegenError, CodegenRequest, CodegenTask
from app.modules.codegen.strategies import CodegenStrategy, ContainerStrategy, strategy_for
from app.modules.codegen.technical_requirements import (
    DOC_KEY as TECHNICAL_REQUIREMENTS_DOC_KEY,
)
from app.modules.codegen.technical_requirements import (
    content_hash as technical_content_hash,
)
from app.modules.codegen.templates import (
    _remove_symlinks,
    write_base_scaffold,
    write_deploy_files,
    write_kosmo_verification_assets,
    write_manifest,
    write_workspace_gitignore,
)
from app.modules.codegen.verification import (
    DatabaseSandbox,
    SandboxVerifier,
    create_db_sandbox,
)
from app.modules.github.service import GitHubService
from app.modules.projects.models import Document, Project, Spec

PROJECT_DOC_KEYS = ("brief", "roadmap", "steering")

EVENT_LOG_MAX = 500
SUBSCRIBER_QUEUE_MAX = 100
FINISH_GRACE_SECONDS = 600  # gracia post-fin: el run sigue consultable 10 min

logger = logging.getLogger("codegen")


class CodegenService:
    _semaphore = asyncio.Semaphore(settings.codegen_max_concurrent)
    _project_locks: ClassVar[dict[str, asyncio.Lock]] = {}
    _active_generation_tasks: ClassVar[dict[str, CodegenTask]] = {}
    _active_verifiers: ClassVar[dict[str, SandboxVerifier]] = {}
    _active_db_sandboxes: ClassVar[dict[str, DatabaseSandbox]] = {}
    _active_git_subprocesses: ClassVar[dict[str, Any]] = {}
    _background_pipeline_tasks: ClassVar[set[asyncio.Task[Any]]] = set()

    # ── Construcción del task ────────────────────────────────────────────

    def prepare_generation_task(
        self,
        current_user: CurrentUser,
        project_id: str,
        payload: CodegenRequest,
        *,
        defer_planning: bool = False,
    ) -> CodegenTask:
        if settings.app_env.lower() in ("production", "prod") and settings.codegen_strategy.strip().lower() == "local":
            raise CodegenError(
                "codegen_strategy_invalid",
                "CODEGEN_STRATEGY=local no está permitido en producción; usa container/docker.",
                400,
            )
        token = current_user.access_token
        try:
            project_uuid = uuid.UUID(str(project_id).strip())
            user_uuid = uuid.UUID(str(current_user.id).strip())
            spec_id = str(uuid.UUID(str(payload.spec_id).strip())) if payload.spec_id else None
        except (ValueError, TypeError, AttributeError):
            raise CodegenError("project_not_found", "Proyecto no encontrado", 404) from None
        project_id = str(project_uuid)
        user_id = str(user_uuid)

        with get_sync_session() as session:
            project = session.get(Project, project_uuid)
            if not project or project.owner_id != user_uuid:
                raise CodegenError("project_not_found", "Proyecto no encontrado", 404)
            project_name = project.name or "Proyecto"
            content_language = project.content_language if project.content_language in ("es", "en") else "es"
            github_repo_name = project.github_repo_name
            github_branch = project.github_branch or "main"

            spec_stmt = select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
            spec_entities = list(session.execute(spec_stmt).scalars().all())
            specs = [
                {
                    "id": str(spec_entity.id),
                    "name": spec_entity.name,
                    "description": spec_entity.description or "",
                    "position": spec_entity.position,
                    "dependencies": [str(dependency_id_item.id) for dependency_id_item in (spec_entity.dependencies or [])],
                }
                for spec_entity in spec_entities
            ]

            spec_name = None
            spec_description = ""
            spec_dependencies: list[str] = []
            if spec_id:
                spec_info = next((spec_dict for spec_dict in specs if spec_dict.get("id") == spec_id), None)
                if spec_info is None:
                    raise CodegenError("spec_not_found", "Especificación no encontrada en el proyecto", 404)
                spec_name = spec_info.get("name")
                spec_description = str(spec_info.get("description") or "")
                dependency_ids = list(spec_info.get("dependencies") or [])
                spec_dependencies = [
                    next(
                        (dependency_spec.get("name") for dependency_spec in specs if dependency_spec.get("id") == dependency_id),
                        dependency_id,
                    )
                    for dependency_id in dependency_ids
                ]

            doc_stmt = select(Document.doc_key, Document.spec_id, Document.content, Document.generated).where(
                Document.project_id == project_uuid
            )
            docs_rows = session.execute(doc_stmt).all()

        documents: dict[str, Any] = {"project": {}, "specs": {}}
        implemented_spec_ids: set[str] = set()
        publishable = False
        for doc_key, spec_id_uuid, content, generated in docs_rows:
            spec_id_str = str(spec_id_uuid) if spec_id_uuid else None
            if doc_key == "code" and generated:
                if spec_id_str == spec_id:
                    with contextlib.suppress(ValueError, AttributeError, TypeError):
                        publishable = json.loads(content).get("status") in ("completed", "push_failed")
                if spec_id_str:
                    implemented_spec_ids.add(spec_id_str)
                continue
            if not content:
                continue
            if spec_id_str is None:
                if doc_key in PROJECT_DOC_KEYS:
                    documents["project"][doc_key] = content
            else:
                documents["specs"].setdefault(spec_id_str, {})[doc_key] = content

        workspace_dir = project_workspace(user_id, project_id)
        api_keys = ApiKeysService().get_keys(user_id)
        if payload.publish_only and not publishable:
            raise CodegenError("code_not_generated", "No hay código verificado para publicar en esta especificación", 409)
        provider, model = (
            ("", "")
            if payload.publish_only
            else technical_planning.resolve_code_agent_provider_and_model(
                user_id, project_id, api_keys
            )
        )

        is_regeneration = False
        regeneration_spec_changes: list[SpecRegenerationChanges] = []
        should_plan_spec = bool(
            spec_id and not payload.publish_only and provider and model and api_keys.get(provider)
        )
        pending_planning: dict[str, Any] | None = None
        if spec_id and not payload.publish_only:
            from app.modules.codegen.lock import CodegenLock, LockedError

            lock_guard = CodegenLock(project_id)
            busy = self.get_active_generation(project_id) is not None
            if should_plan_spec:
                try:
                    lock_result = lock_guard.assert_codegen_allowed(
                        spec_id, busy, mode=payload.mode
                    )
                except LockedError as exc:
                    raise CodegenError(exc.code, exc.message, 409) from exc
                is_regeneration = (
                    lock_result
                    if isinstance(lock_result, bool)
                    else (
                        payload.mode == "regenerate"
                        or (payload.mode == "auto" and spec_id in implemented_spec_ids)
                    )
                )
            else:
                is_regeneration = payload.mode == "regenerate" or (
                    payload.mode == "auto" and spec_id in implemented_spec_ids
                )

            if is_regeneration:
                eligibility = lock_guard.evaluate_eligibility(active_run=None)
                snapshots_by_spec = lock_guard.compiled_snapshots_map()
                spec_state = eligibility.specs.get(spec_id)
                changed_spec_refs = (
                    spec_state.pending_changed_specs
                    if spec_state is not None
                    else []
                )
                for changed_ref in changed_spec_refs:
                    snap = snapshots_by_spec.get(changed_ref.id, {})
                    curr_spec_docs = documents.get("specs", {}).get(changed_ref.id, {})
                    spec_changes = analyze_spec_changes_for_regeneration(
                        spec_id=changed_ref.id,
                        spec_name=changed_ref.name,
                        previous_overview=snap.get("overview_text", ""),
                        current_overview=str(curr_spec_docs.get("overview") or ""),
                        previous_requirements=snap.get("requirements_text", ""),
                        current_requirements=str(curr_spec_docs.get("requirements") or ""),
                        previous_technical_requirements_json=snap.get(
                            "technical_requirements_json", ""
                        ),
                        previous_tasks_markdown=snap.get("tasks_markdown", ""),
                    )
                    if spec_changes.has_changes:
                        regeneration_spec_changes.append(spec_changes)
            else:
                # Generación inicial: si cambian requisitos/visión/diseño antes del código,
                # invalida contrato y tareas para reconstruirlos limpios desde cero.
                spec_documents = documents.get("specs", {}).setdefault(spec_id, {})
                requirements_text = str(spec_documents.get("requirements") or "").strip()
                overview_text = str(spec_documents.get("overview") or "").strip()
                design_text = str(spec_documents.get("design") or "").strip()
                spec_inputs_text = f"{requirements_text}\n---\n{overview_text}\n---\n{design_text}"
                technical_raw = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
                if technical_raw and requirements_text:
                    with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                        prior_state = json.loads(technical_raw)
                        prior_req_hash = str(prior_state.get("requirements_hash") or "")
                        prior_inputs_hash = str(prior_state.get("spec_inputs_hash") or "")
                        inputs_changed = (
                            bool(prior_inputs_hash)
                            and prior_inputs_hash != technical_content_hash(spec_inputs_text)
                        )
                        req_changed = (
                            bool(prior_req_hash)
                            and prior_req_hash != technical_content_hash(requirements_text)
                        )
                        if req_changed or inputs_changed:
                            spec_documents.pop(TECHNICAL_REQUIREMENTS_DOC_KEY, None)
                            spec_documents.pop("tasks", None)
                            spec_documents.pop("tasks_json", None)
                            logger.info(
                                "[CodegenService] Documentos base cambiados para spec %s; se regenerarán contrato y tareas",
                                spec_id,
                            )

        if should_plan_spec:
            planning_kwargs: dict[str, Any] = {
                "project_id": project_id,
                "user_id": user_id,
                "spec_id": spec_id,
                "spec_name": spec_name,
                "spec_description": spec_description,
                "spec_dependencies": spec_dependencies,
                "documents": documents,
                "provider": provider,
                "model": model,
                "api_keys": api_keys,
                "specs": specs,
                "implemented_spec_ids": implemented_spec_ids,
                "workspace": workspace_dir,
                "content_language": content_language,
                "is_regeneration": is_regeneration,
                "regeneration_spec_changes": regeneration_spec_changes or None,
            }
            if defer_planning:
                pending_planning = {
                    **planning_kwargs,
                    "github_repo_name": github_repo_name,
                    "github_branch": github_branch,
                }
            else:
                if (
                    implemented_spec_ids
                    and github_repo_name
                    and api_keys.get("github")
                    and not (workspace_dir / "src").exists()
                ):
                    with contextlib.suppress(Exception):
                        GitHubService().prepare_workspace_repo(
                            user_id,
                            github_repo_name,
                            github_branch,
                            str(workspace_dir),
                            pull_if_present=True,
                        )
                self._run_planning_bundle(planning_kwargs)

        task = CodegenTask(
            user_id=user_id,
            access_token=token,
            project_id=project_id,
            project_name=project_name,
            spec_id=spec_id,
            spec_name=spec_name,
            level=settings.codegen_level if payload.publish_only else payload.level or settings.codegen_level,
            retention="keep" if payload.publish_only else payload.retention or settings.codegen_retention,
            sync_github=True if payload.publish_only else payload.sync_github if payload.sync_github is not None else settings.codegen_sync_github,
            stack=settings.codegen_stack,
            provider=provider,
            model=model,
            api_keys=api_keys,
            repo_name=github_repo_name,
            branch=github_branch,
            workspace_dir=workspace_dir,
            documents=documents,
            specs=specs,
            timeout_minutes=settings.codegen_timeout_minutes,
            content_language=content_language,
            implemented_spec_ids=implemented_spec_ids,
            started_at=datetime.now(UTC).isoformat(),
            publish_only=payload.publish_only,
            is_regeneration=is_regeneration,
            regeneration_changed_spec_ids=[item.spec_id for item in regeneration_spec_changes],
            regeneration_spec_changes=regeneration_spec_changes,
            _pending_planning=pending_planning,
        )
        return task

    # ── Preflight ────────────────────────────────────────────────────────

    def _validate_generation_prerequisites(self, task: CodegenTask) -> None:
        if task.publish_only and not (task.workspace_dir / "src").is_dir():
            raise CodegenError("workspace_missing", "El código local ya no está disponible para publicar", 409)
        if not task.publish_only:
            strategy_name = settings.codegen_strategy.strip().lower()
            if strategy_name in ("container", "docker"):
                try:
                    from app.modules.codegen.strategies._container_runtime import RuntimeEnvironment
                    RuntimeEnvironment.get_docker_client()
                except Exception as exc:
                    raise CodegenError(
                        "docker_unavailable",
                        f"La generación requiere un contenedor Docker efímero para garantizar aislamiento: {exc}",
                    ) from exc
            elif strategy_name == "local" and resolve_binary() is None:
                raise CodegenError("opencode_not_found", "opencode no está instalado ni configurado (opencode_binary)")

        llm_keys = {provider_name: provider_key for provider_name, provider_key in task.api_keys.items() if provider_name in LLM_PROVIDERS and provider_key}
        if not task.publish_only and not llm_keys:
            raise CodegenError("llm_key_missing", "Configura una API key de un proveedor LLM en Ajustes → API Keys")

        if not task.publish_only and not task.provider:
            raise CodegenError("agent_code_not_configured", "Configura el agente de código en Ajustes → Coding Agents")

        if not task.publish_only and not task.api_keys.get(task.provider):
            from app.modules.agents.llm_errors import _detect_provider

            _, provider_label, _ = _detect_provider(task.provider, "")
            raise CodegenError(
                "llm_key_missing",
                f"Falta la API key de {provider_label} configurada para el agente de código. Agrégala en Ajustes → Proveedores o cambia el proveedor del agente.",
            )

        if task.requires_github:
            if not task.api_keys.get("github"):
                raise CodegenError("github_not_linked", "Conecta tu cuenta de GitHub con OAuth en Ajustes → Integraciones")
            if not task.repo_name:
                raise CodegenError("github_repo_missing", "Vincula un repositorio en Configuración → Repositorio")

    # ── Publicación / broadcast ──────────────────────────────────────────

    def _emit_and_record_event(self, task: CodegenTask, codegen_event: CodegenEvent) -> CodegenEvent:
        if codegen_event.kind == "session":
            session_id = str(codegen_event.payload.get("session_id") or "").strip()
            if session_id and not task.session_id:
                task.session_id = session_id
            return codegen_event
        if task.api_keys:
            from app.core.crypto import redact_secrets

            secrets_vals = task.api_keys.values()

            def _redact_nested(nested_value: Any) -> Any:
                if isinstance(nested_value, str):
                    return redact_secrets(nested_value, secrets_vals)
                if isinstance(nested_value, dict):
                    return {nested_key: _redact_nested(nested_item) for nested_key, nested_item in nested_value.items()}
                if isinstance(nested_value, list):
                    return [_redact_nested(item) for item in nested_value]
                return nested_value

            for key in ("message", "text", "output"):
                if key in codegen_event.payload and isinstance(codegen_event.payload[key], str):
                    codegen_event.payload[key] = redact_secrets(codegen_event.payload[key], secrets_vals)
            if "args" in codegen_event.payload and codegen_event.payload["args"] is not None:
                codegen_event.payload["args"] = _redact_nested(codegen_event.payload["args"])
        task.seq_counter += 1
        codegen_event.seq = task.seq_counter
        task.event_log.append({"kind": codegen_event.kind, "payload": dict(codegen_event.payload), "seq": codegen_event.seq})
        if len(task.event_log) > EVENT_LOG_MAX:
            task.event_log.pop(0)

        def _fanout() -> None:
            for queue in list(task.subscribers):
                try:
                    queue.put_nowait(codegen_event)
                except asyncio.QueueFull:
                    task.subscribers.discard(queue)  # consumidor lento: se reconecta con after=seq

        loop = getattr(task, "_loop", None)
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        if loop is not None and loop is not running_loop and getattr(loop, "is_running", lambda: False)():
            loop.call_soon_threadsafe(_fanout)
        else:
            _fanout()
        return codegen_event

    def _finalize_generation_stream(self, task: CodegenTask, status: str, extra: dict[str, Any] | None = None) -> None:
        telemetry_and_persistence.record_codegen_usage(task)
        task.finished = True
        usage = {
            "input_tokens": task.input_tokens,
            "output_tokens": task.output_tokens,
            "reasoning_tokens": task.reasoning_tokens,
            "cached_input_tokens": task.cached_input_tokens,
            "cache_creation_tokens": task.cache_creation_tokens,
            "input_cost": round(task.accumulated_input_cost, 6),
            "output_cost": round(task.accumulated_output_cost, 6),
            "total_cost": round(task.accumulated_total_cost, 6),
            "reported_cost": round(task.reported_cost, 6),
        }
        task.final_info = {"status": status, "usage": usage, **(extra or {})}
        for queue in list(task.subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(None)
        task.subscribers.clear()

    # ── Run ──────────────────────────────────────────────────────────────

    def register_generation_task(self, task: CodegenTask) -> None:
        """Registra el run ANTES de emitir el primer frame: cierra la carrera de la suscripción SSE."""
        self._active_generation_tasks[task.run_id] = task

    @classmethod
    def get_generation_task(cls, run_id: str) -> CodegenTask | None:
        """Devuelve el task en memoria por `run_id` si sigue registrado."""
        return cls._active_generation_tasks.get(run_id)

    @classmethod
    def get_active_generation(cls, project_id: str) -> CodegenTask | None:
        """Run de codegen activo del proyecto (o None). Fuente única para guards/locks."""
        try:
            normalized_project_id = str(uuid.UUID(str(project_id).strip()))
        except (ValueError, TypeError, AttributeError):
            normalized_project_id = str(project_id)
        for active_task in list(cls._active_generation_tasks.values()):
            if getattr(active_task, "project_id", None) == normalized_project_id and (
                not active_task.finished or getattr(active_task, "_cleanup_pending", False)
            ):
                return active_task
        return None

    @classmethod
    def release_project_concurrency_lock(cls, project_id: str) -> None:
        """Remueve locks y recursos en memoria asociados a un proyecto eliminado."""
        try:
            normalized_project_id = str(uuid.UUID(str(project_id).strip()))
        except (ValueError, TypeError, AttributeError):
            normalized_project_id = str(project_id)
        cls._project_locks.pop(normalized_project_id, None)

    @staticmethod
    def _check_concurrency_and_lock_guards(task: CodegenTask) -> tuple[str, str] | None:
        """(code, message) si el run viola orden de specs o hay otro run activo en el proyecto."""
        from app.modules.codegen.lock import CodegenLock, LockedError

        active_project_generation = CodegenService.get_active_generation(task.project_id)
        busy = active_project_generation is not None and active_project_generation.run_id != task.run_id
        if task.publish_only:
            return ("project_busy", "Hay otra ejecución activa en este proyecto") if busy else None
        try:
            run_mode = "regenerate" if getattr(task, "is_regeneration", False) else "generate"
            CodegenLock(task.project_id).assert_codegen_allowed(task.spec_id, busy, mode=run_mode)
            return None
        except LockedError as exc:
            return exc.code, exc.message

    @classmethod
    def _schedule_task_expiration(cls, task: CodegenTask) -> None:
        """Gracia post-fin: el run sigue consultable FINISH_GRACE_SECONDS para reconexiones."""
        loop = asyncio.get_running_loop()
        loop.call_later(FINISH_GRACE_SECONDS, lambda: cls._active_generation_tasks.pop(task.run_id, None))

    def start_generation(self, task: CodegenTask) -> None:
        """Lanza el pipeline en background: la desconexión del cliente nunca lo cancela.

        El streaming (inicial y reconexiones) lee de `subscribe_generation_events()`, que hace replay del
        `event_log` y luego transmite en vivo — el pipeline no conoce al consumidor.
        """
        active_project_generation = self.get_active_generation(task.project_id)
        if active_project_generation is not None and active_project_generation.run_id != task.run_id:
            raise CodegenError(
                "project_busy",
                "Hay otra ejecución activa en este proyecto",
                409,
            )
        limit = settings.codegen_max_concurrent_per_user
        if limit > 0:
            active_for_user = sum(
                1
                for tracked_run in list(self._active_generation_tasks.values())
                if tracked_run.user_id == task.user_id and (not tracked_run.finished or getattr(tracked_run, "_cleanup_pending", False))
            )
            if active_for_user >= limit:
                raise CodegenError(
                    "user_busy",
                    f"Ya tienes {limit} generaciones de código activas. "
                    "Espera a que termine una antes de iniciar otra.",
                    429,
                )
        task._cleanup_pending = True
        self.register_generation_task(task)
        pipeline_task = asyncio.create_task(self._run_generation_pipeline(task))
        self._background_pipeline_tasks.add(pipeline_task)
        pipeline_task.add_done_callback(self._background_pipeline_tasks.discard)

    async def _consume_execution_stream(
        self,
        handle: Any,
        engine: OpenCodeEngine,
        task: CodegenTask,
        strategy: Any,
        *,
        prompt_override: str | None = None,
        allow_session_fallback: bool = False,
        prepare_workspace: bool | None = None,
        status_message: str | None = None,
    ) -> dict[str, Any] | None:
        """Consume eventos de strategy.execute propagando SSE, usage y errores fatales."""
        from app.modules.codegen.engine import _classify_provider_error

        terminal_error: dict[str, Any] | None = None
        last_transient: CodegenEvent | None = None
        progress_after_transient = False

        execute_kwargs: dict[str, Any] = {"prompt_override": prompt_override}
        if prepare_workspace is not None:
            execute_kwargs["prepare_workspace"] = prepare_workspace
        if status_message is not None:
            execute_kwargs["status_message"] = status_message

        async for codegen_event in strategy.execute(handle, engine, task, **execute_kwargs):
            if codegen_event.kind == "usage":
                telemetry_and_persistence.accumulate_usage(task, codegen_event.payload)
                continue
            if task.cancel_requested:
                break
            if codegen_event.kind == "error":
                code = codegen_event.payload.get("code")
                if code == "cancelled":
                    self._emit_and_record_event(task, codegen_event)
                    break
                if codegen_event.payload.get("transient"):
                    transient_message = str(codegen_event.payload.get("message") or "").strip()
                    status_code = codegen_event.payload.get("status_code")
                    classified = _classify_provider_error(
                        transient_message, status_code, provider=task.provider
                    )
                    if classified is not None and classified[0] in (
                        "insufficient_balance",
                        "invalid_api_key",
                        "model_not_found",
                    ):
                        err_code, err_msg = classified
                        if err_code == "model_not_found" and task.provider and task.model:
                            with contextlib.suppress(Exception):
                                from app.core.provider_catalog import deactivate_model

                                deactivate_model(task.provider, task.model)
                        self._emit_and_record_event(task, error_event(err_code, err_msg))
                        terminal_error = {"code": err_code, "message": err_msg}
                        last_transient = None
                        running_process = task.process
                        if running_process is not None and hasattr(running_process, "kill"):
                            with contextlib.suppress(Exception):
                                await asyncio.to_thread(running_process.kill)
                        break
                    last_transient = codegen_event
                    progress_after_transient = False
                    if transient_message:
                        self._emit_and_record_event(task, event("text", text=f"▲ Aviso de ejecución del agente: {transient_message[:500]}"))
                    continue
                if allow_session_fallback and code == "agent_error":
                    terminal_error = {
                        "code": code,
                        "message": codegen_event.payload.get("message", ""),
                        "_unpublished_event": codegen_event,
                    }
                    last_transient = None
                    continue
                self._emit_and_record_event(task, codegen_event)
                if code == "model_not_found" and task.provider and task.model:
                    with contextlib.suppress(Exception):
                        from app.core.provider_catalog import deactivate_model

                        deactivate_model(task.provider, task.model)
                terminal_error = {
                    "code": code,
                    "message": codegen_event.payload.get("message", ""),
                }
                last_transient = None
                continue

            is_failed_tool = codegen_event.kind == "tool_call" and codegen_event.payload.get("status") == "error"
            if codegen_event.kind == "file_written" or (codegen_event.kind == "tool_call" and not is_failed_tool):
                progress_after_transient = True
                if last_transient is not None:
                    last_transient_code = last_transient.payload.get("status_code")
                    last_transient_message = str(last_transient.payload.get("message") or "")
                    if last_transient_code not in (401, 402) and _classify_provider_error(
                        last_transient_message, last_transient_code, provider=task.provider
                    ) is None:
                        last_transient = None
            self._emit_and_record_event(task, codegen_event)

        if terminal_error is None and last_transient is not None and not task.cancel_requested:
            status_code = last_transient.payload.get("status_code")
            raw_msg = str(last_transient.payload.get("message") or "")
            classified = _classify_provider_error(raw_msg, status_code, provider=task.provider)
            if classified is not None or not progress_after_transient:
                err_code, err_msg = classified or ("agent_error", raw_msg or "Error durante la ejecución del agente")
                if err_code == "model_not_found" and task.provider and task.model:
                    with contextlib.suppress(Exception):
                        from app.core.provider_catalog import deactivate_model

                        deactivate_model(task.provider, task.model)
                codegen_event = error_event(err_code, err_msg)
                if allow_session_fallback and err_code == "agent_error":
                    terminal_error = {"code": err_code, "message": err_msg, "_unpublished_event": codegen_event}
                else:
                    self._emit_and_record_event(task, codegen_event)
                    terminal_error = {"code": err_code, "message": err_msg}
        return terminal_error

    @classmethod
    def _register_git_subprocess(cls, run_id: str, git_process: Any) -> None:
        if git_process is None:
            cls._active_git_subprocesses.pop(run_id, None)
        else:
            cls._active_git_subprocesses[run_id] = git_process

    async def _run_generation_pipeline(self, task: CodegenTask) -> None:
        """Flujo completo del run. Corre como tarea de background (nunca cancelada por SSE)."""
        task._loop = asyncio.get_running_loop()
        if task.publish_only:
            await self._verify_and_push_existing_workspace(task)
            return
        started_monotonic = time.monotonic()
        task._cleanup_pending = True
        try:
            engine = OpenCodeEngine()
            strategy = strategy_for(settings.codegen_strategy)
        except Exception as exc:
            logger.exception("Estrategia de codegen inválida: %s", exc)
            self._emit_and_record_event(task, error_event("internal", "Estrategia de codegen inválida"))
            self._finalize_generation_stream(task, "error", {})
            task._cleanup_pending = False
            self._schedule_task_expiration(task)
            return
        handle = None
        shared_db_sandbox: DatabaseSandbox | None = None
        push_ok = False
        commit_info: dict[str, Any] = {}
        artifacts = CodegenArtifacts()
        outcome = "internal"
        delivery_warnings: list[str] = []
        prior_git_head: str | None = None

        # Guarda de integridad: rechazo inmediato (proyecto ocupado / orden de specs).
        # Se emite como evento SSE tipado — el frontend muestra el mensaje/CTA.
        lock_guard_violation = self._check_concurrency_and_lock_guards(task)
        if lock_guard_violation is not None:
            self._emit_and_record_event(task, error_event(lock_guard_violation[0], lock_guard_violation[1]))
            self._finalize_generation_stream(task, "error", {})
            task._cleanup_pending = False
            self._schedule_task_expiration(task)
            return

        # Fila "running" en BD: permite distinguir "en curso" de "nunca existió" tras un reinicio.
        telemetry_and_persistence.persist_generation_state_safely(task, artifacts, {}, status="running", generated=False)

        def _abort_cancelled() -> str:
            telemetry_and_persistence.persist_generation_state_safely(
                task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
            )
            self._emit_and_record_event(task, error_event("cancelled", "Generación cancelada"))
            return "cancelled"

        try:
            self._emit_and_record_event(task, status_event("queued"))
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                if task.cancel_requested:
                    outcome = _abort_cancelled()
                    return
                self._validate_generation_prerequisites(task)
                planning_repo_synced = await self._run_pending_planning_if_needed(task)
                if task.cancel_requested:
                    outcome = _abort_cancelled()
                    return

                self._emit_and_record_event(task, status_event("preparing", "preparando workspace"))
                handle = await asyncio.to_thread(strategy.provision, task)
                prior_git_head, shared_db_sandbox = await self._prepare_workspace_and_sandbox(
                    task, strategy, handle, planning_repo_synced=planning_repo_synced
                )

                if getattr(task, "is_regeneration", False):
                    baseline_hashes = regeneration_plan.capture_workspace_file_hashes(task.workspace_dir)
                    baseline_migrations = workspace_git.baseline_migration_files(task.workspace_dir)
                    terminal_error = await self._run_two_phase_regeneration(
                        handle=handle,
                        engine=engine,
                        task=task,
                        strategy=strategy,
                        baseline_hashes=baseline_hashes,
                        baseline_migrations=baseline_migrations,
                    )
                    if task.cancel_requested:
                        outcome = _abort_cancelled()
                        return
                    if terminal_error:
                        outcome = terminal_error["code"] or "error"
                        telemetry_and_persistence.persist_generation_state_safely(
                            task, artifacts, {}, status=outcome, generated=False, error=terminal_error["message"]
                        )
                        return
                else:
                    initial_generation_started_ms = int(time.time() * 1000)
                    terminal_error = await self._consume_execution_stream(handle, engine, task, strategy)
                    if task.cancel_requested:
                        outcome = _abort_cancelled()
                        return
                    if not task.session_id:
                        task.session_id = resolve_workspace_session_id(
                            task.workspace_dir, since_ms=initial_generation_started_ms
                        )
                    if terminal_error:
                        outcome = terminal_error["code"] or "error"
                        telemetry_and_persistence.persist_generation_state_safely(
                            task, artifacts, {}, status=outcome, generated=False, error=terminal_error["message"]
                        )
                        return

                    # Deploy config canónico, gates .kosmo/, .gitignore y scaffold (se reescribe si el agente lo tocó)
                    write_deploy_files(task.workspace_dir, task)
                    write_base_scaffold(task.workspace_dir, task)
                    write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
                    write_workspace_gitignore(task.workspace_dir)
                    baseline_migrations = workspace_git.baseline_migration_files(task.workspace_dir)

                    terminal_continuation_error = await self._continue_incomplete_tasks_if_needed(
                        task,
                        handle=handle,
                        engine=engine,
                        strategy=strategy,
                        baseline_migrations=baseline_migrations,
                    )
                    if terminal_continuation_error is not None:
                        outcome, error_message = terminal_continuation_error
                        telemetry_and_persistence.persist_generation_state_safely(
                            task, artifacts, {}, status=outcome, generated=False, error=error_message
                        )
                        return

                if task.cancel_requested:
                    outcome = _abort_cancelled()
                    return

                delivery_warnings, terminal_remediation_error = await self._run_remediation_loop(
                    task,
                    handle=handle,
                    engine=engine,
                    strategy=strategy,
                    shared_db_sandbox=shared_db_sandbox,
                    baseline_migrations=baseline_migrations,
                    prior_git_head=prior_git_head,
                )
                if terminal_remediation_error is not None:
                    outcome, error_message = terminal_remediation_error
                    telemetry_and_persistence.persist_generation_state_safely(
                        task, artifacts, {}, status=outcome, generated=False, error=error_message
                    )
                    return

                if task.cancel_requested:
                    outcome = _abort_cancelled()
                    return

                # La spec actual ya está verificada: refrescar manifest, .gitignore y limpiar symlinks antes del commit.
                _remove_symlinks(task.workspace_dir)
                write_workspace_gitignore(task.workspace_dir)
                if task.spec_id:
                    write_manifest(task.workspace_dir, task, task.implemented_spec_ids | {task.spec_id})

                artifacts = strategy.collect(handle)

                if task.requires_github:
                    commit_result = await self._push_verified_workspace(task, artifacts)
                    if commit_result is None:
                        outcome = "push_failed"
                        return
                    commit_info = commit_result
                    push_ok = True

                if task.cancel_requested:
                    outcome = _abort_cancelled()
                    return

                outcome = "completed"
                duration_minutes = round((time.monotonic() - started_monotonic) / 60, 2)
                telemetry_and_persistence.persist_generation_state_safely(
                    task,
                    artifacts,
                    commit_info,
                    status="completed",
                    generated=True,
                    duration_minutes=duration_minutes,
                    warnings=delivery_warnings or None,
                )
                done_payload: dict[str, Any] = {
                    "files_count": len(artifacts.files),
                    "summary": "",
                    "commit_sha": commit_info.get("commit_sha"),
                    "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
                    "duration_minutes": duration_minutes,
                }
                if delivery_warnings:
                    done_payload["warnings"] = delivery_warnings
                self._emit_and_record_event(task, done_event("ok", **done_payload))
        except CodegenError as exc:
            outcome = exc.code if exc.code in ("timeout", "deploy_check_failed", "verification_failed") else "error"
            telemetry_and_persistence.persist_generation_state_safely(
                task, artifacts, {}, status=outcome, generated=False, error=exc.message
            )
            self._emit_and_record_event(task, error_event(exc.code, exc.message))
        except FileNotFoundError as exc:
            outcome = "error"
            telemetry_and_persistence.persist_generation_state_safely(
                task, artifacts, {}, status="error", generated=False, error=str(exc)
            )
            self._emit_and_record_event(task, error_event("opencode_not_found", str(exc)))
        except Exception as exc:  # defensivo: nunca romper el pipeline sin evento
            outcome = "internal"
            traceback_text = traceback.format_exc()
            logger.error("Error interno en run %s: %s\n%s", task.run_id, exc, traceback_text)
            telemetry_and_persistence.persist_generation_state_safely(
                task, artifacts, {}, status="internal", generated=False, error=str(exc)
            )
            self._emit_and_record_event(
                task, error_event("internal", "Error interno durante la generación; consulta los logs con el run_id.")
            )
        finally:
            await self._cleanup_after_pipeline(
                task,
                strategy=strategy,
                handle=handle,
                shared_db_sandbox=shared_db_sandbox,
                prior_git_head=prior_git_head,
                push_ok=push_ok,
                outcome=outcome,
                started_monotonic=started_monotonic,
                artifacts=artifacts,
                commit_info=commit_info,
                delivery_warnings=delivery_warnings,
            )

    async def _run_pending_planning_if_needed(self, task: CodegenTask) -> bool:
        """Ejecuta planificación técnica diferida (contrato técnico + tareas) si quedó pendiente al encolar."""
        planning_repo_synced = False
        if not task._pending_planning:
            return planning_repo_synced
        pending_plan = task._pending_planning
        planning_kwargs = {
            planning_key: planning_value
            for planning_key, planning_value in pending_plan.items()
            if planning_key not in ("github_repo_name", "github_branch", "token")
        }
        if (
            pending_plan["implemented_spec_ids"]
            and pending_plan["github_repo_name"]
            and pending_plan["api_keys"].get("github")
            and not (task.workspace_dir / "src").exists()
        ):
            self._emit_and_record_event(task, status_event("cloning", "analizando código previo del repositorio..."))
            with contextlib.suppress(Exception):
                planning_repo_synced = bool(
                    await asyncio.to_thread(
                        GitHubService().prepare_workspace_repo,
                        pending_plan["user_id"],
                        pending_plan["github_repo_name"],
                        pending_plan["github_branch"],
                        str(task.workspace_dir),
                        pull_if_present=True,
                    )
                )
        await asyncio.to_thread(
            self._run_planning_bundle,
            planning_kwargs,
            emit_status=lambda message: self._emit_and_record_event(task, status_event("queued", message)),
        )
        task._pending_planning = None
        return planning_repo_synced

    async def _prepare_workspace_and_sandbox(
        self,
        task: CodegenTask,
        strategy: CodegenStrategy,
        handle: Any,
        *,
        planning_repo_synced: bool,
    ) -> tuple[str | None, DatabaseSandbox | None]:
        """Restaura repositorio desde GitHub, limpia spec 0 si aplica y pre-inicia sandbox de BD."""
        was_cloned = planning_repo_synced
        if task.requires_github and not planning_repo_synced:
            try:
                was_cloned = await asyncio.to_thread(
                    GitHubService().prepare_workspace_repo,
                    task.user_id,
                    task.repo_name,
                    task.branch,
                    str(task.workspace_dir),
                    pull_if_present=True,
                    process_cb=lambda git_process: self._register_git_subprocess(task.run_id, git_process),
                )
            except HTTPException as exc:
                raise CodegenError(
                    "github_push_failed", f"GitHub: {redact_secrets(str(exc.detail), task.api_keys.values())}"
                ) from exc
            if was_cloned:
                self._emit_and_record_event(task, status_event("cloning", "restaurando código desde GitHub"))

        if was_cloned and not task.implemented_spec_ids and not getattr(task, "is_regeneration", False):
            workspace_git.clean_first_spec_workspace(task.workspace_dir)

        prior_git_head = workspace_git.git_head_sha(task.workspace_dir)
        shared_db_sandbox: DatabaseSandbox | None = None

        if task.level == "full" and (isinstance(strategy, ContainerStrategy) or get_db_target().engine_id == "sqlite"):
            db_target = get_db_target()
            try:
                shared_db_sandbox = await asyncio.to_thread(create_db_sandbox(task).start)
                self._active_db_sandboxes[task.run_id] = shared_db_sandbox
                if isinstance(strategy, ContainerStrategy):
                    handle.network_name = shared_db_sandbox.network_name
                    if shared_db_sandbox.dev_database_url:
                        handle.extra_env["TEST_DATABASE_URL"] = shared_db_sandbox.dev_database_url
                        if db_target.engine_id == "postgres":
                            handle.extra_env["KOSMO_POSTGRES_DEV_URL"] = shared_db_sandbox.dev_database_url
            except Exception as error:
                logger.warning(
                    "No se pudo pre-iniciar %s para OpenCode: %s",
                    type(shared_db_sandbox).__name__ if shared_db_sandbox else "db_sandbox",
                    error,
                )
                if shared_db_sandbox is not None:
                    shared_db_sandbox.close()
                shared_db_sandbox = None

        return prior_git_head, shared_db_sandbox

    @staticmethod
    def _turn_had_model_refusal(task: CodegenTask, since_seq: int) -> bool:
        """Detecta si el agente emitió un rechazo explícito por carga tras `since_seq`."""
        markers = (
            "too extensive",
            "can't complete that",
            "i'm sorry, but",
            "cannot complete this request",
            "unable to complete",
        )
        for entry in task.event_log:
            if int(entry.get("seq") or 0) <= since_seq:
                continue
            if entry.get("kind") != "text":
                continue
            raw_text = str((entry.get("payload") or {}).get("text") or "")
            normalized = raw_text.replace("\u2019", "'").replace("\u2018", "'").lower()
            if any(marker in normalized for marker in markers):
                return True
        return False

    @staticmethod
    def _mark_model_code_limited(task: CodegenTask) -> None:
        if not task.provider or not task.model:
            return
        from app.core.pricing import PricingCatalogService

        PricingCatalogService.mark_code_limited(task.provider, task.model)

    @staticmethod
    def _run_planning_bundle(
        planning_kwargs: dict[str, Any],
        *,
        emit_status: Any = None,
    ) -> None:
        """Ejecuta síntesis de contrato técnico y plan de tareas según el modo de generación."""
        is_regen = bool(planning_kwargs.get("is_regeneration"))
        if is_regen:
            if emit_status is not None:
                emit_status("Actualizando contratos técnicos afectados...")
            changed_entries = [
                entry
                for entry in (planning_kwargs.get("regeneration_spec_changes") or [])
                if getattr(entry, "has_changes", False)
            ]
            specs_by_id = {
                str(spec_entry.get("id") or ""): spec_entry
                for spec_entry in (planning_kwargs.get("specs") or [])
            }
            for change_entry in changed_entries:
                spec_meta = specs_by_id.get(change_entry.spec_id, {})
                entry_kwargs = {
                    **planning_kwargs,
                    "spec_id": change_entry.spec_id,
                    "spec_name": change_entry.spec_name,
                    "spec_description": str(
                        spec_meta.get("description") or planning_kwargs.get("spec_description") or ""
                    ),
                    "spec_dependencies": list(
                        spec_meta.get("dependencies") or planning_kwargs.get("spec_dependencies") or []
                    ),
                }
                technical_planning.ensure_technical_requirements(**entry_kwargs)
            frontier_id = str(planning_kwargs.get("spec_id") or "")
            if frontier_id and frontier_id not in {entry.spec_id for entry in changed_entries}:
                frontier_docs = (planning_kwargs.get("documents") or {}).get("specs", {}).get(frontier_id, {})
                if not frontier_docs.get(TECHNICAL_REQUIREMENTS_DOC_KEY):
                    technical_planning.ensure_technical_requirements(**planning_kwargs)
            return

        if emit_status is not None:
            emit_status("Sintetizando contrato técnico...")
        technical_planning.ensure_technical_requirements(**planning_kwargs)
        if emit_status is not None:
            emit_status("Planificando tareas de implementación...")
        technical_planning.ensure_headless_tasks(**planning_kwargs)

    async def _consume_with_session_fallback(
        self,
        handle: Any,
        engine: OpenCodeEngine,
        task: CodegenTask,
        strategy: Any,
        *,
        prompt_override: str,
        fallback_prompt_builder: Any = None,
        prepare_workspace: bool = False,
        status_message: str | None = None,
    ) -> dict[str, Any] | None:
        """Ejecuta un turno reusando `--session` y cae a sesión limpia ante `agent_error`."""
        turn_started_ms = int(time.time() * 1000)
        had_session = bool(task.session_id)
        err = await self._consume_execution_stream(
            handle,
            engine,
            task,
            strategy,
            prompt_override=prompt_override,
            allow_session_fallback=had_session,
            prepare_workspace=prepare_workspace,
            status_message=status_message,
        )
        if (
            not task.cancel_requested
            and err
            and had_session
            and err.get("code") == "agent_error"
        ):
            task.session_id = None
            turn_started_ms = int(time.time() * 1000)
            clean_prompt = fallback_prompt_builder() if fallback_prompt_builder is not None else prompt_override
            err = await self._consume_execution_stream(
                handle,
                engine,
                task,
                strategy,
                prompt_override=clean_prompt,
                prepare_workspace=prepare_workspace,
                status_message=status_message,
            )
        if not task.cancel_requested and not task.session_id:
            task.session_id = resolve_workspace_session_id(
                task.workspace_dir, since_ms=turn_started_ms
            )
        if err and err.get("_unpublished_event") is not None:
            self._emit_and_record_event(task, err["_unpublished_event"])
        return err

    async def _continue_incomplete_regeneration_if_needed(
        self,
        task: CodegenTask,
        *,
        handle: Any,
        engine: OpenCodeEngine,
        strategy: CodegenStrategy,
        baseline_hashes: dict[str, str],
        baseline_migrations: set[str],
        max_continuations: int = 8,
    ) -> dict[str, Any] | None:
        """Reanuda en micro-lotes cuando Fase 2 se corta antes de aplicar todas las `REGEN-TASK-XX`."""
        plan_path = task.workspace_dir / regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH
        plan_text = plan_path.read_text(encoding="utf-8") if plan_path.exists() else ""
        if not plan_text.strip() or regeneration_plan.NO_CODE_IMPACT_MARKER in plan_text:
            return None

        pending_tasks = regeneration_plan.pending_regeneration_tasks(
            task.workspace_dir, plan_text, baseline_hashes, baseline_migrations
        )
        if not pending_tasks and regeneration_plan.capture_workspace_file_hashes(task.workspace_dir) == baseline_hashes:
            pending_tasks = [
                f"No se modificó ningún archivo en src/; ejecuta las tareas de {regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH}."
            ]
        if not pending_tasks or task.cancel_requested:
            return None

        stalled_turns = 0
        batch_size = 3
        for turn in range(1, max_continuations + 1):
            if task.cancel_requested or not pending_tasks:
                break
            before_fingerprint = workspace_git.workspace_non_e2e_fingerprint(
                task.workspace_dir, ignore_migrations_after=baseline_migrations
            )
            effective_batch = min(batch_size, len(pending_tasks))
            self._emit_and_record_event(
                task,
                status_event(
                    "running",
                    f"Regeneración pendiente en {len(pending_tasks)} tarea(s); continuando lote de {effective_batch} (turno {turn}/{max_continuations})...",
                ),
            )
            total_input_tokens = (
                task.input_tokens + task.cached_input_tokens + task.cache_creation_tokens
            )
            if total_input_tokens > 10_000_000:
                task.session_id = None
            continuation_prompt = regeneration_prompts.build_regeneration_continuation_prompt(
                task,
                pending_tasks,
                turn=turn,
                max_turns=max_continuations,
                batch_size=batch_size,
            )
            turn_start_seq = task.seq_counter
            err = await self._consume_with_session_fallback(
                handle,
                engine,
                task,
                strategy,
                prompt_override=continuation_prompt,
                prepare_workspace=False,
                status_message=f"continuando regeneración ({turn}/{max_continuations})...",
            )
            if task.cancel_requested:
                return None
            if err:
                return err

            write_deploy_files(task.workspace_dir, task)
            write_base_scaffold(task.workspace_dir, task)
            write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
            write_workspace_gitignore(task.workspace_dir)

            plan_text = plan_path.read_text(encoding="utf-8") if plan_path.exists() else plan_text
            pending_tasks = regeneration_plan.pending_regeneration_tasks(
                task.workspace_dir, plan_text, baseline_hashes, baseline_migrations
            )
            if self._turn_had_model_refusal(task, turn_start_seq):
                task.session_id = None
                previous_batch = batch_size
                batch_size = max(1, batch_size - 1)
                self._mark_model_code_limited(task)
            else:
                previous_batch = batch_size

            after_fingerprint = workspace_git.workspace_non_e2e_fingerprint(
                task.workspace_dir, ignore_migrations_after=baseline_migrations
            )
            if after_fingerprint == before_fingerprint:
                stalled_turns += 1
                max_stalls = 3 if previous_batch > 1 else 2
                if stalled_turns >= max_stalls:
                    break
            else:
                stalled_turns = 0
        return None

    async def _run_two_phase_regeneration(
        self,
        *,
        handle: Any,
        engine: OpenCodeEngine,
        task: CodegenTask,
        strategy: CodegenStrategy,
        baseline_hashes: dict[str, str],
        baseline_migrations: set[str],
    ) -> dict[str, Any] | None:
        """Ejecuta regeneración en 2 fases: (1) análisis y plan en disco, (2) ejecución con `--session`."""
        analysis_prompt = regeneration_prompts.build_regeneration_analysis_prompt(task)
        err = await self._consume_with_session_fallback(
            handle,
            engine,
            task,
            strategy,
            prompt_override=analysis_prompt,
            prepare_workspace=True,
            status_message="analizando impacto en código y planificando regeneración...",
        )
        if task.cancel_requested or err:
            return err

        plan_path = task.workspace_dir / regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH
        plan_text = plan_path.read_text(encoding="utf-8") if plan_path.exists() else ""
        plan_issues = (
            regeneration_plan.validate_regeneration_plan(plan_text, task, task.workspace_dir)
            if plan_text.strip()
            else [f"Falta crear {regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH}."]
        )

        for retry_idx in range(1, 3):
            if not plan_issues or task.cancel_requested:
                break
            self._emit_and_record_event(
                task,
                status_event(
                    "running",
                    f"Ajustando plan incremental en {regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH} (intento {retry_idx}/2)...",
                ),
            )
            retry_prompt = regeneration_prompts.build_regeneration_analysis_prompt(
                task, validation_errors=plan_issues
            )
            err = await self._consume_with_session_fallback(
                handle,
                engine,
                task,
                strategy,
                prompt_override=retry_prompt,
                prepare_workspace=False,
                status_message="completando análisis y plan incremental...",
            )
            if task.cancel_requested or err:
                return err
            plan_text = plan_path.read_text(encoding="utf-8") if plan_path.exists() else ""
            plan_issues = (
                regeneration_plan.validate_regeneration_plan(plan_text, task, task.workspace_dir)
                if plan_text.strip()
                else [f"Falta crear {regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH}."]
            )

        if not plan_text.strip():
            return {
                "code": "regeneration_plan_missing",
                "message": f"El agente no generó el plan incremental ({regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH}).",
            }

        _, parsed_tasks = regeneration_plan.parse_regeneration_plan(plan_text)
        if regeneration_plan.NO_CODE_IMPACT_MARKER in plan_text and not parsed_tasks:
            self._emit_and_record_event(
                task,
                event("text", text="Análisis completado: los cambios documentales no requieren cambios en código."),
            )
            write_deploy_files(task.workspace_dir, task)
            write_base_scaffold(task.workspace_dir, task)
            write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
            write_workspace_gitignore(task.workspace_dir)
            return None

        if not parsed_tasks:
            return {
                "code": "regeneration_plan_invalid",
                "message": f"Plan incremental inválido en {regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH}: {'; '.join(plan_issues)}",
            }

        if plan_issues:
            self._emit_and_record_event(
                task,
                event("text", text=f"▲ Plan incremental con observaciones menores: {'; '.join(plan_issues[:4])}"),
            )

        plan_summary = ", ".join(f"{item.task_id}({item.action})" for item in parsed_tasks[:10])
        self._emit_and_record_event(
            task,
            event("text", text=f"Plan de regeneración ({len(parsed_tasks)} tareas): {plan_summary}"),
        )

        total_input_tokens = (
            task.input_tokens + task.cached_input_tokens + task.cache_creation_tokens
        )
        if total_input_tokens > 6_000_000 or not task.session_id:
            task.session_id = None
            session_continued = False
        else:
            session_continued = True

        exec_prompt = regeneration_prompts.build_regeneration_execution_prompt(
            task, session_continued=session_continued
        )
        err = await self._consume_with_session_fallback(
            handle,
            engine,
            task,
            strategy,
            prompt_override=exec_prompt,
            fallback_prompt_builder=lambda: regeneration_prompts.build_regeneration_execution_prompt(
                task, session_continued=False
            ),
            prepare_workspace=False,
            status_message="ejecutando plan de regeneración sobre código existente...",
        )
        if task.cancel_requested or err:
            return err

        write_deploy_files(task.workspace_dir, task)
        write_base_scaffold(task.workspace_dir, task)
        write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
        write_workspace_gitignore(task.workspace_dir)

        return await self._continue_incomplete_regeneration_if_needed(
            task,
            handle=handle,
            engine=engine,
            strategy=strategy,
            baseline_hashes=baseline_hashes,
            baseline_migrations=baseline_migrations,
        )

    async def _continue_incomplete_tasks_if_needed(
        self,
        task: CodegenTask,
        *,
        handle: Any,
        engine: OpenCodeEngine,
        strategy: CodegenStrategy,
        baseline_migrations: set[str],
        max_continuations: int | None = None,
    ) -> tuple[str, str] | None:
        """Reanuda en micro-lotes acotados y reinicia sesión si el modelo rechaza el alcance."""
        pending_tasks = verification_orchestrator.missing_spec_tasks(task)
        if not pending_tasks or task.cancel_requested:
            return None

        effective_max_turns = (
            max_continuations
            if max_continuations is not None
            else max(6, min(len(pending_tasks) + 2, 20))
        )
        stalled_turns = 0
        batch_size = 3
        refusal_before_turn = self._turn_had_model_refusal(task, 0)
        if refusal_before_turn:
            task.session_id = None
            batch_size = 2
            self._mark_model_code_limited(task)
        for turn in range(1, effective_max_turns + 1):
            if task.cancel_requested or not pending_tasks:
                break

            before_fingerprint = workspace_git.workspace_non_e2e_fingerprint(
                task.workspace_dir,
                ignore_migrations_after=baseline_migrations,
            )
            effective_batch = min(batch_size, len(pending_tasks))
            self._emit_and_record_event(
                task,
                status_event(
                    "running",
                    f"El agente pausó con {len(pending_tasks)} tarea(s) pendiente(s); continuando lote de {effective_batch} tarea(s) (turno {turn}/{effective_max_turns})...",
                ),
            )
            continuation_prompt = verification_orchestrator.build_task_continuation_prompt(
                task,
                pending_tasks,
                turn=turn,
                max_turns=effective_max_turns,
                batch_size=batch_size,
            )
            total_input_tokens = (
                task.input_tokens + task.cached_input_tokens + task.cache_creation_tokens
            )
            if total_input_tokens > 10_000_000:
                task.session_id = None

            continuation_started_ms = int(time.time() * 1000)
            turn_start_seq = task.seq_counter
            had_session = bool(task.session_id)
            continuation_error = await self._consume_execution_stream(
                handle,
                engine,
                task,
                strategy,
                prompt_override=continuation_prompt,
                allow_session_fallback=had_session,
            )
            if (
                not task.cancel_requested
                and continuation_error
                and had_session
                and continuation_error.get("code") == "agent_error"
            ):
                task.session_id = None
                continuation_started_ms = int(time.time() * 1000)
                turn_start_seq = task.seq_counter
                continuation_error = await self._consume_execution_stream(
                    handle, engine, task, strategy, prompt_override=continuation_prompt
                )
            if task.cancel_requested:
                return None
            if not task.session_id:
                task.session_id = resolve_workspace_session_id(
                    task.workspace_dir, since_ms=continuation_started_ms
                )
            if continuation_error:
                unpublished = continuation_error.get("_unpublished_event")
                if unpublished is not None:
                    self._emit_and_record_event(task, unpublished)
                return continuation_error.get("code") or "error", continuation_error.get("message") or ""

            write_deploy_files(task.workspace_dir, task)
            write_base_scaffold(task.workspace_dir, task)
            write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
            write_workspace_gitignore(task.workspace_dir)

            after_fingerprint = workspace_git.workspace_non_e2e_fingerprint(
                task.workspace_dir,
                ignore_migrations_after=baseline_migrations,
            )
            pending_tasks = verification_orchestrator.missing_spec_tasks(task)
            turn_refused = self._turn_had_model_refusal(task, turn_start_seq)
            if turn_refused:
                task.session_id = None
                previous_batch = batch_size
                batch_size = max(1, batch_size - 1)
                self._mark_model_code_limited(task)
                self._emit_and_record_event(
                    task,
                    status_event(
                        "running",
                        f"El modelo rechazó la carga del turno; reiniciando sesión limpia con micro-lote de {batch_size} tarea(s)...",
                    ),
                )
            else:
                previous_batch = batch_size

            if after_fingerprint == before_fingerprint:
                stalled_turns += 1
                # Cuando un rechazo acaba de reducir el lote (3->2->1), damos oportunidad al lote más chico antes de abortar.
                max_stalls = 3 if (turn_refused and previous_batch > 1) else 2
                if stalled_turns >= max_stalls:
                    break
            else:
                stalled_turns = 0
        return None

    async def _run_remediation_loop(
        self,
        task: CodegenTask,
        *,
        handle: Any,
        engine: OpenCodeEngine,
        strategy: CodegenStrategy,
        shared_db_sandbox: DatabaseSandbox | None,
        baseline_migrations: set[str],
        prior_git_head: str | None,
    ) -> tuple[list[str], tuple[str, str] | None]:
        """Ciclo de auto-reparación determinista hasta agotar `max_remediation_attempts`."""
        max_remediation_attempts = settings.codegen_max_remediation_attempts
        fatal_problems: list[str] = []
        non_blocking_problems: list[str] = []
        warnings: list[str] = []
        environment_retried = False
        requirements_audit_completed = False
        next_only_e2e = False
        next_skip_backend = False
        checkpoint_commit_sha: str | None = None
        attempt = 0

        while attempt <= max_remediation_attempts:
            if task.cancel_requested:
                break

            is_final_pass = attempt >= max_remediation_attempts
            if next_only_e2e:
                self._emit_and_record_event(
                    task,
                    status_event("verifying", "Revalidando únicamente E2E (sin cambios en src/)..."),
                )
            elif next_skip_backend:
                self._emit_and_record_event(
                    task,
                    status_event("verifying", "Revalidando frontend y E2E (backend sin cambios y ya verificado)..."),
                )
            non_blocking_problems = []
            audit_out: dict[str, Any] = {"reviewed": False, "gaps": []}
            verification_kwargs: dict[str, Any] = {
                "include_e2e": True,
                "run_static_checks": not next_only_e2e,
                "only_e2e": next_only_e2e,
                "treat_non_blocking_as_warnings": is_final_pass,
                "non_blocking_out": non_blocking_problems,
                "db_sandbox": shared_db_sandbox,
                "requirements_audit_runner": (
                    (
                        lambda: requirements_audit.audit_requirements_coverage(
                            task,
                            emit_event=self._emit_and_record_event,
                        )
                    )
                    if not requirements_audit_completed and not next_only_e2e and not task.cancel_requested
                    else None
                ),
                "audit_out": audit_out,
            }
            if next_skip_backend:
                verification_kwargs["skip_backend"] = True
            fatal_problems, warnings = await verification_orchestrator.run_verification_and_collect_issues(
                task,
                **verification_kwargs,
                emit_event=self._emit_and_record_event,
                active_verifiers=self._active_verifiers,
            )
            for warning in warnings:
                self._emit_and_record_event(task, event("text", text=f"▲ Advertencia de despliegue: {warning}"))

            if audit_out.get("reviewed"):
                requirements_audit_completed = True
                audit_gaps = list(audit_out.get("gaps") or [])
                if audit_gaps:
                    if not is_final_pass:
                        fatal_problems.extend(audit_gaps)
                    else:
                        non_blocking_problems.extend(audit_gaps)

            if is_final_pass:
                hard_blockers = verification_orchestrator.hard_verification_blockers(
                    fatal_problems, non_blocking_problems
                )
                if hard_blockers:
                    if any(issue.startswith("Tarea incumplida:") for issue in hard_blockers):
                        self._mark_model_code_limited(task)
                    for non_blocking_issue in non_blocking_problems:
                        self._emit_and_record_event(
                            task,
                            event("text", text=f"✗ Verificación incompleta/fallida: {non_blocking_issue}"),
                        )
                    for blocking_issue in fatal_problems:
                        if blocking_issue not in non_blocking_problems:
                            self._emit_and_record_event(
                                task,
                                event("text", text=f"✗ Fallo bloqueante final: {blocking_issue}"),
                            )
                    summary = (
                        "La generación no completó los requisitos mínimos verificables "
                        f"({len(hard_blockers)} fallo(s) crítico(s): {hard_blockers[0][:240]})."
                    )
                    self._emit_and_record_event(task, error_event("verification_failed", summary))
                    return [], ("verification_failed", summary)

            if not fatal_problems:
                for non_blocking_issue in non_blocking_problems:
                    self._emit_and_record_event(
                        task,
                        event("text", text=f"▲ Advertencia de calidad (no bloqueante): {non_blocking_issue}"),
                    )
                break

            if is_final_pass:
                for non_blocking_issue in non_blocking_problems:
                    self._emit_and_record_event(
                        task,
                        event("text", text=f"▲ Advertencia de calidad (no bloqueante): {non_blocking_issue}"),
                    )
                for blocking_issue in fatal_problems:
                    self._emit_and_record_event(
                        task,
                        event("text", text=f"▲ Advertencia de verificación (se entrega sin bloqueo): {blocking_issue}"),
                    )
                break

            if all(verification_orchestrator.is_environment_problem(problem) for problem in fatal_problems):
                if not environment_retried:
                    environment_retried = True
                    self._emit_and_record_event(
                        task,
                        status_event(
                            "verifying",
                            "Fallo de entorno detectado; reintentando verificación sin consumir un intento de IA",
                        ),
                    )
                    continue
                for blocking_issue in fatal_problems:
                    self._emit_and_record_event(
                        task,
                        event("text", text=f"▲ Advertencia de entorno (se entrega sin bloqueo): {blocking_issue}"),
                    )
                break

            self._emit_and_record_event(
                task,
                status_event(
                    "running",
                    f"Verificación detectó {len(fatal_problems)} problema(s). Solicitando a OpenCode que lo solvente (intento {attempt + 1}/{max_remediation_attempts})...",
                ),
            )
            self._emit_and_record_event(
                task,
                event(
                    "text",
                    text=f"▲ Observaciones a resolver por OpenCode (intento {attempt + 1}/{max_remediation_attempts}):\n"
                    + "\n".join(f"• {blocking_issue}" for blocking_issue in fatal_problems),
                ),
            )

            only_e2e_failed = (
                bool(fatal_problems)
                and not non_blocking_problems
                and all(blocking_issue.startswith("e2e frontend") for blocking_issue in fatal_problems)
            )
            backend_problem_prefixes = (
                "prepare backend",
                "ruff backend",
                "import app",
                "migrations postgres",
                "smoke backend",
                "pytest backend",
                "PostgreSQL de verificación",
                "sandbox_unavailable",
            )
            backend_passed_cleanly = bool(fatal_problems) and not any(
                blocking_issue.startswith(backend_problem_prefixes) or "src/backend" in blocking_issue
                for blocking_issue in fatal_problems
            )
            pre_remediation_non_e2e_fingerprint = (
                workspace_git.workspace_non_e2e_fingerprint(
                    task.workspace_dir,
                    ignore_migrations_after=baseline_migrations,
                )
                if only_e2e_failed
                else ""
            )
            pre_remediation_backend_fingerprint = (
                workspace_git.workspace_backend_fingerprint(
                    task.workspace_dir,
                    ignore_migrations_after=baseline_migrations,
                )
                if backend_passed_cleanly
                else ""
            )

            if shared_db_sandbox is not None:
                await asyncio.to_thread(shared_db_sandbox.reset_dev_database)

            remediation_prompt = verification_orchestrator.build_remediation_prompt(
                task, fatal_problems, attempt + 1, max_remediation_attempts
            )

            remediation_started_ms = int(time.time() * 1000)
            total_input_tokens = task.input_tokens + task.cached_input_tokens + task.cache_creation_tokens
            if total_input_tokens > 10_000_000:
                task.session_id = None
            if attempt == 0 and prior_git_head:
                checkpoint_commit_sha = await asyncio.to_thread(
                    workspace_git.create_git_checkpoint, task.workspace_dir, task.spec_id
                )
            had_session = bool(task.session_id)
            pre_attempt_workspace_fingerprint = workspace_git.workspace_subtree_fingerprint(
                task.workspace_dir,
                ("src",),
                top_files=("Dockerfile", "render.yaml", ".kosmo/e2e/manifest.json"),
                ignore_migrations_after=baseline_migrations,
            )
            remediation_start_seq = task.seq_counter
            remediation_error = await self._consume_execution_stream(
                handle,
                engine,
                task,
                strategy,
                prompt_override=remediation_prompt,
                allow_session_fallback=had_session,
            )
            if (
                not task.cancel_requested
                and remediation_error
                and had_session
                and remediation_error.get("code") == "agent_error"
            ):
                task.session_id = None
                self._emit_and_record_event(
                    task,
                    event("text", text="▲ Sesión previa de OpenCode inválida; reintentando remediación en sesión limpia."),
                )
                remediation_started_ms = int(time.time() * 1000)
                remediation_start_seq = task.seq_counter
                remediation_error = await self._consume_execution_stream(
                    handle, engine, task, strategy, prompt_override=remediation_prompt
                )
            if task.cancel_requested:
                break
            post_attempt_workspace_fingerprint = workspace_git.workspace_subtree_fingerprint(
                task.workspace_dir,
                ("src",),
                top_files=("Dockerfile", "render.yaml", ".kosmo/e2e/manifest.json"),
                ignore_migrations_after=baseline_migrations,
            )
            turn_refused = self._turn_had_model_refusal(task, remediation_start_seq)
            turn_stalled = (
                not remediation_error
                and post_attempt_workspace_fingerprint == pre_attempt_workspace_fingerprint
            )
            if turn_refused or turn_stalled:
                task.session_id = None
                self._mark_model_code_limited(task)
                stall_reason = (
                    "El modelo rechazó la carga de remediación"
                    if turn_refused
                    else "El agente respondió sin aplicar cambios en disco"
                )
                self._emit_and_record_event(
                    task,
                    event(
                        "text",
                        text=f"▲ {stall_reason}; el siguiente intento iniciará sesión limpia.",
                    ),
                )
            elif not task.session_id:
                task.session_id = resolve_workspace_session_id(task.workspace_dir, since_ms=remediation_started_ms)
            if remediation_error:
                err_code = remediation_error.get("code") or "error"
                if (
                    err_code == "timeout"
                    and checkpoint_commit_sha
                    and not static_gates.deploy_contract_fatal(task.workspace_dir, include_frontend=True)
                ):
                    await asyncio.to_thread(workspace_git.restore_git_checkpoint, task.workspace_dir, checkpoint_commit_sha)
                    non_blocking_problems.append(
                        f"Remediación interrumpida ({err_code}): {remediation_error.get('message') or ''}"
                    )
                    self._emit_and_record_event(
                        task,
                        event(
                            "text",
                            text=f"▲ Remediación detenida ({err_code}); se preserva el código válido de Pasada 0 con advertencias.",
                        ),
                    )
                    break
                unpublished = remediation_error.get("_unpublished_event")
                if unpublished is not None:
                    self._emit_and_record_event(task, unpublished)
                return [], (err_code, remediation_error["message"])

            write_deploy_files(task.workspace_dir, task)
            write_base_scaffold(task.workspace_dir, task)
            write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
            write_workspace_gitignore(task.workspace_dir)
            post_remediation_non_e2e_fingerprint = (
                workspace_git.workspace_non_e2e_fingerprint(
                    task.workspace_dir,
                    ignore_migrations_after=baseline_migrations,
                )
                if only_e2e_failed
                else ""
            )
            post_remediation_backend_fingerprint = (
                workspace_git.workspace_backend_fingerprint(
                    task.workspace_dir,
                    ignore_migrations_after=baseline_migrations,
                )
                if backend_passed_cleanly
                else ""
            )
            next_only_e2e = bool(
                only_e2e_failed
                and pre_remediation_non_e2e_fingerprint
                and pre_remediation_non_e2e_fingerprint == post_remediation_non_e2e_fingerprint
                and (task.workspace_dir / "src" / "frontend" / "dist" / "index.html").exists()
            )
            next_skip_backend = bool(
                not next_only_e2e
                and backend_passed_cleanly
                and pre_remediation_backend_fingerprint
                and pre_remediation_backend_fingerprint == post_remediation_backend_fingerprint
            )
            if not next_only_e2e and not next_skip_backend:
                workspace_git.remove_draft_migrations(task.workspace_dir, baseline_migrations)
            attempt += 1

        delivery_warnings = list(dict.fromkeys([*warnings, *non_blocking_problems, *fatal_problems]))
        return delivery_warnings, None

    async def _push_verified_workspace(
        self, task: CodegenTask, artifacts: CodegenArtifacts
    ) -> dict[str, Any] | None:
        """Publica el commit verificado en GitHub; devuelve None si falla el push."""
        self._emit_and_record_event(task, status_event("pushing", "subiendo commit a GitHub"))
        message = workspace_git.commit_message(task)
        try:
            return await asyncio.to_thread(
                GitHubService().commit_and_push_workspace,
                task.user_id,
                task.repo_name,
                task.branch,
                str(task.workspace_dir),
                message,
                process_cb=lambda git_process: self._register_git_subprocess(task.run_id, git_process),
            )
        except HTTPException as exc:
            safe_detail = redact_secrets(str(exc.detail), task.api_keys.values())
            telemetry_and_persistence.persist_generation_state_safely(
                task,
                artifacts,
                {},
                status="push_failed",
                generated=True,
                error=f"GitHub: {safe_detail}",
            )
            self._emit_and_record_event(task, error_event("github_push_failed", f"GitHub: {safe_detail}"))
            return None

    async def _cleanup_after_pipeline(
        self,
        task: CodegenTask,
        *,
        strategy: CodegenStrategy,
        handle: Any,
        shared_db_sandbox: DatabaseSandbox | None,
        prior_git_head: str | None,
        push_ok: bool,
        outcome: str,
        started_monotonic: float,
        artifacts: CodegenArtifacts,
        commit_info: dict[str, Any],
        delivery_warnings: list[str],
    ) -> None:
        """Limpia sandbox, contenedores/efímeros y finaliza stream SSE."""
        try:
            active = self.get_active_generation(task.project_id)
            owns_workspace = active is None or active.run_id == task.run_id
            should_purge = task.cancel_requested and owns_workspace
            is_regeneration = bool(getattr(task, "is_regeneration", False))
            failed_run = outcome not in ("completed", "push_failed")
            preserve_prior_specs = bool(
                (is_regeneration or (task.spec_id and task.implemented_spec_ids))
                and task.retention == "keep"
            )
            delete_failed_workspace = (
                failed_run
                and owns_workspace
                and task.retention == "delete"
            )
            retain = True
            if handle is not None:
                if (
                    (should_purge and not preserve_prior_specs)
                    or delete_failed_workspace
                    or (task.retention == "delete" and push_ok)
                ):
                    retain = False
                strategy.cleanup(handle, retain_files=retain)
                if (should_purge and not preserve_prior_specs) or delete_failed_workspace:
                    with contextlib.suppress(Exception):
                        if handle.workspace_dir.exists():
                            shutil.rmtree(handle.workspace_dir, ignore_errors=True)
            if shared_db_sandbox is not None:
                self._active_db_sandboxes.pop(task.run_id, None)
                with contextlib.suppress(Exception):
                    shared_db_sandbox.close()
            if (
                handle is not None
                and retain
                and prior_git_head
                and (should_purge or failed_run)
            ):
                await asyncio.to_thread(workspace_git.restore_git_baseline, handle.workspace_dir, prior_git_head)
            if should_purge and not is_regeneration:
                with contextlib.suppress(Exception):
                    self.reset_project_code(
                        task.user_id,
                        task.project_id,
                        spec_id=task.spec_id,
                        _ignore_active_run_id=task.run_id,
                    )
                if preserve_prior_specs and handle is not None:
                    with contextlib.suppress(Exception):
                        _remove_symlinks(handle.workspace_dir)
                        workspace_git.cleanup_ephemeral_artifacts(handle.workspace_dir)
            elif handle is not None and retain:
                with contextlib.suppress(Exception):
                    _remove_symlinks(handle.workspace_dir)
                    workspace_git.cleanup_ephemeral_artifacts(handle.workspace_dir)
            if task.cancel_requested:
                outcome = "cancelled"
            duration_minutes = round((time.monotonic() - started_monotonic) / 60, 2)
            finish_extra: dict[str, Any] = {
                "files_count": len(artifacts.files),
                "commit_sha": commit_info.get("commit_sha"),
                "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
                "duration_minutes": duration_minutes,
            }
            if delivery_warnings:
                finish_extra["warnings"] = delivery_warnings
            self._finalize_generation_stream(task, outcome, finish_extra)
            self._schedule_task_expiration(task)
        finally:
            task._cleanup_pending = False

    async def _verify_and_push_existing_workspace(self, task: CodegenTask) -> None:
        """Publica el workspace verificado sin invocar IA ni borrar sus archivos/documentos."""
        started = time.monotonic()
        outcome = "error"
        git_commit_info: dict[str, Any] = {}
        task._cleanup_pending = True
        try:
            lock_guard_violation = self._check_concurrency_and_lock_guards(task)
            if lock_guard_violation:
                raise CodegenError(*lock_guard_violation, status_code=409)
            self._emit_and_record_event(task, status_event("queued"))
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                self._validate_generation_prerequisites(task)
                write_deploy_files(task.workspace_dir, task)
                write_base_scaffold(task.workspace_dir, task)
                write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
                write_workspace_gitignore(task.workspace_dir)
                artifacts = OpenCodeEngine().collect(task.workspace_dir)
                if not artifacts.files:
                    raise CodegenError("workspace_missing", "No hay archivos de código local para publicar", 409)
                await verification_orchestrator.verify_artifact_contract(
                    task,
                    emit_event=self._emit_and_record_event,
                    active_verifiers=self._active_verifiers,
                )
                if task.cancel_requested:
                    raise CodegenError("cancelled", "Publicación cancelada; el código local se conserva")
                _remove_symlinks(task.workspace_dir)
                write_workspace_gitignore(task.workspace_dir)
                self._emit_and_record_event(task, status_event("pushing", "publicando código existente en GitHub"))
                git_commit_info = await asyncio.to_thread(
                    GitHubService().commit_and_push_workspace,
                    task.user_id, task.repo_name, task.branch,
                    str(task.workspace_dir), workspace_git.commit_message(task),
                    process_cb=lambda git_process: self._register_git_subprocess(task.run_id, git_process),
                )
                duration = round((time.monotonic() - started) / 60, 2)
                telemetry_and_persistence.save_code_generation_document(
                    task,
                    artifacts,
                    git_commit_info,
                    status="completed",
                    generated=True,
                    duration_minutes=duration,
                )
                git_commit_info.update(files_count=len(artifacts.files), repo_url=f"https://github.com/{task.repo_name}", duration_minutes=duration)
                outcome = "completed"
                self._emit_and_record_event(task, done_event("ok", files_count=len(artifacts.files), summary="", commit_sha=git_commit_info.get("commit_sha"), repo_url=git_commit_info["repo_url"], duration_minutes=duration))
        except CodegenError as exc:
            outcome = "cancelled" if exc.code == "cancelled" else "error"
            self._emit_and_record_event(task, error_event(exc.code, redact_secrets(exc.message, task.api_keys.values())))
        except HTTPException as exc:
            outcome = "push_failed"
            self._emit_and_record_event(
                task,
                error_event("github_push_failed", f"GitHub: {redact_secrets(str(exc.detail), task.api_keys.values())}"),
            )
        except Exception:
            logger.exception("No se pudo publicar el código existente del run %s", task.run_id)
            self._emit_and_record_event(task, error_event("internal", "No se pudo completar la publicación; el código local se conserva"))
        finally:
            try:
                # Un fallo de publicación nunca invalida la generación anterior ni borra el workspace.
                self._finalize_generation_stream(task, outcome, git_commit_info)
                self._schedule_task_expiration(task)
            finally:
                task._cleanup_pending = False

    def cancel_generation(self, run_id: str) -> None:
        task = self._active_generation_tasks.get(run_id)
        if task is None or getattr(task, "finished", False) is True:
            return
        task.cancel_requested = True

        try:
            running_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        def _abort_runtime() -> None:
            running_process = task.process
            if running_process is not None:
                if hasattr(running_process, "kill") and callable(running_process.kill):
                    with contextlib.suppress(Exception):
                        running_process.kill()
                else:
                    from app.modules.codegen.engine import kill_process_tree

                    kill_process_tree(running_process)
            verifier = self._active_verifiers.pop(run_id, None)
            if verifier is not None:
                with contextlib.suppress(Exception):
                    verifier.close()
            db_sandbox = self._active_db_sandboxes.pop(run_id, None)
            if db_sandbox is not None:
                with contextlib.suppress(Exception):
                    db_sandbox.close()
            git_subprocess = self._active_git_subprocesses.pop(run_id, None)
            if git_subprocess is not None:
                from app.modules.codegen.engine import kill_process_tree

                kill_process_tree(git_subprocess)

        if running_loop is not None:
            threading.Thread(
                target=_abort_runtime,
                name=f"kosmo-cancel-{run_id[:12]}",
                daemon=True,
            ).start()
        else:
            _abort_runtime()

        self._emit_and_record_event(task, error_event("cancelled", "Cancelado por el usuario"))

        def _notify_close() -> None:
            for queue in list(task.subscribers or ()):
                with contextlib.suppress(Exception):
                    queue.put_nowait(None)
            if hasattr(task.subscribers, "clear"):
                with contextlib.suppress(Exception):
                    task.subscribers.clear()

        loop = getattr(task, "_loop", None)
        if loop is not None and loop is not running_loop and getattr(loop, "is_running", lambda: False)():
            loop.call_soon_threadsafe(_notify_close)
        else:
            _notify_close()
        task.finished = True
        task.final_info = {"status": "cancelled", "error": "Cancelado por el usuario"}
        if getattr(task, "publish_only", False) is not True:
            telemetry_and_persistence.persist_generation_state_safely(
                task,
                CodegenArtifacts(),
                {},
                status="cancelled",
                generated=False,
                error="Cancelado por el usuario",
            )

    # ── Reconexión (estándar SSE) ────────────────────────────────────────

    async def subscribe_generation_events(self, user_id: str, run_id: str, after: int = 0) -> AsyncIterator[CodegenEvent]:
        """Replay de eventos faltantes (seq > after) + transmisión en vivo."""
        task = self._active_generation_tasks.get(run_id)
        if task is None or task.user_id != user_id:
            raise CodegenError("run_not_found", "La generación no existe o ya expiró", 404)

        queue: asyncio.Queue[CodegenEvent | None] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_MAX)
        task.subscribers.add(queue)
        highest_replayed_seq = after

        try:
            # Replay desde el log asegurando no perder eventos emitidos durante la conexión
            for logged_event_entry in list(task.event_log):
                if logged_event_entry["seq"] > after:
                    yield CodegenEvent(kind=logged_event_entry["kind"], payload=logged_event_entry["payload"], seq=logged_event_entry["seq"])
                    highest_replayed_seq = max(highest_replayed_seq, logged_event_entry["seq"])

            if task.finished and not any(
                event_entry["seq"] > highest_replayed_seq for event_entry in task.event_log
            ):
                return

            while True:
                try:
                    replayed_or_live_event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    if task.finished:
                        break
                    yield CodegenEvent(kind="ping", payload={})
                    continue
                if replayed_or_live_event is None:
                    break
                if replayed_or_live_event.seq is not None and replayed_or_live_event.seq <= highest_replayed_seq:
                    continue
                yield replayed_or_live_event
                if replayed_or_live_event.seq is not None:
                    highest_replayed_seq = max(highest_replayed_seq, replayed_or_live_event.seq)
                if task.finished and queue.empty():
                    break
                if queue not in task.subscribers and queue.empty():
                    break
        finally:
            task.subscribers.discard(queue)

    def get_generation_status(self, user_id: str, run_id: str) -> dict[str, Any] | None:
        task = self._active_generation_tasks.get(run_id)
        if task is None or task.user_id != user_id:
            return None
        final_summary = task.final_info
        return {
            "run_id": task.run_id,
            "active": not task.finished,
            "status": "running" if not task.finished else final_summary.get("status", "unknown"),
            "project_id": task.project_id,
            "project_name": getattr(task, "project_name", ""),
            "spec_id": task.spec_id,
            "spec_name": task.spec_name,
            "started_at": task.started_at,
            "files_count": final_summary.get("files_count"),
            "commit_sha": final_summary.get("commit_sha"),
            "repo_url": final_summary.get("repo_url"),
            "duration_minutes": final_summary.get("duration_minutes"),
            "usage": final_summary.get("usage"),
            "error": final_summary.get("error"),
            "warnings": final_summary.get("warnings"),
        }

    def list_active_generations(self, user_id: str, project_id: str | None = None) -> list[dict[str, Any]]:
        generation_runs = []
        for task in list(self._active_generation_tasks.values()):
            if task.user_id != user_id:
                continue
            if project_id and task.project_id != project_id:
                continue
            generation_runs.append(self.get_generation_status(user_id, task.run_id) or {})
        return generation_runs

    # ── Huérfanos y Persistencia (Façade) ────────────────────────────────

    @staticmethod
    def cleanup_orphaned_generation_processes() -> None:
        """Mata procesos huérfanos de reinicios previos del backend."""
        telemetry_and_persistence.cleanup_orphaned_generation_processes()

    @staticmethod
    def find_persisted_spec_id_for_generation(user_id: str, project_id: str, run_id: str) -> str | None:
        """Busca el `spec_id` asociado a un `run_id` persistido en BD si expiró en RAM."""
        return telemetry_and_persistence.find_persisted_spec_id_for_generation(user_id, project_id, run_id)

    def reset_project_code(
        self,
        user_id: str,
        project_id: str,
        spec_id: str | None = None,
        *,
        _ignore_active_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Elimina el registro de fases generadas en BD y purga el workspace local."""
        return telemetry_and_persistence.reset_project_code(
            user_id,
            project_id,
            spec_id=spec_id,
            get_active_generation=self.get_active_generation,
            _ignore_active_run_id=_ignore_active_run_id,
        )
