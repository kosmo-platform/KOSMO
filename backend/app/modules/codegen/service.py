"""CodegenService — orquestador (Façade) del módulo de generación de código.

Responsabilidades (en orden):
  1. build_task: credenciales (ApiKeysService), slot "code" (AgentConfigService) con
      fallback del catálogo único, artefactos (documents/specs) y contexto del proyecto.
  2. preflight: lock → binario opencode → keys LLM → slot code → GitHub (si aplica).
  3. pipeline (background task): cola + semáforo global + lock por proyecto →
     provision → (clone restore si retention=delete) → ejecución → collect →
     commit/push (backend) → doc_key="code" → cleanup(retain_files según retention).

Broadcast/reconexión (estándar SSE):
  - `start()` registra el run y lanza `_pipeline()` como tarea de background: la
    desconexión del cliente NUNCA cancela la generación. El streaming (inicial y
    reconexiones) lee de `attach()`, que hace replay del `event_log` (últimos 500,
    con `seq` monótono) y luego transmite en vivo vía colas de suscriptores.
  - El resultado final SIEMPRE se persiste en BD (doc_key="code") con su `status`
    (completed|error|timeout|cancelled|internal) y `duration_minutes`.
  - Gracia post-fin: el run permanece consultable 10 min tras terminar.
  - `reap_orphans()` (al arrancar la app) mata procesos opencode huérfanos de
    reinicios previos del backend vía los archivos `.run.pid` del workspace.
"""
from __future__ import annotations

import ast
import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.crypto import redact_secrets
from app.core.provider_catalog import (
    LLM_PROVIDERS,
    default_model_for,
    is_opencode_model_supported,
    models_for,
    opencode_default_model_for,
    opencode_models_for,
)
from app.core.workspace import project_workspace
from app.db.session import get_sync_session
from app.modules.agents.config_service import AgentConfigService
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser
from app.modules.codegen import static_gates
from app.modules.codegen.contracts import ArchitectureContract, workspace_file_summary
from app.modules.codegen.db_profiles import get_db_target, ui_language_policy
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
from app.modules.codegen.project_context import build_project_context_from_docs
from app.modules.codegen.schemas import CodegenArtifacts, CodegenRequest, CodegenTask
from app.modules.codegen.strategies import ContainerStrategy, strategy_for
from app.modules.codegen.strategies._container_runtime import RuntimeEnvironment
from app.modules.codegen.tasks_contract import (
    normalize_task_plan,
    tasks_as_json,
    validate_task_plan,
    verify_task_files,
)
from app.modules.codegen.technical_requirements import (
    DOC_KEY as TECHNICAL_REQUIREMENTS_DOC_KEY,
)
from app.modules.codegen.technical_requirements import (
    _extract_json as extract_technical_json,
)
from app.modules.codegen.technical_requirements import (
    build_batch_messages as build_technical_batch_messages,
)
from app.modules.codegen.technical_requirements import (
    build_global_metadata_messages as build_technical_global_messages,
)
from app.modules.codegen.technical_requirements import (
    build_messages as build_technical_requirements_messages,
)
from app.modules.codegen.technical_requirements import (
    chunk_requirement_sections,
    merge_technical_contract_parts,
    split_requirement_sections,
    validate_requirements_batch,
    with_generation_state,
)
from app.modules.codegen.technical_requirements import (
    content_hash as technical_content_hash,
)
from app.modules.codegen.technical_requirements import (
    fallback as technical_requirements_fallback,
)
from app.modules.codegen.technical_requirements import (
    validate as validate_technical_requirements,
)
from app.modules.codegen.templates import (
    _remove_symlinks,
    write_base_scaffold,
    write_deploy_files,
    write_kosmo_verification_assets,
    write_manifest,
    write_workspace_gitignore,
)
from app.modules.codegen.traceability import build_traceability, verify_executed_tests
from app.modules.codegen.verification import (
    DatabaseSandbox,
    PostgresSandbox,
    SandboxVerifier,
    create_db_sandbox,
)
from app.modules.github.service import GitHubService
from app.modules.projects.models import Document, Project, Spec

_read_generated_text = static_gates.read_generated_text


PROJECT_DOC_KEYS = ("brief", "roadmap", "steering")
SPEC_DOC_KEYS = (
    "overview", "requirements", "design", "design_files", "tasks",
    "technical_requirements", "design_doc", "design_research", "design_review",
)

EVENT_LOG_MAX = 500
MIN_EXISTING_TASKS_LENGTH = 50
MIN_GENERATED_TASKS_LENGTH = 30
SUBSCRIBER_QUEUE_MAX = 100
FINISH_GRACE_SECONDS = 600  # gracia post-fin: el run sigue consultable 10 min

logger = logging.getLogger("codegen")


class CodegenError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class CodegenService:
    _semaphore = asyncio.Semaphore(settings.codegen_max_concurrent)
    _project_locks: ClassVar[dict[str, asyncio.Lock]] = {}
    _runs: ClassVar[dict[str, CodegenTask]] = {}
    _active_verifiers: ClassVar[dict[str, SandboxVerifier]] = {}
    _active_postgres: ClassVar[dict[str, DatabaseSandbox]] = {}
    _active_git_procs: ClassVar[dict[str, Any]] = {}
    _bg_tasks: ClassVar[set[asyncio.Task[Any]]] = set()

    # ── Construcción del task ────────────────────────────────────────────

    def build_task(
        self,
        current_user: CurrentUser,
        project_id: str,
        payload: CodegenRequest,
        *,
        defer_synthesis: bool = False,
    ) -> CodegenTask:
        if settings.app_env.lower() in ("production", "prod") and settings.codegen_strategy.strip().lower() == "local":
            raise CodegenError(
                "codegen_strategy_invalid",
                "CODEGEN_STRATEGY=local no está permitido en producción; usa container/docker.",
                400,
            )
        token = current_user.access_token
        try:
            p_uuid = uuid.UUID(str(project_id).strip())
            u_uuid = uuid.UUID(str(current_user.id).strip())
            spec_id = str(uuid.UUID(str(payload.spec_id).strip())) if payload.spec_id else None
        except (ValueError, TypeError, AttributeError):
            raise CodegenError("project_not_found", "Proyecto no encontrado", 404) from None
        project_id = str(p_uuid)
        user_id = str(u_uuid)

        with get_sync_session() as session:
            project = session.get(Project, p_uuid)
            if not project or project.deleted_at is not None or project.owner_id != u_uuid:
                raise CodegenError("project_not_found", "Proyecto no encontrado", 404)
            project_name = project.name or "Proyecto"
            content_language = project.content_language if project.content_language in ("es", "en") else "es"
            github_repo_name = project.github_repo_name
            github_branch = project.github_branch or "main"

            spec_stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
            spec_entities = list(session.execute(spec_stmt).scalars().all())
            specs = [
                {
                    "id": str(s.id),
                    "name": s.name,
                    "description": s.description or "",
                    "position": s.position,
                    "dependencies": [str(d.id) for d in (s.dependencies or [])],
                }
                for s in spec_entities
            ]

            spec_name = None
            spec_description = ""
            spec_dependencies: list[str] = []
            if spec_id:
                spec_info = next((s for s in specs if s.get("id") == spec_id), None)
                if spec_info is None:
                    raise CodegenError("spec_not_found", "Especificación no encontrada en el proyecto", 404)
                spec_name = spec_info.get("name")
                spec_description = str(spec_info.get("description") or "")
                dependency_ids = list(spec_info.get("dependencies") or [])
                spec_dependencies = [
                    next(
                        (s.get("name") for s in specs if s.get("id") == dependency_id),
                        dependency_id,
                    )
                    for dependency_id in dependency_ids
                ]

            doc_stmt = select(Document.doc_key, Document.spec_id, Document.content, Document.generated).where(
                Document.project_id == p_uuid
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
        # Los hashes viven dentro del contrato oculto. Si cambian requisitos, visión o diseño,
        # se invalida el contrato y el plan de tareas aunque los IDs REQ sigan iguales.
        if spec_id:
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
        api_keys = ApiKeysService().get_keys(token, user_id)
        if payload.publish_only and not publishable:
            raise CodegenError("code_not_generated", "No hay código verificado para publicar en esta especificación", 409)
        provider, model = ("", "") if payload.publish_only else self._resolve_slot(token, user_id, project_id, api_keys)

        should_synthesize_tasks = bool(spec_id and not payload.publish_only and provider and model)
        pending_synthesis: dict[str, Any] | None = None
        if should_synthesize_tasks:
            from app.modules.codegen.lock import CodegenLock, LockedError

            busy = self.active_run(project_id) is not None
            try:
                CodegenLock(token, project_id).assert_codegen_allowed(spec_id, busy)
            except LockedError as exc:
                raise CodegenError(exc.code, exc.message, 409) from exc

            synth_kwargs: dict[str, Any] = {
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
            }
            if defer_synthesis:
                pending_synthesis = {
                    **synth_kwargs,
                    "github_repo_name": github_repo_name,
                    "github_branch": github_branch,
                    "token": token,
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
                            token,
                            user_id,
                            github_repo_name,
                            github_branch,
                            str(workspace_dir),
                            pull_if_present=True,
                        )
                self._ensure_technical_requirements(**synth_kwargs)
                self._ensure_headless_tasks(**synth_kwargs)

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
            prompt="",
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
            _pending_synthesis=pending_synthesis,
        )
        return task

    _COLD_START_DEFAULT_MODELS: ClassVar[dict[str, str]] = {
        "openai": "gpt-4o",
        "google": "gemini-2.5-flash",
        "anthropic": "claude-sonnet-4-5",
        "deepseek": "deepseek-chat",
    }

    @staticmethod
    def _resolve_slot(access_token: str, user_id: str, project_id: str, api_keys: dict[str, str]) -> tuple[str, str]:
        configs = AgentConfigService().get_or_default(access_token, user_id, project_id)
        slot = configs.get("code") or {}
        provider = (slot.get("provider") or "").strip()
        model = (slot.get("model") or "").strip()

        if not provider or not api_keys.get(provider):
            provider = next((p for p in LLM_PROVIDERS if api_keys.get(p)), "")
            model = ""

        if not provider:
            return "", ""

        catalog_models = models_for(provider)
        catalog_default = default_model_for(provider)
        if not catalog_models and not catalog_default:
            available_models: list[str] = []
            default_choice = ""
        else:
            available_models = [
                m for m in catalog_models if is_opencode_model_supported(provider, m)
            ] or opencode_models_for(provider)
            default_choice = (
                catalog_default
                if catalog_default and is_opencode_model_supported(provider, catalog_default)
                else (available_models[0] if available_models else opencode_default_model_for(provider))
            )

        if model and (
            (available_models and model not in available_models)
            or not is_opencode_model_supported(provider, model)
        ):
            model = default_choice
        if not model:
            model = default_choice or CodegenService._COLD_START_DEFAULT_MODELS.get(provider, "")
        return provider, model

    @classmethod
    def _has_tasks_specification(cls, documents: dict[str, Any], spec_id: str) -> bool:
        spec_documents = documents.get("specs", {}).get(spec_id, {})
        existing_tasks = spec_documents.get("tasks", "")
        return bool(existing_tasks and len(str(existing_tasks).strip()) >= MIN_EXISTING_TASKS_LENGTH)

    @classmethod
    def _invoke_with_continuation(
        cls,
        chat_model: Any,
        messages: list[Any],
        tracker: Any,
        *,
        json_mode: bool = False,
        max_continuations: int = 2,
    ) -> str:
        """Invoca un LLM y reanuda automáticamente si el proveedor corta la salida por límite de tokens."""
        from app.modules.agents.common.content_sanitizers import (
            extract_response_text,
            is_model_output_truncated,
            strip_markdown_code_fences,
        )

        def _strip_edge_fence(text: str) -> str:
            cleaned = re.sub(r"^\s*```(?:json|markdown|md)?[ \t]*\r?\n?", "", text)
            return re.sub(r"\r?\n?```\s*$", "", cleaned)

        response = chat_model.invoke(messages, config={"callbacks": [tracker]})
        accumulated = extract_response_text(response)
        if json_mode:
            accumulated = _strip_edge_fence(accumulated)

        for _ in range(max_continuations):
            truncated, _ = is_model_output_truncated(response)
            if not truncated or not accumulated.strip():
                break
            anchor = accumulated[-400:]
            fmt_hint = (
                "Continúa exactamente la salida JSON válida hasta cerrar '}' sin abrir otro objeto ni usar bloques ```."
                if json_mode
                else "Continúa exactamente las tareas pendientes en el mismo formato Markdown hasta terminar el plan."
            )
            cont_prompt = (
                "Tu respuesta anterior alcanzó el límite de tokens de salida y fue interrumpida.\n"
                f"El texto generado hasta ahora termina exactamente así:\n«««\n{anchor}\n»»»\n\n"
                f"{fmt_hint}\n"
                "NO repitas el texto previo ni agregues preámbulos."
            )
            cont_messages = [
                *messages,
                AIMessage(content=accumulated),
                HumanMessage(content=cont_prompt),
            ]
            response = chat_model.invoke(cont_messages, config={"callbacks": [tracker]})
            new_chunk = extract_response_text(response)
            if json_mode:
                new_chunk = _strip_edge_fence(new_chunk)
            if not new_chunk.strip():
                break
            for overlap in range(min(120, len(accumulated), len(new_chunk)), 11, -1):
                if accumulated.endswith(new_chunk[:overlap]):
                    new_chunk = new_chunk[overlap:]
                    break
            if json_mode or accumulated.endswith(("\n", " ")) or new_chunk.startswith(("\n", " ")):
                accumulated += new_chunk
            else:
                accumulated = f"{accumulated.rstrip()}\n{new_chunk.lstrip()}"

        return (_strip_edge_fence(accumulated) if json_mode else strip_markdown_code_fences(accumulated)).strip()

    @classmethod
    def _generate_tasks_plan(
        cls,
        project_id: str,
        user_id: str,
        spec_id: str,
        spec_name: str | None,
        spec_description: str,
        spec_dependencies: list[str],
        overview_text: str,
        requirements_text: str,
        steering_text: str,
        provider: str,
        model: str,
        api_key: str,
        design_files: str = "",
        design_classes: str = "",
        architecture_contract: str = "",
        incremental_context: str = "",
        technical_requirements: str = "",
        validation_errors: list[str] | None = None,
    ) -> str | None:
        try:
            from app.modules.agents.common.model_factory import get_chat_model
            from app.modules.agents.prompts.tasks_prompts import build_tasks_prompt_messages
            from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

            chat_model = get_chat_model(provider, model, api_key, temperature=0.0)
            messages = build_tasks_prompt_messages(
                spec_info={
                    "name": spec_name or "Módulo",
                    "id": spec_id,
                    "description": spec_description,
                    "dependencies": ", ".join(spec_dependencies) or "Ninguna",
                },
                overview_text=overview_text,
                requirements_text=requirements_text,
                design_files=design_files,
                design_classes=design_classes,
                steering_text=steering_text,
                architecture_contract=architecture_contract,
                incremental_context=incremental_context,
                technical_requirements=technical_requirements,
                validation_errors=validation_errors,
            )
            tracker = TokenUsageLoggerCallback(
                project_id=project_id,
                user_id=user_id,
                feature="code_generation",
                stage="Tareas",
                agent_role="Planificador",
                provider=provider,
                model=model,
            )
            sanitized_content = cls._invoke_with_continuation(
                chat_model, messages, tracker, json_mode=False, max_continuations=3
            )

            if len(sanitized_content) >= MIN_GENERATED_TASKS_LENGTH:
                return sanitized_content
            return None
        except Exception as exc:
            cls._raise_if_fatal_provider_error(exc)
            logger.warning("[CodegenService] No se pudo derivar tareas para spec %s: %s", spec_id, exc)
            return None

    @staticmethod
    def _raise_if_fatal_provider_error(exc: Exception) -> None:
        from app.modules.codegen.engine import _extract_error_status_code, classify_provider_error

        classified = classify_provider_error(str(exc), _extract_error_status_code(exc))
        if classified:
            err_code, err_msg = classified
            raise CodegenError(err_code, err_msg, 400) from exc

    @classmethod
    def _invoke_technical_messages(
        cls,
        *,
        project_id: str,
        user_id: str,
        spec_id: str,
        provider: str,
        model: str,
        api_key: str,
        messages: list[Any],
        validation_errors: list[str] | None = None,
        max_continuations: int = 2,
    ) -> str | None:
        try:
            from app.modules.agents.common.model_factory import get_chat_model
            from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

            final_messages = list(messages)
            if validation_errors:
                final_messages.append(
                    HumanMessage(
                        content=(
                            "Corrige obligatoriamente estos errores de la salida anterior:\n"
                            + "\n".join(f"- {issue}" for issue in validation_errors)
                        )
                    )
                )
            chat_model = get_chat_model(provider, model, api_key, temperature=0.0)
            tracker = TokenUsageLoggerCallback(
                project_id=project_id,
                user_id=user_id,
                feature="code_generation",
                stage="ContratoTecnico",
                agent_role="Arquitecto",
                provider=provider,
                model=model,
            )
            return cls._invoke_with_continuation(
                chat_model,
                final_messages,
                tracker,
                json_mode=True,
                max_continuations=max_continuations,
            )
        except Exception as exc:
            cls._raise_if_fatal_provider_error(exc)
            logger.warning("[CodegenService] No se pudo generar contrato técnico para spec %s: %s", spec_id, exc)
            return None

    @classmethod
    def _generate_technical_contract(
        cls,
        *,
        project_id: str,
        user_id: str,
        spec_id: str,
        spec_name: str | None,
        requirements_text: str,
        overview_text: str,
        design_files: str,
        design_classes: str,
        steering_text: str,
        provider: str,
        model: str,
        api_key: str,
        architecture_contract: str,
        incremental_context: str,
        validation_errors: list[str] | None = None,
        content_language: str = "es",
    ) -> str | None:
        del architecture_contract
        contract = ArchitectureContract.for_spec(spec_name, spec_id)
        messages = build_technical_requirements_messages(
            spec_name=spec_name,
            requirements_text=requirements_text,
            overview_text=overview_text,
            design_files=design_files,
            design_classes=design_classes,
            steering_text=steering_text,
            contract=contract,
            incremental_context=incremental_context,
            content_language=content_language,
        )
        return cls._invoke_technical_messages(
            project_id=project_id,
            user_id=user_id,
            spec_id=spec_id,
            provider=provider,
            model=model,
            api_key=api_key,
            messages=messages,
            validation_errors=validation_errors,
        )

    @classmethod
    def _generate_chunked_technical_contract(
        cls,
        *,
        project_id: str,
        user_id: str,
        spec_id: str,
        spec_name: str | None,
        preamble: str,
        sections: list[tuple[str, str]],
        requirements_text: str,
        overview_text: str,
        design_files: str,
        design_classes: str,
        steering_text: str,
        provider: str,
        model: str,
        api_key: str,
        contract: ArchitectureContract,
        incremental_context: str,
        content_language: str = "es",
    ) -> tuple[dict[str, Any], list[str]]:
        """Genera contrato técnico por lotes paralelos (metadatos globales + chunks de 4 REQ)."""
        global_doc: dict[str, Any] | None = None
        global_errors: list[str] = []
        global_msgs = build_technical_global_messages(
            spec_name=spec_name,
            requirements_text=requirements_text,
            overview_text=overview_text,
            design_files=design_files,
            design_classes=design_classes,
            steering_text=steering_text,
            contract=contract,
            incremental_context=incremental_context,
            content_language=content_language,
        )
        from app.modules.codegen.technical_requirements import sanitize_e2e_ui_flows

        for _ in range(2):
            raw_global = cls._invoke_technical_messages(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                provider=provider,
                model=model,
                api_key=api_key,
                messages=global_msgs,
                validation_errors=global_errors or None,
                max_continuations=1,
            ) or ""
            parsed_global = extract_technical_json(raw_global)
            if isinstance(parsed_global, dict):
                global_doc = parsed_global
                e2e_errs = sanitize_e2e_ui_flows(
                    parsed_global,
                    incremental_context=incremental_context,
                    autofix_emails=True,
                )
                if not e2e_errs:
                    break
                global_errors = [
                    "Corrige únicamente los siguientes errores en `ui.flows` manteniendo el mismo JSON global:",
                    *e2e_errs,
                ]
                continue
            global_errors = ["La respuesta global anterior no fue un JSON válido. Devuelve únicamente el JSON global."]

        has_ui = bool(
            global_doc
            and (
                (global_doc.get("quality") or {}).get("has_ui")
                or (global_doc.get("ui") or {}).get("routes")
            )
        )
        if global_doc is None:
            has_ui = "src/frontend" in (design_files or "")

        batches = chunk_requirement_sections(sections, batch_size=4)

        def _process_batch(batch: list[tuple[str, str]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
            expected_ids = {rid for rid, _ in batch}
            collected: dict[str, dict[str, Any]] = {}
            batch_issues: list[str] = []
            batch_msgs = build_technical_batch_messages(
                spec_name=spec_name,
                preamble=preamble,
                batch_sections=batch,
                overview_text=overview_text,
                design_files=design_files,
                design_classes=design_classes,
                steering_text=steering_text,
                contract=contract,
                incremental_context=incremental_context,
                has_ui=has_ui,
                content_language=content_language,
            )
            for _ in range(3):
                raw_batch = cls._invoke_technical_messages(
                    project_id=project_id,
                    user_id=user_id,
                    spec_id=spec_id,
                    provider=provider,
                    model=model,
                    api_key=api_key,
                    messages=batch_msgs,
                    validation_errors=batch_issues or None,
                ) or ""
                by_id, batch_issues = validate_requirements_batch(
                    raw_batch, expected_ids, has_ui=has_ui
                )
                for rid, item in by_id.items():
                    if rid in expected_ids:
                        collected[rid] = item
                if not batch_issues:
                    break
            return collected, batch_issues

        merged_reqs: dict[str, dict[str, Any]] = {}
        unresolved_issues: list[str] = []
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(batches)))) as pool:
            for batch_reqs, batch_issues in pool.map(_process_batch, batches):
                merged_reqs.update(batch_reqs)
                unresolved_issues.extend(batch_issues)

        ordered_ids = [rid for rid, _ in sections]
        missing_ids = [rid for rid in ordered_ids if rid not in merged_reqs]
        if missing_ids:
            fb_doc = technical_requirements_fallback(requirements_text, contract)
            fb_map = {
                str(item.get("id")): item
                for item in fb_doc.get("requirements", [])
                if isinstance(item, dict) and item.get("id")
            }
            for rid in missing_ids:
                if rid in fb_map:
                    merged_reqs[rid] = fb_map[rid]
            unresolved_issues.append(
                "Requisitos en recuperación tras lote: " + ", ".join(missing_ids)
            )

        merged_doc = merge_technical_contract_parts(
            global_doc,
            merged_reqs,
            ordered_ids,
            contract,
            fallback=bool(missing_ids),
        )
        validated_doc, final_issues = validate_technical_requirements(
            json.dumps(merged_doc, ensure_ascii=False), requirements_text, contract
        )
        return (validated_doc or merged_doc), (final_issues or unresolved_issues)

    @classmethod
    def _candidate_synthesis_models(
        cls,
        *,
        user_id: str,
        project_id: str,
        primary_provider: str,
        primary_model: str,
        api_keys: dict[str, str],
    ) -> list[tuple[str, str, str]]:
        """Ordena modelos LangChain para síntesis oculta: primario, slots del usuario y otros proveedores."""
        candidates: list[tuple[str, str, str]] = []
        seen: set[tuple[str, str]] = set()

        def _add(prov: str, mod: str) -> None:
            p = (prov or "").strip().lower()
            m = (mod or "").strip()
            key = api_keys.get(p, "")
            if not p or not m or not key or (p, m) in seen:
                return
            seen.add((p, m))
            candidates.append((p, m, key))

        _add(primary_provider, primary_model)

        with contextlib.suppress(Exception):
            configs = AgentConfigService().get_or_default("", user_id, project_id)
            for slot_key in (
                "requirements.creator",
                "roadmap.creator",
                "overview.creator",
                "discovery.creator",
            ):
                slot_cfg = configs.get(slot_key) if isinstance(configs, dict) else None
                if isinstance(slot_cfg, dict):
                    _add(str(slot_cfg.get("provider") or ""), str(slot_cfg.get("model") or ""))

        with contextlib.suppress(Exception):
            primary_p = (primary_provider or "").strip().lower()
            for p in api_keys:
                if (p or "").strip().lower() == primary_p:
                    continue
                fallback_model = default_model_for(p)
                if fallback_model:
                    _add(p, fallback_model)

        return candidates

    @classmethod
    def _ensure_technical_requirements(
        cls,
        *,
        project_id: str,
        user_id: str,
        spec_id: str,
        spec_name: str | None,
        spec_description: str,
        spec_dependencies: list[str],
        documents: dict[str, Any],
        provider: str,
        model: str,
        api_keys: dict[str, str],
        specs: list[dict[str, Any]] | None = None,
        implemented_spec_ids: set[str] | None = None,
        workspace: Path | None = None,
        content_language: str = "es",
    ) -> None:
        spec_documents = documents.get("specs", {}).setdefault(spec_id, {})
        requirements_text = str(spec_documents.get("requirements") or "").strip()
        if not requirements_text:
            return
        contract = ArchitectureContract.for_spec(spec_name, spec_id)
        existing = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
        if existing:
            from app.modules.codegen.technical_requirements import is_fallback_contract

            _value, issues = validate_technical_requirements(existing, requirements_text, contract)
            if not issues and _value is not None and not is_fallback_contract(_value):
                state = with_generation_state(
                    _value,
                    requirements_text=requirements_text,
                    tasks_text=str(spec_documents.get("tasks") or "") or None,
                )
                raw_state = json.dumps(state, ensure_ascii=False, indent=2)
                if raw_state != existing:
                    from app.modules.agents.tools import _save_document
                    _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, raw_state, spec_id)
                    spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = raw_state
                spec_documents["technical_requirements_valid"] = True
                return
            logger.warning(
                "[CodegenService] Contrato técnico existente inválido para spec %s: %s",
                spec_id,
                "; ".join(issues),
            )

        api_key = api_keys.get(provider, "")
        if not api_key:
            spec_documents["technical_requirements_valid"] = False
            return

        from app.modules.agents.tools import _save_document

        overview_text = str(spec_documents.get("overview") or "")
        steering_text = str(documents.get("project", {}).get("steering") or "")
        design_files = str(spec_documents.get("design_files") or "")
        design_classes = str(spec_documents.get("design") or "")
        incremental_context = contract.render_existing_context(specs or [], implemented_spec_ids or set())
        if workspace is not None:
            incremental_context += workspace_file_summary(workspace, contract)
        incremental_context += "\n" + build_project_context_from_docs(
            documents,
            specs,
            implemented_spec_ids,
            spec_id,
            workspace,
        )
        architecture_contract = contract.render_for_prompt()
        issues: list[str] = []
        value: dict[str, Any] | None = None
        raw = ""
        preamble, req_sections = split_requirement_sections(requirements_text)
        candidates = cls._candidate_synthesis_models(
            user_id=user_id,
            project_id=project_id,
            primary_provider=provider,
            primary_model=model,
            api_keys=api_keys,
        )

        if len(req_sections) > 4:
            value, issues = cls._generate_chunked_technical_contract(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                spec_name=spec_name,
                preamble=preamble,
                sections=req_sections,
                requirements_text=requirements_text,
                overview_text=overview_text,
                design_files=design_files,
                design_classes=design_classes,
                steering_text=steering_text,
                provider=provider,
                model=model,
                api_key=api_key,
                contract=contract,
                incremental_context=incremental_context,
                content_language=content_language,
            )
            if not value or issues:
                from app.modules.codegen.technical_requirements import is_fallback_contract

                for backup_provider, backup_model, backup_key in candidates[1:]:
                    if value and not issues and not is_fallback_contract(value):
                        break
                    b_value, b_issues = cls._generate_chunked_technical_contract(
                        project_id=project_id,
                        user_id=user_id,
                        spec_id=spec_id,
                        spec_name=spec_name,
                        preamble=preamble,
                        sections=req_sections,
                        requirements_text=requirements_text,
                        overview_text=overview_text,
                        design_files=design_files,
                        design_classes=design_classes,
                        steering_text=steering_text,
                        provider=backup_provider,
                        model=backup_model,
                        api_key=backup_key,
                        contract=contract,
                        incremental_context=incremental_context,
                        content_language=content_language,
                    )
                    if b_value and (
                        not b_issues
                        or (not is_fallback_contract(b_value) and (not value or is_fallback_contract(value)))
                    ):
                        value, issues = b_value, b_issues
                        logger.info(
                            "[CodegenService] Contrato técnico por lotes recuperado con respaldo %s/%s para spec %s.",
                            backup_provider,
                            backup_model,
                            spec_id,
                        )
            if issues:
                logger.warning(
                    "[CodegenService] Contrato técnico por lotes con observaciones para spec %s: %s",
                    spec_id,
                    "; ".join(issues[:6]),
                )
        else:
            # Reintentos internos: máx. 3 intentos con guía explícita si el JSON se truncó.
            for _attempt in range(3):
                raw = cls._generate_technical_contract(
                    project_id=project_id,
                    user_id=user_id,
                    spec_id=spec_id,
                    spec_name=spec_name,
                    requirements_text=requirements_text,
                    overview_text=overview_text,
                    design_files=design_files,
                    design_classes=design_classes,
                    steering_text=steering_text,
                    provider=provider,
                    model=model,
                    api_key=api_key,
                    architecture_contract=architecture_contract,
                    incremental_context=incremental_context,
                    validation_errors=issues or None,
                    content_language=content_language,
                ) or ""
                value, issues = validate_technical_requirements(raw, requirements_text, contract)
                if not issues:
                    break
                stripped_raw = raw.strip()
                if stripped_raw.startswith("{") and not stripped_raw.endswith("}"):
                    issues = [
                        "TU JSON ANTERIOR SE TRUNCÓ POR LÍMITE DE TOKENS DE SALIDA (8192/límite del modelo). "
                        "Debes resumir de forma telegráfica (máx 10 palabras por ítem, máx 3 flujos E2E, "
                        "sin texto narrativo) para que TODO el JSON quepa completo y cierre con '}'.",
                        *issues,
                    ]

            if not value or issues:
                for backup_provider, backup_model, backup_key in candidates[1:]:
                    b_raw = cls._generate_technical_contract(
                        project_id=project_id,
                        user_id=user_id,
                        spec_id=spec_id,
                        spec_name=spec_name,
                        requirements_text=requirements_text,
                        overview_text=overview_text,
                        design_files=design_files,
                        design_classes=design_classes,
                        steering_text=steering_text,
                        provider=backup_provider,
                        model=backup_model,
                        api_key=backup_key,
                        architecture_contract=architecture_contract,
                        incremental_context=incremental_context,
                        validation_errors=issues or None,
                        content_language=content_language,
                    ) or ""
                    b_value, b_issues = validate_technical_requirements(b_raw, requirements_text, contract)
                    if b_value and not b_issues:
                        value, issues = b_value, b_issues
                        logger.info(
                            "[CodegenService] Contrato técnico recuperado con respaldo %s/%s para spec %s.",
                            backup_provider,
                            backup_model,
                            spec_id,
                        )
                        break

            if not value or issues:
                value = technical_requirements_fallback(requirements_text, contract)
                logger.warning(
                    "[CodegenService] Contrato técnico en modo recuperación para spec %s: %s",
                    spec_id,
                    "; ".join(issues[:6]) or "respuesta vacía",
                )

        from app.modules.codegen.technical_requirements import (
            is_fallback_contract,
            sanitize_e2e_ui_flows,
        )

        if value and not is_fallback_contract(value):
            e2e_issues = sanitize_e2e_ui_flows(
                value,
                incremental_context=incremental_context,
                autofix_emails=True,
            )
            if e2e_issues:
                if len(req_sections) <= 4:
                    repaired_raw = cls._generate_technical_contract(
                        project_id=project_id,
                        user_id=user_id,
                        spec_id=spec_id,
                        spec_name=spec_name,
                        requirements_text=requirements_text,
                        overview_text=overview_text,
                        design_files=design_files,
                        design_classes=design_classes,
                        steering_text=steering_text,
                        provider=provider,
                        model=model,
                        api_key=api_key,
                        architecture_contract=architecture_contract,
                        incremental_context=incremental_context,
                        validation_errors=e2e_issues,
                    ) or ""
                    r_value, r_issues = validate_technical_requirements(repaired_raw, requirements_text, contract)
                    if r_value and not r_issues:
                        r_e2e_issues = sanitize_e2e_ui_flows(
                            r_value,
                            incremental_context=incremental_context,
                            autofix_emails=True,
                        )
                        if not r_e2e_issues:
                            value = r_value
                            e2e_issues = []
                else:
                    # Para specs grandes (>4 REQ), repara solo el bloque global (`ui`/`quality.e2e`)
                    # sin re-generar todos los requisitos individuales.
                    repair_global_msgs = build_technical_global_messages(
                        spec_name=spec_name,
                        requirements_text=requirements_text,
                        overview_text=overview_text,
                        design_files=design_files,
                        design_classes=design_classes,
                        steering_text=steering_text,
                        contract=contract,
                        incremental_context=incremental_context,
                    )
                    repaired_global_raw = cls._invoke_technical_messages(
                        project_id=project_id,
                        user_id=user_id,
                        spec_id=spec_id,
                        provider=provider,
                        model=model,
                        api_key=api_key,
                        messages=repair_global_msgs,
                        validation_errors=e2e_issues,
                        max_continuations=1,
                    ) or ""
                    repaired_global = extract_technical_json(repaired_global_raw)
                    if isinstance(repaired_global, dict) and isinstance(repaired_global.get("ui"), dict):
                        r_e2e_issues = sanitize_e2e_ui_flows(
                            repaired_global,
                            incremental_context=incremental_context,
                            autofix_emails=True,
                        )
                        if len(r_e2e_issues) < len(e2e_issues):
                            value["ui"] = repaired_global["ui"]
                            if isinstance(repaired_global.get("quality"), dict):
                                r_e2e_meta = repaired_global["quality"].get("e2e")
                                if isinstance(r_e2e_meta, dict) and isinstance(value.get("quality"), dict):
                                    value["quality"]["e2e"] = r_e2e_meta
                            e2e_issues = r_e2e_issues
            if e2e_issues:
                logger.warning(
                    "[CodegenService] Observaciones E2E en contrato técnico para spec %s: %s",
                    spec_id,
                    "; ".join(e2e_issues[:4]),
                )

        spec_inputs_text = (
            f"{str(requirements_text or '').strip()}\n---\n"
            f"{str(overview_text or '').strip()}\n---\n"
            f"{str(design_classes or '').strip()}"
        )
        value = with_generation_state(
            value,
            requirements_text=str(requirements_text or "").strip(),
            spec_inputs_text=spec_inputs_text,
        )
        raw = json.dumps(value, ensure_ascii=False, indent=2)
        _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, raw, spec_id)
        spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = raw
        spec_documents["technical_requirements_valid"] = not bool(issues)
        logger.info("[CodegenService] Contrato técnico persistido para spec %s", spec_id)

    @classmethod
    def _ensure_headless_tasks(
        cls,
        project_id: str,
        user_id: str,
        spec_id: str,
        spec_name: str | None,
        spec_description: str,
        spec_dependencies: list[str],
        documents: dict[str, Any],
        provider: str,
        model: str,
        api_keys: dict[str, str],
        specs: list[dict[str, Any]] | None = None,
        implemented_spec_ids: set[str] | None = None,
        workspace: Path | None = None,
        content_language: str = "es",
    ) -> None:
        del content_language
        spec_documents = documents.get("specs", {}).get(spec_id, {})
        requirements_text = str(spec_documents.get("requirements") or "").strip()
        if not requirements_text:
            return

        contract = ArchitectureContract.for_spec(spec_name, spec_id)
        existing_tasks = str(spec_documents.get("tasks") or "")
        issues: list[str] = []
        if existing_tasks:
            normalized_existing = normalize_task_plan(existing_tasks, contract)
            issues = validate_task_plan(normalized_existing, requirements_text, contract)
            if not issues:
                from app.modules.agents.tools import _save_document

                spec_documents["tasks"] = normalized_existing
                spec_documents["tasks_json"] = tasks_as_json(normalized_existing)
                spec_documents["tasks_valid"] = True
                technical_raw = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
                if technical_raw:
                    with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                        technical_value = json.loads(technical_raw)
                        spec_inputs_text = (
                            f"{requirements_text}\n---\n{str(spec_documents.get('overview') or '').strip()}"
                            f"\n---\n{str(spec_documents.get('design') or '').strip()}"
                        )
                        technical_value = with_generation_state(
                            technical_value,
                            requirements_text=requirements_text,
                            tasks_text=normalized_existing,
                            spec_inputs_text=spec_inputs_text,
                        )
                        trace = build_traceability(
                            workspace,
                            technical_value,
                            normalized_existing,
                            check_artifacts=False,
                        )
                        technical_value["traceability"] = trace.as_dict()
                        technical_value["traceability_valid"] = not trace.issues
                        updated_raw = json.dumps(technical_value, ensure_ascii=False, indent=2)
                        _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, updated_raw, spec_id)
                        spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = updated_raw
                return
            logger.warning(
                "[CodegenService] Plan de tareas existente inválido para spec %s: %s",
                spec_id,
                "; ".join(issues),
            )

        api_key = api_keys.get(provider, "")
        if not api_key:
            spec_documents["tasks_valid"] = False
            logger.warning("[CodegenService] Sin proveedor para regenerar tareas de spec %s", spec_id)
            return

        from app.modules.agents.tools import _save_document

        overview_text = str(spec_documents.get("overview") or "")
        steering_text = str(documents.get("project", {}).get("steering") or "")
        design_files = str(spec_documents.get("design_files") or "")
        design_classes = str(spec_documents.get("design") or "")
        technical_requirements = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
        architecture_contract = contract.render_for_prompt()
        incremental_context = contract.render_existing_context(
            specs or [], implemented_spec_ids or set()
        )
        if workspace is not None:
            incremental_context += workspace_file_summary(workspace, contract)
        incremental_context += "\n" + build_project_context_from_docs(
            documents,
            specs,
            implemented_spec_ids,
            spec_id,
            workspace,
        )
        validation_errors: list[str] | None = issues or None
        tasks_content = existing_tasks
        candidates = cls._candidate_synthesis_models(
            user_id=user_id,
            project_id=project_id,
            primary_provider=provider,
            primary_model=model,
            api_keys=api_keys,
        )

        for _attempt in range(3):
            tasks_content = cls._generate_tasks_plan(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                spec_name=spec_name,
                spec_description=spec_description,
                spec_dependencies=spec_dependencies,
                overview_text=overview_text,
                requirements_text=requirements_text,
                steering_text=steering_text,
                provider=provider,
                model=model,
                api_key=api_key,
                design_files=design_files,
                design_classes=design_classes,
                architecture_contract=architecture_contract,
                incremental_context=incremental_context,
                technical_requirements=technical_requirements,
                validation_errors=validation_errors,
            )
            if not tasks_content:
                validation_errors = [
                    "La respuesta anterior llegó vacía o truncada; consolida en 14-18 tareas muy breves (<=4 líneas c/u)."
                ]
                continue
            tasks_content = normalize_task_plan(tasks_content, contract)
            issues = validate_task_plan(tasks_content, requirements_text, contract)
            if not issues:
                break
            if len(tasks_content) >= 18000:
                issues = [
                    "EL PLAN ANTERIOR FUE DEMASIADO EXTENSO (riesgo de truncado en 8192 tokens). "
                    "Reduce a máximo 18 tareas consolidadas y <=4 líneas breves por tarea.",
                    *issues,
                ]
            validation_errors = issues

        if not tasks_content or issues:
            for backup_provider, backup_model, backup_key in candidates[1:]:
                b_tasks = cls._generate_tasks_plan(
                    project_id=project_id,
                    user_id=user_id,
                    spec_id=spec_id,
                    spec_name=spec_name,
                    spec_description=spec_description,
                    spec_dependencies=spec_dependencies,
                    overview_text=overview_text,
                    requirements_text=requirements_text,
                    steering_text=steering_text,
                    provider=backup_provider,
                    model=backup_model,
                    api_key=backup_key,
                    design_files=design_files,
                    design_classes=design_classes,
                    architecture_contract=architecture_contract,
                    incremental_context=incremental_context,
                    technical_requirements=technical_requirements,
                    validation_errors=validation_errors,
                )
                if not b_tasks:
                    continue
                b_tasks = normalize_task_plan(b_tasks, contract)
                b_issues = validate_task_plan(b_tasks, requirements_text, contract)
                if not b_issues:
                    tasks_content = b_tasks
                    issues = []
                    logger.info(
                        "[CodegenService] Plan de tareas generado con respaldo %s/%s para spec %s.",
                        backup_provider,
                        backup_model,
                        spec_id,
                    )
                    break
                if not tasks_content:
                    tasks_content = b_tasks
                    issues = b_issues

        if not tasks_content:
            spec_documents["tasks_valid"] = False
            logger.warning("[CodegenService] No se pudo regenerar el plan de tareas de spec %s", spec_id)
            return

        _save_document(project_id, "tasks", tasks_content, spec_id)
        spec_documents["tasks"] = tasks_content
        spec_documents["tasks_json"] = tasks_as_json(tasks_content)
        spec_documents["tasks_valid"] = not issues
        technical_raw = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
        if technical_raw:
            with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                technical_value = json.loads(technical_raw)
                technical_value = with_generation_state(
                    technical_value,
                    requirements_text=requirements_text,
                    tasks_text=tasks_content,
                )
                trace = build_traceability(
                    workspace,
                    technical_value,
                    tasks_content,
                    check_artifacts=False,
                )
                technical_value["traceability"] = trace.as_dict()
                technical_value["traceability_valid"] = not trace.issues
                updated_raw = json.dumps(technical_value, ensure_ascii=False, indent=2)
                _save_document(project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, updated_raw, spec_id)
                spec_documents[TECHNICAL_REQUIREMENTS_DOC_KEY] = updated_raw
        if issues:
            logger.warning(
                "[CodegenService] Plan de tareas guardado con observaciones para spec %s: %s",
                spec_id,
                "; ".join(issues[:8]),
            )
        else:
            logger.info("[CodegenService] Plan de tareas validado y guardado para spec %s", spec_id)

    # ── Preflight ────────────────────────────────────────────────────────

    def _preflight(self, task: CodegenTask) -> None:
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

        llm_keys = {p: k for p, k in task.api_keys.items() if p in LLM_PROVIDERS and k}
        if not task.publish_only and not llm_keys:
            raise CodegenError("llm_key_missing", "Configura una API key de un proveedor LLM en Ajustes → API Keys")

        if not task.publish_only and not task.provider:
            raise CodegenError("agent_code_not_configured", "Configura el agente de código en Ajustes → Coding Agents")

        if task.requires_github:
            if not task.api_keys.get("github"):
                raise CodegenError("github_not_linked", "Conecta tu cuenta de GitHub con OAuth en Ajustes → Integraciones")
            if not task.repo_name:
                raise CodegenError("github_repo_missing", "Vincula un repositorio en Configuración → Repositorio")

    # ── Publicación / broadcast ──────────────────────────────────────────

    def _publish(self, task: CodegenTask, ev: CodegenEvent) -> CodegenEvent:
        if ev.kind == "session":
            session_id = str(ev.payload.get("session_id") or "").strip()
            if session_id and not task.session_id:
                task.session_id = session_id
            return ev
        if task.api_keys:
            from app.core.crypto import redact_secrets

            secrets_vals = task.api_keys.values()

            def _redact_nested(val: Any) -> Any:
                if isinstance(val, str):
                    return redact_secrets(val, secrets_vals)
                if isinstance(val, dict):
                    return {k: _redact_nested(v) for k, v in val.items()}
                if isinstance(val, list):
                    return [_redact_nested(item) for item in val]
                return val

            for key in ("message", "text", "output"):
                if key in ev.payload and isinstance(ev.payload[key], str):
                    ev.payload[key] = redact_secrets(ev.payload[key], secrets_vals)
            if "args" in ev.payload and ev.payload["args"] is not None:
                ev.payload["args"] = _redact_nested(ev.payload["args"])
        task.seq_counter += 1
        ev.seq = task.seq_counter
        task.event_log.append({"kind": ev.kind, "payload": dict(ev.payload), "seq": ev.seq})
        if len(task.event_log) > EVENT_LOG_MAX:
            task.event_log.pop(0)

        def _fanout() -> None:
            for queue in list(task.subscribers):
                try:
                    queue.put_nowait(ev)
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
        return ev

    @staticmethod
    def _resolve_step_usage_cost(task: CodegenTask, payload: dict[str, Any]) -> dict[str, float]:
        """Calcula el costo USD de un único `step_finish` (caché + tier por turno + fallback)."""
        step_in = max(0, int(payload.get("input_tokens") or 0))
        step_out = max(0, int(payload.get("output_tokens") or 0))
        step_reason = max(0, int(payload.get("reasoning_tokens") or 0))
        step_cache_read = max(0, int(payload.get("cached_input_tokens") or 0))
        step_cache_write = max(0, int(payload.get("cache_creation_tokens") or 0))
        step_reported = max(0.0, float(payload.get("cost") or 0.0))

        total_step_in = step_in + step_cache_read + step_cache_write
        if total_step_in > 0 or step_out > 0 or step_reason > 0:
            try:
                from app.modules.agents.token_tracking_service import calculate_token_cost

                costs = calculate_token_cost(
                    task.provider or "unknown",
                    task.model or "unknown",
                    total_step_in,
                    step_out,
                    cached_input_tokens=step_cache_read,
                    cache_creation_tokens=step_cache_write,
                    reasoning_tokens=step_reason,
                    allow_miss_refresh=False,
                    round_result=False,
                )
                if costs.get("total_cost", 0.0) > 0.0:
                    return costs
            except Exception:
                pass

        if step_reported > 0.0:
            in_weight = max(1, total_step_in)
            out_weight = 4 * (step_out + step_reason)
            if total_step_in == 0 and out_weight > 0:
                in_c = 0.0
                out_c = step_reported
            else:
                share_in = in_weight / (in_weight + out_weight)
                in_c = step_reported * share_in
                out_c = step_reported - in_c
            return {
                "input_cost": in_c,
                "output_cost": out_c,
                "total_cost": in_c + out_c,
            }
        return {"input_cost": 0.0, "output_cost": 0.0, "total_cost": 0.0}

    @classmethod
    def _accumulate_usage(cls, task: CodegenTask, payload: dict[str, Any]) -> None:
        step_in = max(0, int(payload.get("input_tokens") or 0))
        step_out = max(0, int(payload.get("output_tokens") or 0))
        step_reason = max(0, int(payload.get("reasoning_tokens") or 0))
        step_cache_read = max(0, int(payload.get("cached_input_tokens") or 0))
        step_cache_write = max(0, int(payload.get("cache_creation_tokens") or 0))
        step_reported = max(0.0, float(payload.get("cost") or 0.0))

        task.input_tokens += step_in
        task.output_tokens += step_out
        task.reasoning_tokens += step_reason
        task.cached_input_tokens += step_cache_read
        task.cache_creation_tokens += step_cache_write
        task.reported_cost += step_reported

        step_costs = cls._resolve_step_usage_cost(task, payload)
        task.accumulated_input_cost += step_costs["input_cost"]
        task.accumulated_output_cost += step_costs["output_cost"]
        task.accumulated_total_cost += step_costs["total_cost"]
        task._cost_accumulated = True

    @classmethod
    def _record_codegen_usage(cls, task: CodegenTask) -> None:
        if task.usage_recorded:
            return
        task.usage_recorded = True
        if task.publish_only:
            return
        output_tokens = task.output_tokens + task.reasoning_tokens
        total_input_tokens = (
            task.input_tokens + task.cached_input_tokens + task.cache_creation_tokens
        )
        if not any((total_input_tokens, output_tokens)) and task.reported_cost <= 0.0:
            return
        try:
            from app.modules.agents.token_tracking_service import record_token_usage

            if task._cost_accumulated:
                precalculated = {
                    "input_cost": round(task.accumulated_input_cost, 6),
                    "output_cost": round(task.accumulated_output_cost, 6),
                    "total_cost": round(task.accumulated_total_cost, 6),
                }
            else:
                precalculated = cls._resolve_step_usage_cost(
                    task,
                    {
                        "input_tokens": task.input_tokens,
                        "output_tokens": task.output_tokens,
                        "reasoning_tokens": task.reasoning_tokens,
                        "cached_input_tokens": task.cached_input_tokens,
                        "cache_creation_tokens": task.cache_creation_tokens,
                        "cost": task.reported_cost,
                    },
                )
            record_token_usage(
                project_id=task.project_id,
                user_id=task.user_id,
                feature="code_generation",
                stage="Código",
                agent_role="OpenCode",
                provider=task.provider or "unknown",
                model=task.model or "unknown",
                input_tokens=total_input_tokens,
                output_tokens=output_tokens,
                cached_input_tokens=task.cached_input_tokens,
                cache_creation_tokens=task.cache_creation_tokens,
                precalculated_costs=precalculated,
            )
        except Exception:
            logger.exception(
                "No se pudo registrar el consumo de OpenCode para el run %s", task.run_id
            )

    def _finish(self, task: CodegenTask, status: str, extra: dict[str, Any] | None = None) -> None:
        self._record_codegen_usage(task)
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

    def register(self, task: CodegenTask) -> None:
        """Registra el run ANTES de emitir el primer frame: cierra la carrera del attach."""
        self._runs[task.run_id] = task

    @classmethod
    def active_run(cls, project_id: str) -> CodegenTask | None:
        """Run de codegen activo del proyecto (o None). Fuente única para guards/locks."""
        try:
            normalized = str(uuid.UUID(str(project_id).strip()))
        except (ValueError, TypeError, AttributeError):
            normalized = str(project_id)
        for t in list(cls._runs.values()):
            if getattr(t, "project_id", None) == normalized and (
                not t.finished or getattr(t, "_cleanup_pending", False)
            ):
                return t
        return None

    @classmethod
    def evict_project(cls, project_id: str) -> None:
        """Remueve locks y recursos en memoria asociados a un proyecto eliminado."""
        try:
            normalized = str(uuid.UUID(str(project_id).strip()))
        except (ValueError, TypeError, AttributeError):
            normalized = str(project_id)
        cls._project_locks.pop(normalized, None)

    @staticmethod
    def _guard_violation(task: CodegenTask) -> tuple[str, str] | None:
        """(code, message) si el run viola orden de specs o hay otro run activo en el proyecto."""
        from app.modules.codegen.lock import CodegenLock, LockedError

        other = CodegenService.active_run(task.project_id)
        busy = other is not None and other.run_id != task.run_id
        if task.publish_only:
            return ("project_busy", "Hay otra ejecución activa en este proyecto") if busy else None
        try:
            CodegenLock(task.access_token, task.project_id).assert_codegen_allowed(task.spec_id, busy)
            return None
        except LockedError as exc:
            return exc.code, exc.message

    @classmethod
    def _schedule_eviction(cls, task: CodegenTask) -> None:
        """Gracia post-fin: el run sigue consultable FINISH_GRACE_SECONDS para reconexiones."""
        loop = asyncio.get_running_loop()
        loop.call_later(FINISH_GRACE_SECONDS, lambda: cls._runs.pop(task.run_id, None))

    def start(self, task: CodegenTask) -> None:
        """Lanza el pipeline en background: la desconexión del cliente nunca lo cancela.

        El streaming (inicial y reconexiones) lee de `attach()`, que hace replay del
        `event_log` y luego transmite en vivo — el pipeline no conoce al consumidor.
        """
        existing = self.active_run(task.project_id)
        if existing is not None and existing.run_id != task.run_id:
            raise CodegenError(
                "project_busy",
                "Hay otra ejecución activa en este proyecto",
                409,
            )
        limit = settings.codegen_max_concurrent_per_user
        if limit > 0:
            active_for_user = sum(
                1
                for run in list(self._runs.values())
                if run.user_id == task.user_id and (not run.finished or getattr(run, "_cleanup_pending", False))
            )
            if active_for_user >= limit:
                raise CodegenError(
                    "user_busy",
                    f"Ya tienes {limit} generaciones de código activas. "
                    "Espera a que termine una antes de iniciar otra.",
                    429,
                )
        task._cleanup_pending = True
        self.register(task)
        bg = asyncio.create_task(self._pipeline(task))
        self._bg_tasks.add(bg)
        bg.add_done_callback(self._bg_tasks.discard)

    async def _consume_execution_stream(
        self,
        handle: Any,
        engine: OpenCodeEngine,
        task: CodegenTask,
        strategy: Any,
        *,
        prompt_override: str | None = None,
        allow_session_fallback: bool = False,
    ) -> dict[str, Any] | None:
        """Consume eventos de strategy.execute propagando SSE, usage y errores fatales."""
        from app.modules.codegen.engine import _classify_provider_error

        terminal_error: dict[str, Any] | None = None
        last_transient: CodegenEvent | None = None
        progress_after_transient = False

        async for ev in strategy.execute(handle, engine, task, prompt_override=prompt_override):
            if ev.kind == "usage":
                self._accumulate_usage(task, ev.payload)
                continue
            if task.cancel_requested:
                break
            if ev.kind == "error":
                code = ev.payload.get("code")
                if code == "cancelled":
                    self._publish(task, ev)
                    break
                if ev.payload.get("transient"):
                    msg = str(ev.payload.get("message") or "").strip()
                    status_code = ev.payload.get("status_code")
                    classified = _classify_provider_error(msg, status_code)
                    if classified is not None and classified[0] in ("insufficient_balance", "invalid_api_key"):
                        err_code, err_msg = classified
                        self._publish(task, error_event(err_code, err_msg))
                        terminal_error = {"code": err_code, "message": err_msg}
                        last_transient = None
                        proc = task.process
                        if proc is not None and hasattr(proc, "kill"):
                            with contextlib.suppress(Exception):
                                await asyncio.to_thread(proc.kill)
                        break
                    last_transient = ev
                    progress_after_transient = False
                    if msg:
                        self._publish(task, event("text", text=f"▲ Aviso de ejecución del agente: {msg[:500]}"))
                    continue
                if allow_session_fallback and code == "agent_error":
                    terminal_error = {
                        "code": code,
                        "message": ev.payload.get("message", ""),
                        "_unpublished_event": ev,
                    }
                    last_transient = None
                    continue
                self._publish(task, ev)
                terminal_error = {
                    "code": code,
                    "message": ev.payload.get("message", ""),
                }
                last_transient = None
                continue

            is_failed_tool = ev.kind == "tool_call" and ev.payload.get("status") == "error"
            if ev.kind == "file_written" or (ev.kind == "tool_call" and not is_failed_tool):
                progress_after_transient = True
                if last_transient is not None:
                    lt_code = last_transient.payload.get("status_code")
                    lt_msg = str(last_transient.payload.get("message") or "")
                    if lt_code not in (401, 402) and _classify_provider_error(lt_msg, lt_code) is None:
                        last_transient = None
            self._publish(task, ev)

        if terminal_error is None and last_transient is not None and not task.cancel_requested:
            status_code = last_transient.payload.get("status_code")
            raw_msg = str(last_transient.payload.get("message") or "")
            classified = _classify_provider_error(raw_msg, status_code)
            if classified is not None or not progress_after_transient:
                err_code, err_msg = classified or ("agent_error", raw_msg or "Error durante la ejecución del agente")
                ev = error_event(err_code, err_msg)
                if allow_session_fallback and err_code == "agent_error":
                    terminal_error = {"code": err_code, "message": err_msg, "_unpublished_event": ev}
                else:
                    self._publish(task, ev)
                    terminal_error = {"code": err_code, "message": err_msg}
        return terminal_error

    @staticmethod
    def _workspace_subtree_fingerprint(
        workspace: Path,
        rel_roots: tuple[str, ...],
        *,
        top_files: tuple[str, ...] = (),
        ignore_migrations_after: set[str] | None = None,
    ) -> str:
        """Huella SHA-256 de un subconjunto de rutas (excluye `.kosmo/`, cachés y borradores Alembic)."""
        skip_dirs = {
            ".git", ".kosmo", ".venv", "node_modules", "dist", "build",
            "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
        }
        entries: list[tuple[str, bytes]] = []
        for rel_root in rel_roots:
            base = workspace / rel_root
            if not base.exists():
                continue
            for root, dirs, files in os.walk(base):
                dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
                for fname in sorted(files):
                    fpath = Path(root) / fname
                    if fpath.is_symlink():
                        continue
                    rel = fpath.relative_to(workspace).as_posix()
                    if (
                        ignore_migrations_after is not None
                        and rel.startswith("src/backend/migrations/versions/")
                        and fname.endswith(".py")
                        and fname not in ignore_migrations_after
                    ):
                        continue
                    with contextlib.suppress(OSError):
                        entries.append((rel, fpath.read_bytes()))
        for top_name in top_files:
            top_file = workspace / top_name
            if top_file.is_file() and not top_file.is_symlink():
                with contextlib.suppress(OSError):
                    entries.append((top_name, top_file.read_bytes()))
        digest = hashlib.sha256()
        for rel, content in sorted(entries, key=lambda item: item[0]):
            digest.update(rel.encode("utf-8"))
            digest.update(b"\0")
            digest.update(hashlib.sha256(content).digest())
            digest.update(b"\0")
        return digest.hexdigest()

    @classmethod
    def _workspace_backend_fingerprint(
        cls,
        workspace: Path,
        *,
        ignore_migrations_after: set[str] | None = None,
    ) -> str:
        return cls._workspace_subtree_fingerprint(
            workspace,
            ("src/backend",),
            top_files=("Dockerfile", "render.yaml"),
            ignore_migrations_after=ignore_migrations_after,
        )

    @classmethod
    def _workspace_non_e2e_fingerprint(
        cls,
        workspace: Path,
        *,
        ignore_migrations_after: set[str] | None = None,
    ) -> str:
        """Huella SHA-256 de archivos fuente/build (excluye `.kosmo/`, cachés y borradores Alembic)."""
        return cls._workspace_subtree_fingerprint(
            workspace,
            ("src",),
            top_files=("Dockerfile", "render.yaml"),
            ignore_migrations_after=ignore_migrations_after,
        )

    @staticmethod
    def _baseline_migration_files(workspace: Path) -> set[str]:
        versions = workspace / "src" / "backend" / "migrations" / "versions"
        if not versions.exists():
            return set()
        return {p.name for p in versions.glob("*.py")}

    @staticmethod
    def _prune_draft_migrations(workspace: Path, baseline: set[str]) -> None:
        versions = workspace / "src" / "backend" / "migrations" / "versions"
        if not versions.exists():
            return
        for path in versions.glob("*.py"):
            if path.name not in baseline:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)

    @classmethod
    def _set_git_proc(cls, run_id: str, proc: Any) -> None:
        if proc is None:
            cls._active_git_procs.pop(run_id, None)
        else:
            cls._active_git_procs[run_id] = proc

    @staticmethod
    def _git_head_sha(workspace: Path) -> str | None:
        if not (workspace / ".git").exists():
            return None
        try:
            res = subprocess.run(
                ["git", "rev-parse", "--verify", "HEAD"],
                cwd=str(workspace),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None
        except Exception:
            return None

    @staticmethod
    def _git_safe_env() -> dict[str, str]:
        env = dict(os.environ)
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "safe.directory"
        env["GIT_CONFIG_VALUE_0"] = "*"
        return env

    @classmethod
    def _create_git_checkpoint(cls, workspace: Path, spec_id: str | None) -> str | None:
        """Crea un commit efímero en `refs/kosmo/wip-*` (sin mover HEAD) para salvar Pasada 0."""
        if not (workspace / ".git").exists():
            return None
        env = cls._git_safe_env()
        try:
            # Usa un índice temporal para capturar archivos tracked + untracked bajo src/ sin ensuciar HEAD.
            tmp_index = workspace / ".kosmo" / ".wip-index"
            tmp_index.parent.mkdir(parents=True, exist_ok=True)
            idx_env = {**env, "GIT_INDEX_FILE": str(tmp_index)}
            with contextlib.suppress(OSError):
                tmp_index.unlink(missing_ok=True)
            head_tree = subprocess.run(
                ["git", "read-tree", "HEAD"],
                cwd=str(workspace),
                env=idx_env,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if head_tree.returncode != 0:
                return None
            subprocess.run(
                ["git", "add", "-A", "src"],
                cwd=str(workspace),
                env=idx_env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            tree_res = subprocess.run(
                ["git", "write-tree"],
                cwd=str(workspace),
                env=idx_env,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            with contextlib.suppress(OSError):
                tmp_index.unlink(missing_ok=True)
            tree_sha = tree_res.stdout.strip()
            if tree_res.returncode != 0 or not tree_sha:
                return None
            commit_res = subprocess.run(
                ["git", "commit-tree", tree_sha, "-p", "HEAD", "-m", f"kosmo-wip:{spec_id or 'spec'}"],
                cwd=str(workspace),
                env={
                    **env,
                    "GIT_AUTHOR_NAME": "KOSMO",
                    "GIT_AUTHOR_EMAIL": "kosmo@local",
                    "GIT_COMMITTER_NAME": "KOSMO",
                    "GIT_COMMITTER_EMAIL": "kosmo@local",
                },
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            wip_sha = commit_res.stdout.strip()
            if commit_res.returncode != 0 or not wip_sha:
                return None
            ref_suffix = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(spec_id or "default"))
            subprocess.run(
                ["git", "update-ref", f"refs/kosmo/wip-{ref_suffix}", wip_sha],
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            return wip_sha
        except Exception:
            return None

    @classmethod
    def _restore_git_checkpoint(cls, workspace: Path, wip_sha: str) -> bool:
        """Restaura los archivos de `src/` desde un checkpoint WIP sin mover HEAD."""
        if not wip_sha or not (workspace / ".git").exists():
            return False
        env = cls._git_safe_env()
        try:
            res = subprocess.run(
                ["git", "checkout", wip_sha, "--", "src"],
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            subprocess.run(
                ["git", "reset", "HEAD", "--", "src"],
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            return res.returncode == 0
        except Exception:
            return False

    @classmethod
    def _restore_git_baseline(cls, workspace: Path, head_sha: str) -> None:
        if not head_sha or not (workspace / ".git").exists():
            return
        env = cls._git_safe_env()
        with contextlib.suppress(Exception):
            subprocess.run(
                ["git", "reset", "--hard", head_sha],
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            subprocess.run(
                ["git", "clean", "-fd", "-e", ".kosmo"],
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            # `git clean -fd` (sin `-x`) deja archivos ignorados como `__pycache__/*.pyc`,
            # dejando carpetas fantasma de módulos fallidos (ej. `compras_y_abastecimiento/`).
            src_dir = workspace / "src"
            if src_dir.exists():
                for pycache in list(src_dir.rglob("__pycache__")):
                    if pycache.is_dir() and not pycache.is_symlink():
                        shutil.rmtree(pycache, ignore_errors=True)
                for root, dirs, files in os.walk(src_dir, topdown=False):
                    root_path = Path(root)
                    if root_path == src_dir or root_path.is_symlink():
                        continue
                    if not dirs and not files:
                        with contextlib.suppress(OSError):
                            root_path.rmdir()

    async def _pipeline(self, task: CodegenTask) -> None:
        """Flujo completo del run. Corre como tarea de background (nunca cancelada por SSE)."""
        task._loop = asyncio.get_running_loop()
        if task.publish_only:
            await self._publish_existing(task)
            return
        started_monotonic = time.monotonic()
        task._cleanup_pending = True
        try:
            engine = OpenCodeEngine()
            strategy = strategy_for(settings.codegen_strategy)
        except Exception as exc:
            logger.exception("Estrategia de codegen inválida: %s", exc)
            self._publish(task, error_event("internal", "Estrategia de codegen inválida"))
            self._finish(task, "error", {})
            task._cleanup_pending = False
            self._schedule_eviction(task)
            return
        handle = None
        shared_postgres: DatabaseSandbox | None = None
        push_ok = False
        commit_info: dict[str, Any] = {}
        artifacts = CodegenArtifacts()
        outcome = "internal"
        delivery_warnings: list[str] = []
        prior_git_head: str | None = None

        # Guarda de integridad: rechazo inmediato (proyecto ocupado / orden de specs).
        # Se emite como evento SSE tipado — el frontend muestra el mensaje/CTA.
        guard = self._guard_violation(task)
        if guard is not None:
            self._publish(task, error_event(guard[0], guard[1]))
            self._finish(task, "error", {})
            task._cleanup_pending = False
            self._schedule_eviction(task)
            return

        # Fila "running" en BD: permite distinguir "en curso" de "nunca existió" tras un reinicio.
        self._safe_persist(task, artifacts, {}, status="running", generated=False)

        try:
            self._publish(task, status_event("queued"))
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return
                self._preflight(task)
                synth_repo_synced = False
                if task._pending_synthesis:
                    synth = task._pending_synthesis
                    synth_kwargs = {
                        k: v
                        for k, v in synth.items()
                        if k not in ("github_repo_name", "github_branch", "token")
                    }
                    if (
                        synth["implemented_spec_ids"]
                        and synth["github_repo_name"]
                        and synth["api_keys"].get("github")
                        and not (task.workspace_dir / "src").exists()
                    ):
                        self._publish(task, status_event("cloning", "analizando código previo del repositorio..."))
                        with contextlib.suppress(Exception):
                            synth_repo_synced = bool(
                                await asyncio.to_thread(
                                    GitHubService().prepare_workspace_repo,
                                    synth["token"],
                                    synth["user_id"],
                                    synth["github_repo_name"],
                                    synth["github_branch"],
                                    str(task.workspace_dir),
                                    pull_if_present=True,
                                )
                            )
                    self._publish(task, status_event("queued", "Sintetizando contrato técnico..."))
                    await asyncio.to_thread(self._ensure_technical_requirements, **synth_kwargs)
                    if not task.cancel_requested:
                        self._publish(task, status_event("queued", "Planificando tareas de implementación..."))
                        await asyncio.to_thread(self._ensure_headless_tasks, **synth_kwargs)
                    task._pending_synthesis = None
                    if task.cancel_requested:
                        outcome = "cancelled"
                        self._safe_persist(
                            task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                        )
                        self._publish(task, error_event("cancelled", "Generación cancelada"))
                        return
                self._publish(task, status_event("preparing", "preparando workspace"))
                handle = await asyncio.to_thread(strategy.provision, task)

                was_cloned = synth_repo_synced
                if task.requires_github and not synth_repo_synced:
                    try:
                        was_cloned = await asyncio.to_thread(
                            GitHubService().prepare_workspace_repo,
                            task.access_token,
                            task.user_id,
                            task.repo_name,
                            task.branch,
                            str(task.workspace_dir),
                            pull_if_present=True,
                            process_cb=lambda proc: self._set_git_proc(task.run_id, proc),
                        )
                    except HTTPException as exc:
                        raise CodegenError("github_push_failed", f"GitHub: {redact_secrets(str(exc.detail), task.api_keys.values())}") from exc
                    if was_cloned:
                        self._publish(task, status_event("cloning", "restaurando código desde GitHub"))

                # Si es la primera spec sin módulos aprobados y se clonó un repo previo,
                # limpia restos anteriores conservando `.git/` para evitar heredar código roto.
                if was_cloned and not task.implemented_spec_ids:
                    self._clean_first_spec_workspace(task.workspace_dir)

                prior_git_head = self._git_head_sha(task.workspace_dir)

                if task.level == "full" and (
                    isinstance(strategy, ContainerStrategy) or get_db_target().engine_id == "sqlite"
                ):
                    db_target = get_db_target()
                    try:
                        shared_postgres = await asyncio.to_thread(create_db_sandbox(task).start)
                        self._active_postgres[task.run_id] = shared_postgres
                        if isinstance(strategy, ContainerStrategy):
                            handle.network_name = shared_postgres.network_name
                            if shared_postgres.dev_database_url:
                                handle.extra_env["TEST_DATABASE_URL"] = shared_postgres.dev_database_url
                                if db_target.engine_id == "postgres":
                                    handle.extra_env["KOSMO_POSTGRES_DEV_URL"] = shared_postgres.dev_database_url
                    except Exception as exc:
                        logger.warning("No se pudo pre-iniciar %s para OpenCode: %s", type(shared_postgres).__name__ if shared_postgres else "db_sandbox", exc)
                        if shared_postgres is not None:
                            shared_postgres.close()
                        shared_postgres = None

                pass0_started_ms = int(time.time() * 1000)
                terminal_error = await self._consume_execution_stream(
                    handle, engine, task, strategy
                )
                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return
                if not task.session_id:
                    task.session_id = resolve_workspace_session_id(
                        task.workspace_dir, since_ms=pass0_started_ms
                    )
                if terminal_error:
                    outcome = terminal_error["code"] or "error"
                    self._safe_persist(
                        task, artifacts, {}, status=outcome, generated=False, error=terminal_error["message"]
                    )
                    return

                # Deploy config canónico, gates .kosmo/, .gitignore y scaffold (se reescribe si el agente lo tocó)
                write_deploy_files(task.workspace_dir, task)
                write_base_scaffold(task.workspace_dir, task)
                write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
                write_workspace_gitignore(task.workspace_dir)
                baseline_migrations = self._baseline_migration_files(task.workspace_dir)

                # Ciclo de auto-reparación determinista: si cualquier verificación
                # falla, alimentar el diagnóstico exacto a OpenCode en el MISMO contenedor
                # persistente hasta max_remediation_attempts; al agotar intentos, entregar
                # siempre con advertencias (nunca bloquear Render/GitHub por verificación).
                max_remediation_attempts = settings.codegen_max_remediation_attempts
                fatal_problems: list[str] = []
                advisory_problems: list[str] = []
                warnings: list[str] = []
                environment_retried = False
                adversarial_reviewed = False
                next_only_e2e = False
                next_skip_backend = False
                wip_checkpoint_sha: str | None = None
                attempt = 0
                while attempt <= max_remediation_attempts:
                    if task.cancel_requested:
                        break

                    is_final_pass = attempt >= max_remediation_attempts
                    if next_only_e2e:
                        self._publish(
                            task,
                            status_event(
                                "verifying",
                                "Revalidando únicamente E2E (sin cambios en src/)...",
                            ),
                        )
                    elif next_skip_backend:
                        self._publish(
                            task,
                            status_event(
                                "verifying",
                                "Revalidando frontend y E2E (backend sin cambios y ya verificado)...",
                            ),
                        )
                    advisory_problems = []
                    audit_out: dict[str, Any] = {"reviewed": False, "gaps": []}
                    eval_kwargs: dict[str, Any] = {
                        "include_e2e": True,
                        "run_prechecks": not next_only_e2e,
                        "only_e2e": next_only_e2e,
                        "ignore_advisory": is_final_pass,
                        "advisory_out": advisory_problems,
                        "postgres": shared_postgres,
                        "audit_fn": (
                            (lambda: self._run_adversarial_requirements_audit(task))
                            if not adversarial_reviewed and not next_only_e2e and not task.cancel_requested
                            else None
                        ),
                        "audit_out": audit_out,
                    }
                    if next_skip_backend:
                        eval_kwargs["skip_backend"] = True
                    fatal_problems, warnings = await self._evaluate_verification_problems(
                        task,
                        **eval_kwargs,
                    )
                    for warning in warnings:
                        self._publish(task, event("text", text=f"▲ Advertencia de despliegue: {warning}"))

                    if audit_out.get("reviewed"):
                        adversarial_reviewed = True
                        audit_gaps = list(audit_out.get("gaps") or [])
                        if audit_gaps:
                            if not is_final_pass:
                                fatal_problems.extend(audit_gaps)
                            else:
                                advisory_problems.extend(audit_gaps)

                    if not fatal_problems:
                        for adv in advisory_problems:
                            self._publish(
                                task,
                                event("text", text=f"▲ Advertencia de calidad (no bloqueante): {adv}"),
                            )
                        break

                    if is_final_pass:
                        for adv in advisory_problems:
                            self._publish(
                                task,
                                event("text", text=f"▲ Advertencia de calidad (no bloqueante): {adv}"),
                            )
                        for prob in fatal_problems:
                            self._publish(
                                task,
                                event(
                                    "text",
                                    text=f"▲ Advertencia de verificación (se entrega sin bloqueo): {prob}",
                                ),
                            )
                        break

                    if all(self._is_environment_problem(problem) for problem in fatal_problems):
                        if not environment_retried:
                            environment_retried = True
                            self._publish(
                                task,
                                status_event(
                                    "verifying",
                                    "Fallo de entorno detectado; reintentando verificación sin consumir un intento de IA",
                                ),
                            )
                            continue
                        for prob in fatal_problems:
                            self._publish(
                                task,
                                event(
                                    "text",
                                    text=f"▲ Advertencia de entorno (se entrega sin bloqueo): {prob}",
                                ),
                            )
                        break

                    self._publish(
                        task,
                        status_event(
                            "running",
                            f"Verificación detectó {len(fatal_problems)} problema(s). Solicitando a OpenCode que lo solvente (intento {attempt + 1}/{max_remediation_attempts})...",
                        ),
                    )
                    self._publish(
                        task,
                        event(
                            "text",
                            text=f"▲ Observaciones a resolver por OpenCode (intento {attempt + 1}/{max_remediation_attempts}):\n"
                            + "\n".join(f"• {p}" for p in fatal_problems),
                        ),
                    )

                    only_e2e_failed = (
                        bool(fatal_problems)
                        and not advisory_problems
                        and all(p.startswith("e2e frontend") for p in fatal_problems)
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
                        p.startswith(backend_problem_prefixes) or "src/backend" in p
                        for p in fatal_problems
                    )
                    pre_non_e2e_fp = (
                        self._workspace_non_e2e_fingerprint(
                            task.workspace_dir,
                            ignore_migrations_after=baseline_migrations,
                        )
                        if only_e2e_failed
                        else ""
                    )
                    pre_backend_fp = (
                        self._workspace_backend_fingerprint(
                            task.workspace_dir,
                            ignore_migrations_after=baseline_migrations,
                        )
                        if backend_passed_cleanly
                        else ""
                    )

                    if shared_postgres is not None:
                        await asyncio.to_thread(shared_postgres.reset_dev_database)

                    remediation_prompt = self._build_remediation_prompt(
                        task, fatal_problems, attempt + 1, max_remediation_attempts
                    )

                    remediation_started_ms = int(time.time() * 1000)
                    total_input_tokens = (
                        task.input_tokens
                        + task.cached_input_tokens
                        + task.cache_creation_tokens
                    )
                    if total_input_tokens > 10_000_000:
                        # Evita reenviar >10M tokens acumulados (incluidos cacheados) en --session.
                        task.session_id = None
                    if attempt == 0 and prior_git_head:
                        wip_checkpoint_sha = await asyncio.to_thread(
                            self._create_git_checkpoint, task.workspace_dir, task.spec_id
                        )
                    had_session = bool(task.session_id)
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
                        # Si falló al reanudar --session (sesión corrupta/caduca), reintentar con sesión limpia.
                        task.session_id = None
                        self._publish(
                            task,
                            event("text", text="▲ Sesión previa de OpenCode inválida; reintentando remediación en sesión limpia."),
                        )
                        remediation_started_ms = int(time.time() * 1000)
                        remediation_error = await self._consume_execution_stream(
                            handle, engine, task, strategy, prompt_override=remediation_prompt
                        )
                    if task.cancel_requested:
                        break
                    if not task.session_id:
                        task.session_id = resolve_workspace_session_id(
                            task.workspace_dir, since_ms=remediation_started_ms
                        )
                    if remediation_error:
                        err_code = remediation_error.get("code") or "error"
                        if (
                            err_code in ("insufficient_balance", "timeout")
                            and wip_checkpoint_sha
                            and not static_gates.deploy_contract_fatal(task.workspace_dir, include_frontend=True)
                        ):
                            # Salvaguarda el código funcional ya producido en Pasada 0 (entrega con advertencias)
                            # en lugar de destruir 60-90 min de trabajo por un corte de saldo/timeout en remediación.
                            await asyncio.to_thread(
                                self._restore_git_checkpoint, task.workspace_dir, wip_checkpoint_sha
                            )
                            advisory_problems.append(
                                f"Remediación interrumpida ({err_code}): {remediation_error.get('message') or ''}"
                            )
                            self._publish(
                                task,
                                event(
                                    "text",
                                    text=f"▲ Remediación detenida ({err_code}); se preserva el código válido de Pasada 0 con advertencias.",
                                ),
                            )
                            break
                        unpublished = remediation_error.get("_unpublished_event")
                        if unpublished is not None:
                            self._publish(task, unpublished)
                        outcome = err_code
                        self._safe_persist(
                            task,
                            artifacts,
                            {},
                            status=outcome,
                            generated=False,
                            error=remediation_error["message"],
                        )
                        return

                    write_deploy_files(task.workspace_dir, task)
                    write_base_scaffold(task.workspace_dir, task)
                    write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
                    write_workspace_gitignore(task.workspace_dir)
                    post_non_e2e_fp = (
                        self._workspace_non_e2e_fingerprint(
                            task.workspace_dir,
                            ignore_migrations_after=baseline_migrations,
                        )
                        if only_e2e_failed
                        else ""
                    )
                    post_backend_fp = (
                        self._workspace_backend_fingerprint(
                            task.workspace_dir,
                            ignore_migrations_after=baseline_migrations,
                        )
                        if backend_passed_cleanly
                        else ""
                    )
                    next_only_e2e = bool(
                        only_e2e_failed
                        and pre_non_e2e_fp
                        and pre_non_e2e_fp == post_non_e2e_fp
                        and (task.workspace_dir / "src" / "frontend" / "dist" / "index.html").exists()
                    )
                    next_skip_backend = bool(
                        not next_only_e2e
                        and backend_passed_cleanly
                        and pre_backend_fp
                        and pre_backend_fp == post_backend_fp
                    )
                    if not next_only_e2e and not next_skip_backend:
                        self._prune_draft_migrations(task.workspace_dir, baseline_migrations)
                    attempt += 1

                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return

                delivery_warnings = list(dict.fromkeys([*warnings, *advisory_problems, *fatal_problems]))

                # La spec actual ya está verificada: refrescar manifest, .gitignore y limpiar symlinks antes del commit.
                _remove_symlinks(task.workspace_dir)
                write_workspace_gitignore(task.workspace_dir)
                if task.spec_id:
                    write_manifest(
                        task.workspace_dir,
                        task,
                        task.implemented_spec_ids | {task.spec_id},
                    )

                artifacts = strategy.collect(handle)

                if task.requires_github:
                    self._publish(task, status_event("pushing", "subiendo commit a GitHub"))
                    message = self._commit_message(task)
                    try:
                        commit_info = await asyncio.to_thread(
                            GitHubService().commit_and_push_workspace,
                            task.access_token,
                            task.user_id,
                            task.repo_name,
                            task.branch,
                            str(task.workspace_dir),
                            message,
                            process_cb=lambda proc: self._set_git_proc(task.run_id, proc),
                        )
                    except HTTPException as exc:
                        # El código SÍ existe y se conserva (push_ok=False → nunca se borra).
                        outcome = "push_failed"
                        safe_detail = redact_secrets(str(exc.detail), task.api_keys.values())
                        self._safe_persist(
                            task, artifacts, {}, status="push_failed", generated=True,
                            error=f"GitHub: {safe_detail}",
                        )
                        self._publish(task, error_event("github_push_failed", f"GitHub: {safe_detail}"))
                        return
                    push_ok = True

                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return

                outcome = "completed"
                duration_minutes = round((time.monotonic() - started_monotonic) / 60, 2)
                self._safe_persist(
                    task, artifacts, commit_info, status="completed", generated=True,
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
                self._publish(
                    task,
                    done_event("ok", **done_payload),
                )
        except CodegenError as exc:
            outcome = exc.code if exc.code in ("timeout", "deploy_check_failed", "verification_failed") else "error"
            self._safe_persist(task, artifacts, {}, status=outcome, generated=False, error=exc.message)
            self._publish(task, error_event(exc.code, exc.message))
        except FileNotFoundError as exc:
            outcome = "error"
            self._safe_persist(task, artifacts, {}, status="error", generated=False, error=str(exc))
            self._publish(task, error_event("opencode_not_found", str(exc)))
        except Exception as exc:  # defensivo: nunca romper el pipeline sin evento
            outcome = "internal"
            tb = traceback.format_exc()
            logger.error("Error interno en run %s: %s\n%s", task.run_id, exc, tb)
            self._safe_persist(task, artifacts, {}, status="internal", generated=False, error=str(exc))
            self._publish(task, error_event("internal", "Error interno durante la generación; consulta los logs con el run_id."))
        finally:
            try:
                # No borrar el workspace si el usuario ya relanzó otro run sobre el mismo
                # proyecto: ambos comparten ruta y el run nuevo es ahora el dueño.
                active = self.active_run(task.project_id)
                owns_workspace = active is None or active.run_id == task.run_id
                should_purge = task.cancel_requested and owns_workspace
                preserve_prior_specs = bool(task.spec_id and task.implemented_spec_ids and task.retention == "keep")
                retain = True
                if handle is not None:
                    # Al cancelar la spec 0 o en retention=delete, purgar todo el workspace;
                    # en incremental con specs previas en retention=keep, conservar las anteriores.
                    if (should_purge and not preserve_prior_specs) or (task.retention == "delete" and push_ok):
                        retain = False
                    strategy.cleanup(handle, retain_files=retain)
                    if should_purge and not preserve_prior_specs:
                        with contextlib.suppress(Exception):
                            if handle.workspace_dir.exists():
                                shutil.rmtree(handle.workspace_dir, ignore_errors=True)
                if shared_postgres is not None:
                    self._active_postgres.pop(task.run_id, None)
                    with contextlib.suppress(Exception):
                        shared_postgres.close()
                if handle is not None and retain and prior_git_head and (
                    should_purge or outcome not in ("completed", "push_failed")
                ):
                    await asyncio.to_thread(self._restore_git_baseline, handle.workspace_dir, prior_git_head)
                if should_purge:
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
                            self._cleanup_ephemeral_artifacts(handle.workspace_dir)
                elif handle is not None and retain:
                    # El código fuente puede conservarse para la siguiente spec, pero
                    # los entornos y builds ocupan cientos de MB y se recrean.
                    with contextlib.suppress(Exception):
                        _remove_symlinks(handle.workspace_dir)
                        self._cleanup_ephemeral_artifacts(handle.workspace_dir)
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
                self._finish(task, outcome, finish_extra)
                # Gracia post-fin: el run sigue consultable 10 min para reconexiones.
                self._schedule_eviction(task)
            finally:
                task._cleanup_pending = False

    async def _publish_existing(self, task: CodegenTask) -> None:
        """Publica el workspace verificado sin invocar IA ni borrar sus archivos/documentos."""
        started = time.monotonic()
        outcome = "error"
        info: dict[str, Any] = {}
        task._cleanup_pending = True
        try:
            guard = self._guard_violation(task)
            if guard:
                raise CodegenError(*guard, status_code=409)
            self._publish(task, status_event("queued"))
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                self._preflight(task)
                write_deploy_files(task.workspace_dir, task)
                write_base_scaffold(task.workspace_dir, task)
                write_kosmo_verification_assets(task.workspace_dir, task, overwrite_manifest=False)
                write_workspace_gitignore(task.workspace_dir)
                artifacts = OpenCodeEngine().collect(task.workspace_dir)
                if not artifacts.files:
                    raise CodegenError("workspace_missing", "No hay archivos de código local para publicar", 409)
                await self._verify_artifact_contract(task)
                if task.cancel_requested:
                    raise CodegenError("cancelled", "Publicación cancelada; el código local se conserva")
                _remove_symlinks(task.workspace_dir)
                write_workspace_gitignore(task.workspace_dir)
                self._publish(task, status_event("pushing", "publicando código existente en GitHub"))
                info = await asyncio.to_thread(
                    GitHubService().commit_and_push_workspace,
                    task.access_token, task.user_id, task.repo_name, task.branch,
                    str(task.workspace_dir), self._commit_message(task),
                    process_cb=lambda proc: self._set_git_proc(task.run_id, proc),
                )
                duration = round((time.monotonic() - started) / 60, 2)
                self._persist_code_doc(task, artifacts, info, status="completed", generated=True, duration_minutes=duration)
                info.update(files_count=len(artifacts.files), repo_url=f"https://github.com/{task.repo_name}", duration_minutes=duration)
                outcome = "completed"
                self._publish(task, done_event("ok", files_count=len(artifacts.files), summary="", commit_sha=info.get("commit_sha"), repo_url=info["repo_url"], duration_minutes=duration))
        except CodegenError as exc:
            outcome = "cancelled" if exc.code == "cancelled" else "error"
            self._publish(task, error_event(exc.code, redact_secrets(exc.message, task.api_keys.values())))
        except HTTPException as exc:
            outcome = "push_failed"
            self._publish(
                task,
                error_event("github_push_failed", f"GitHub: {redact_secrets(str(exc.detail), task.api_keys.values())}"),
            )
        except Exception:
            logger.exception("No se pudo publicar el código existente del run %s", task.run_id)
            self._publish(task, error_event("internal", "No se pudo completar la publicación; el código local se conserva"))
        finally:
            try:
                # Un fallo de publicación nunca invalida la generación anterior ni borra el workspace.
                self._finish(task, outcome, info)
                self._schedule_eviction(task)
            finally:
                task._cleanup_pending = False

    def cancel(self, run_id: str) -> None:
        task = self._runs.get(run_id)
        if task is None or getattr(task, "finished", False) is True:
            return
        task.cancel_requested = True

        try:
            running_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        def _abort_runtime() -> None:
            proc = task.process
            if proc is not None:
                if hasattr(proc, "kill") and callable(proc.kill):
                    with contextlib.suppress(Exception):
                        proc.kill()
                else:
                    from app.modules.codegen.engine import kill_process_tree

                    kill_process_tree(proc)
            verifier = self._active_verifiers.pop(run_id, None)
            if verifier is not None:
                with contextlib.suppress(Exception):
                    verifier.close()
            pg = self._active_postgres.pop(run_id, None)
            if pg is not None:
                with contextlib.suppress(Exception):
                    pg.close()
            git_proc = self._active_git_procs.pop(run_id, None)
            if git_proc is not None:
                from app.modules.codegen.engine import kill_process_tree

                kill_process_tree(git_proc)

        if running_loop is not None:
            threading.Thread(
                target=_abort_runtime,
                name=f"kosmo-cancel-{run_id[:12]}",
                daemon=True,
            ).start()
        else:
            _abort_runtime()

        self._publish(task, error_event("cancelled", "Cancelado por el usuario"))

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
            self._safe_persist(
                task,
                CodegenArtifacts(),
                {},
                status="cancelled",
                generated=False,
                error="Cancelado por el usuario",
            )

    # ── Verificación determinista post-agente ─────────────────────────────

    VERIFY_CHECK_TIMEOUT_SECONDS = 600  # 10 min por check: nunca se cuelga el pipeline

    @staticmethod
    def _ruff_command() -> list[str]:
        # Ruff is KOSMO's verifier, independent of the generated app's venv.
        binary = shutil.which("ruff")
        return [binary, "check", "."] if binary else [sys.executable, "-m", "ruff", "check", "."]

    @staticmethod
    def _workspace_python(workspace: Path) -> list[str]:
        """Python del venv del workspace, incluso si el ejecutable aún falta.

        El verificador repara el enlace de Python antes de importar. Si hay
        ``pyproject.toml`` no se cae al Python global: se exige el entorno del
        proyecto para no ocultar dependencias ausentes.
        """
        backend = workspace / "src" / "backend"
        for rel in (".venv/Scripts/python.exe", ".venv/bin/python", ".venv/bin/python3"):
            candidate = backend / rel
            if candidate.exists():
                return [str(candidate)]
        venv_cfg = backend / ".venv" / "pyvenv.cfg"
        if venv_cfg.exists() or (backend / "pyproject.toml").exists():
            rel = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
            return [str(backend / rel)]
        return [sys.executable or "python"]

    @staticmethod
    def _run_check(workspace: Path, cwd_rel: str, cmd: list[str], check_name: str) -> tuple[bool, str]:
        target_dir = workspace / cwd_rel
        if not target_dir.exists():
            return True, f"{check_name}: omitido (directorio {cwd_rel} no existe)"

        binary = cmd[0]
        # Si el ejecutable no está disponible en este entorno host (ej. bunx/bun en el contenedor del backend),
        # intentar fallback a npx/npm o tolerar la ausencia (fue validado por el runner en el contenedor).
        if not shutil.which(binary) and not Path(binary).exists():
            if binary == "bunx" and shutil.which("npx"):
                cmd = ["npx", *cmd[1:]]
            elif binary == "bun" and shutil.which("npm"):
                cmd = ["npm", *cmd[1:]]
            else:
                if check_name == "ruff backend":
                    return False, "ruff backend: herramienta no disponible en KOSMO; actualiza la instalación."
                logger.warning(
                    "Verificación determinista '%s' omitida: '%s' no está instalado en el entorno host/backend",
                    check_name,
                    binary,
                )
                return True, f"{check_name}: omitido ('{binary}' no disponible en host, validado por runner)"

        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        # Aislar de variables de entorno del host que contaminan subprocesos Python de diferente versión
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        env.pop("VIRTUAL_ENV", None)
        # Aislar de base de datos host para que las pruebas corran en SQLite local
        env.pop("DATABASE_URL", None)
        env.pop("DATABASE_URL_SYNC", None)
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(target_dir),
                capture_output=True,
                text=True,
                env=env,
                timeout=CodegenService.VERIFY_CHECK_TIMEOUT_SECONDS,
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            mins = CodegenService.VERIFY_CHECK_TIMEOUT_SECONDS // 60
            return False, f"{check_name}: TIMEOUT (> {mins} min)"
        except FileNotFoundError as exc:
            if check_name == "ruff backend":
                return False, "ruff backend: herramienta no disponible en KOSMO; actualiza la instalación."
            logger.warning("Verificación '%s' no ejecutable en host: %s", check_name, exc)
            return True, f"{check_name}: omitido (herramienta no disponible en host: {exc})"
        except Exception as exc:  # binario con error de ejecución
            return False, f"{check_name}: {type(exc).__name__}: {exc}"
        if proc.returncode != 0:
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-800:]
            if check_name == "ruff backend" and "No module named ruff" in tail:
                # Si el python del venv local no contiene ruff, intentar con ruff directo o sys.executable
                fallback_cmd = CodegenService._ruff_command()
                if fallback_cmd == cmd:
                    return False, "ruff backend: herramienta no disponible en KOSMO; actualiza la instalación."
                try:
                    f_proc = subprocess.run(
                        fallback_cmd,
                        cwd=str(target_dir),
                        capture_output=True,
                        text=True,
                        env=env,
                        timeout=CodegenService.VERIFY_CHECK_TIMEOUT_SECONDS,
                        errors="replace",
                    )
                    if f_proc.returncode == 0:
                        return True, ""
                    fallback_tail = ((f_proc.stdout or "") + "\n" + (f_proc.stderr or ""))[-800:]
                    return False, f"{check_name} falló (exit={f_proc.returncode}):\n{fallback_tail}"
                except Exception as exc:
                    return False, f"{check_name}: {type(exc).__name__}: no se pudo ejecutar la verificación."
            return False, f"{check_name} falló (exit={proc.returncode}):\n{tail}"
        return True, ""

    @classmethod
    def _deploy_contract_fatal(cls, workspace: Path) -> list[str]:
        """Violaciones ESTRUCTURALES (la app no desplegaría): bloquean el push."""
        return static_gates.deploy_contract_fatal(workspace)

    @classmethod
    def _deploy_contract_warnings(cls, workspace: Path) -> list[str]:
        """Advertencias de CONFIGURACIÓN (no bloquean): se avisan y el push continúa."""
        return static_gates.deploy_contract_warnings(workspace)

    @classmethod
    def _check_spec_implementation(cls, task: CodegenTask) -> list[str]:
        """Detecta si el agente salió prematuramente sin implementar los archivos del módulo."""
        return static_gates.check_spec_implementation(task.workspace_dir, task.spec_id, task.spec_name)

    @classmethod
    def _check_api_frontend_parity(cls, task: CodegenTask) -> list[str]:
        """Verifica que los recursos de negocio expuestos en backend tengan cobertura en frontend."""
        return static_gates.check_api_frontend_parity(task.workspace_dir, task.spec_id)

    @classmethod
    def _playwright_smoke_script(cls) -> str:
        """Script inline para ejecutar un smoke test con Playwright y Chromium sobre el build de Vite."""
        return static_gates.playwright_smoke_script()

    @staticmethod
    def _clean_first_spec_workspace(workspace: Path) -> None:
        """Limpia artefactos de intentos previos cuando aún no hay ninguna spec aprobada."""
        if not workspace.exists():
            return
        for entry in list(workspace.iterdir()):
            if entry.name == ".git":
                continue
            with contextlib.suppress(OSError):
                if entry.is_symlink() or entry.is_file():
                    entry.unlink(missing_ok=True)
                elif entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)

    @staticmethod
    def _migration_guard(workspace: Path) -> list[str]:
        """Exige migraciones reales cuando hay modelos ORM y bloquea operaciones destructivas."""
        versions = workspace / "src" / "backend" / "migrations" / "versions"
        alembic_ini = workspace / "src" / "backend" / "alembic.ini"
        backend_pkg = workspace / "src" / "backend" / "backend"
        problems: list[str] = []
        version_files = sorted(versions.glob("*.py")) if versions.exists() else []
        if alembic_ini.exists() and backend_pkg.exists() and not version_files:
            has_models = any(
                re.search(r"class\s+\w+\([^)]*\bBase\b", _read_generated_text(py_file))
                for py_file in backend_pkg.rglob("*.py")
                if "tests" not in py_file.parts
            )
            if has_models:
                problems.append(
                    "Faltan migraciones Alembic en src/backend/migrations/versions/ para los modelos SQLAlchemy declarados."
                )
        for path in version_files:
            text = _read_generated_text(path)
            # Las operaciones del downgrade no bloquean el upgrade; solo auditar upgrade.
            upgrade_text = text.split("def downgrade", 1)[0]
            for operation in ("op.drop_table(", "op.drop_column("):
                if operation in upgrade_text:
                    problems.append(
                        f"{path.name}: operación destructiva {operation} requiere revisión"
                    )
        return problems

    @staticmethod
    def _migration_check_command(workspace: Path) -> list[str]:
        """Genera y valida migraciones dentro de un PostgreSQL efímero."""
        script = (
            "set -eu\n"
            'if [ -z "${DATABASE_URL:-}" ]; then echo "DATABASE_URL no configurada"; exit 1; fi\n'
            'if [ ! -x .venv/bin/python ] && [ -f pyproject.toml ]; then\n'
            '  uv venv --allow-existing --system-site-packages --python /usr/local/bin/python >/dev/null 2>&1 || true\n'
            'fi\n'
            'PY=.venv/bin/python\n'
            'if [ ! -x "$PY" ]; then echo "El .venv del proyecto no tiene Python"; exit 1; fi\n'
            '"$PY" -m alembic -c alembic.ini upgrade head\n'
            'if [ ! -d migrations/versions ] || [ -z "$(find migrations/versions -maxdepth 1 -name \'*.py\' -print -quit)" ]; then\n'
            '  "$PY" -m alembic -c alembic.ini revision --autogenerate -m kosmo_initial\n'
            '  "$PY" -m alembic -c alembic.ini upgrade head\n'
            "fi\n"
            'if ! "$PY" -m alembic -c alembic.ini check; then\n'
            '  "$PY" -m alembic -c alembic.ini revision --autogenerate -m kosmo_spec\n'
            '  "$PY" -m alembic -c alembic.ini upgrade head\n'
            "fi\n"
            'if command -v ruff >/dev/null 2>&1 && [ -d migrations/versions ]; then\n'
            '  ruff check --fix --quiet migrations/versions >/dev/null 2>&1 || true\n'
            "fi\n"
            '"$PY" -m alembic -c alembic.ini check\n'
            'test "$("$PY" -m alembic -c alembic.ini heads | wc -l)" -eq 1\n'
            'if [ -n "${TEST_DATABASE_URL:-}" ] && [ "${TEST_DATABASE_URL}" != "${DATABASE_URL}" ]; then\n'
            '  DATABASE_URL="$TEST_DATABASE_URL" "$PY" -m alembic -c alembic.ini upgrade head\n'
            "fi\n"
        )
        return ["sh", "-c", script]

    @staticmethod
    def _has_eslint_setup(frontend_dir: Path) -> bool:
        has_config = any(
            (frontend_dir / cfg).exists()
            for cfg in (
                "eslint.config.js",
                "eslint.config.mjs",
                "eslint.config.ts",
                "eslint.config.cjs",
                ".eslintrc.js",
                ".eslintrc.cjs",
                ".eslintrc.json",
                ".eslintrc.yml",
                ".eslintrc",
            )
        )
        if not has_config:
            return False
        if (frontend_dir / "node_modules" / ".bin" / "eslint").exists():
            return True
        pkg_json = frontend_dir / "package.json"
        if pkg_json.exists():
            with contextlib.suppress(Exception):
                pkg_data = json.loads(_read_generated_text(pkg_json))
                deps = {
                    **(pkg_data.get("dependencies") or {}),
                    **(pkg_data.get("devDependencies") or {}),
                }
                return "eslint" in deps
        return False

    @staticmethod
    def _frontend_deps_hash(frontend_dir: Path) -> str:
        hasher = hashlib.sha256()
        for fname in ("package.json", "bun.lock", "bun.lockb"):
            fpath = frontend_dir / fname
            if fpath.exists():
                hasher.update(fname.encode("utf-8"))
                hasher.update(fpath.read_bytes())
        return hasher.hexdigest()

    @classmethod
    def _frontend_deps_current(cls, workspace: Path, frontend_dir: Path) -> bool:
        if not (frontend_dir / "node_modules" / ".bin" / "tsc").exists():
            return False
        stamp = workspace / ".kosmo" / ".fe-deps.sha256"
        current_hash = cls._frontend_deps_hash(frontend_dir)
        if not stamp.exists():
            # OpenCode instala node_modules en Pasada 0 sin escribir .fe-deps.sha256:
            # si ya existen binarios clave y bun.lock, asumir dependencias vigentes.
            if (frontend_dir / "node_modules" / ".bin" / "vite").exists() and (
                (frontend_dir / "bun.lock").exists() or (frontend_dir / "bun.lockb").exists()
            ):
                with contextlib.suppress(OSError):
                    stamp.parent.mkdir(parents=True, exist_ok=True)
                    stamp.write_text(current_hash, encoding="utf-8")
                return True
            return False
        with contextlib.suppress(OSError):
            return stamp.read_text(encoding="utf-8").strip() == current_hash
        return False

    @classmethod
    def _verification_checks(
        cls,
        workspace: Path,
        level: str,
        spec_id: str | None = None,
        *,
        include_e2e: bool = True,
        allow_missing_frontend_deps: bool = False,
        skip_playwright_smoke: bool = False,
    ) -> list[tuple[str, str, list[str]]]:
        """Toolchain determinista que el pipeline ejecuta (no confía en el agente)."""
        py = cls._workspace_python(workspace)
        ruff_cmd = cls._ruff_command()

        checks: list[tuple[str, str, list[str]]] = []
        backend_dir = workspace / "src" / "backend"
        if (
            allow_missing_frontend_deps
            and (backend_dir / "pyproject.toml").exists()
            and not (backend_dir / ".venv" / "bin" / "python").exists()
        ):
            checks.append(
                (
                    "prepare backend",
                    "src/backend",
                    [
                        "sh",
                        "-c",
                        "uv venv --allow-existing --system-site-packages --python /usr/local/bin/python >/dev/null 2>&1 || true; "
                        "if [ -f uv.lock ]; then uv sync --frozen --offline >/dev/null 2>&1 || true; fi",
                    ],
                )
            )
        checks.append(("ruff backend", "src/backend", ruff_cmd))
        frontend_dir = workspace / "src" / "frontend"
        has_fe_deps = (
            (frontend_dir / "node_modules").exists()
            or (workspace / ".kosmo" / ".bun-cache").exists()
        )
        run_frontend = not allow_missing_frontend_deps or has_fe_deps
        if level != "full":
            if run_frontend and (frontend_dir / "package.json").exists():
                checks.append(("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"]))
                if cls._has_eslint_setup(frontend_dir):
                    checks.append(("eslint frontend", "src/frontend", ["bunx", "eslint", "."]))
            return checks

        checks.append(("import app", "src/backend", [*py, "-c", "from backend.main import app"]))
        if (workspace / "src" / "backend" / "alembic.ini").exists():
            checks.append(
                (
                    get_db_target().migration_check_name,
                    "src/backend",
                    cls._migration_check_command(workspace),
                )
            )
            # La migración inicial se autogenera durante el check anterior: lint solo sobre migrations/versions.
            ruff_migrations_cmd = [*ruff_cmd[:-1], "migrations/versions"] if ruff_cmd and ruff_cmd[-1] == "." else ruff_cmd
            checks.append(("ruff backend (final)", "src/backend", ruff_migrations_cmd))
        checks.append(("smoke backend", "src/backend", [*py, "-c", static_gates.backend_smoke_script()]))
        if (workspace / "src" / "backend" / "tests").exists():
            checks.append(
                (
                    "pytest backend",
                    "src/backend",
                    [*py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml=../../.kosmo/pytest-report.xml"],
                )
            )
        has_build = False
        if run_frontend and (frontend_dir / "package.json").exists():
            if not cls._frontend_deps_current(workspace, frontend_dir):
                checks.append(("prepare frontend", "src/frontend", ["bun", "install", "--offline"]))
            # Typecheck antes de Vitest para fallar rápido ante errores de tipos.
            checks.append(("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"]))
            if cls._has_eslint_setup(frontend_dir):
                checks.append(("eslint frontend", "src/frontend", ["bunx", "eslint", "."]))
            frontend_tests = [
                path
                for path in frontend_dir.rglob("*")
                if path.is_file()
                and path.suffix in {".ts", ".tsx"}
                and (".test." in path.name or ".spec." in path.name)
                and "node_modules" not in path.parts
            ]
            if frontend_tests:
                package_json = frontend_dir / "package.json"
                test_script = ""
                if package_json.exists():
                    with contextlib.suppress(Exception):
                        test_script = str(
                            json.loads(_read_generated_text(package_json)).get("scripts", {}).get("test") or ""
                        )
                if "vitest" in test_script.lower():
                    test_command = [
                        "bunx",
                        "vitest",
                        "run",
                        "--maxWorkers=2",
                        "--reporter=default",
                        "--reporter=json",
                        "--outputFile=../../.kosmo/vitest-report.json",
                    ]
                elif test_script:
                    test_command = ["bun", "run", "test"]
                else:
                    test_command = ["bun", "test"]
                checks.append(("test frontend", "src/frontend", test_command))

            pkg_json = frontend_dir / "package.json"
            if pkg_json.exists():
                try:
                    data = json.loads(_read_generated_text(pkg_json))
                    has_build = bool(data.get("scripts", {}).get("build"))
                except Exception:
                    pass
        runner_ready = run_frontend and include_e2e and (
            (workspace / ".kosmo" / "e2e" / "runner.mjs").exists()
            and (workspace / "src" / "frontend" / "dist" / "index.html").exists()
        )
        has_real_e2e = runner_ready and (workspace / ".kosmo" / "e2e" / "run-real.sh").exists()
        if has_build:
            checks.append(("build frontend", "src/frontend", ["bun", "run", "build"]))
            if not has_real_e2e and not skip_playwright_smoke:
                checks.append(("smoke frontend (playwright)", "src/frontend", ["bun", "-e", cls._playwright_smoke_script()]))
        if has_real_e2e:
            checks.append(
                (
                    "e2e frontend (real)",
                    "src/frontend",
                    ["sh", "../../.kosmo/e2e/run-real.sh"],
                )
            )
        elif runner_ready:
            checks.append(
                ("e2e frontend", "src/frontend", ["bun", "../../.kosmo/e2e/runner.mjs"])
            )
        return checks

    @classmethod
    def _build_remediation_prompt(
        cls, task: CodegenTask, problems: list[str], attempt: int = 1, max_attempts: int = 3
    ) -> str:
        """Generates a targeted remediation prompt for OpenCode to fix verification failures."""
        formatted_problems = "\n".join(f"• {p}" for p in problems)
        module_slug = ArchitectureContract.for_spec(task.spec_name, task.spec_id).module_slug
        lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
        return (
            f"{lang_policy}\n\n"
            f"CRITICAL - AUTOMATED CODE REMEDIATION (Attempt {attempt}/{max_attempts}):\n"
            "The automated verification suite found the following blocking failures:\n\n"
            f"{formatted_problems}\n\n"
            "MANDATORY FIX INSTRUCTIONS:\n"
            "1. If the failure is Playwright / real E2E / blank screen / JS runtime:\n"
            "   - Inspect src/frontend/src/App.tsx and main view components immediately.\n"
            "   - Ensure React components never crash on undefined/loading API data.\n"
            "   - The root component MUST render visible HTML elements inside `#root`.\n"
            "   - If `e2e frontend (real)` fails because the freshly migrated DB is empty (e.g. `/login` redirects to `/setup` or seed records/IDs are missing), you are AUTHORIZED to update `.kosmo/e2e/manifest.json` (keeping flow `id`s required by `quality.json`) to complete `/setup` / login (`@example.com` or `@company.com`, never `.test`/`.local`), log out before switching users (`POST /auth/logout`), wait after submit with `expect_url`/`expect_text` before `goto`, and seed real preconditions via UI or `api` steps (`capture` + `${var}`). NEVER weaken auth or guards in `src/` to pass an E2E flow.\n\n"
            "2. If the failure is API-Frontend Parity:\n"
            "   - The backend exposes routes not consumed or rendered by the frontend.\n"
            f"   - Create the missing views/tables/forms in `src/frontend/src/views/{module_slug}/` (never legacy pages/ or components/).\n"
            "   - Wire requests via `apiRequest` from `@/api/client` and register routes in `App.tsx`.\n\n"
            "3. If the failure is Auth / Security / Passwords:\n"
            "   - Expose a real login endpoint and enforce `password: str = Field(..., min_length=8)` in creation/registration Pydantic schemas.\n"
            "   - Never authorize using `X-Actor-*` headers or `localStorage`.\n\n"
            "4. If the failure is build/compile (frontend) or backend (`import app` / smoke / ruff / pytest):\n"
            "   - Fix the TypeScript/JSX, import, or test errors shown above.\n"
            "   - Ensure `from backend.main import app` and `pytest` pass cleanly.\n\n"
            f"{get_db_target().remediation_migration_hint}"
            "6. Fast scoped local check before replying:\n"
            "   - `.venv` and `node_modules` are already installed in the container: do NOT re-run `uv sync` or `bun install` unless you edited `pyproject.toml` or `package.json`, and run frontend tests via `bun run test` (never raw `vitest`).\n"
            "   - Do NOT waste turns reading `.kosmo/check.py` or `.kosmo/e2e/runner.mjs`; edit the affected files directly and validate once with `python3 .kosmo/check.py --stage all` (plus `ruff`, only failing/module tests, `tsc`, and `bun run build` for modified layers; KOSMO re-runs the full suite in Phase 4).\n"
            "   - Always use relative paths starting with `src/` (never absolute paths).\n"
            "   - You MUST invoke `write`/`edit` tools to fix files on disk; text-only replies are forbidden.\n\n"
            f"{lang_policy}"
        )

    def _persist_traceability(
        self,
        task: CodegenTask,
        technical_value: dict[str, Any],
        trace: Any,
    ) -> None:
        if not task.spec_id:
            return
        try:
            from app.modules.agents.tools import _save_document

            value = dict(technical_value)
            value["traceability"] = trace.as_dict()
            value["traceability_valid"] = not trace.issues
            raw = json.dumps(value, ensure_ascii=False, indent=2)
            spec_docs = task.documents.setdefault("specs", {}).setdefault(task.spec_id, {})
            spec_docs[TECHNICAL_REQUIREMENTS_DOC_KEY] = raw
            _save_document(
                task.project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, raw, task.spec_id
            )
            hidden = (
                task.workspace_dir
                / ".kosmo"
                / "specs"
                / task.spec_id
                / "traceability.json"
            )
            hidden.parent.mkdir(parents=True, exist_ok=True)
            hidden.write_text(
                json.dumps(trace.as_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            logger.warning(
                "[CodegenService] No se pudo persistir la trazabilidad de spec %s",
                task.spec_id,
                exc_info=True,
            )

    @staticmethod
    def _cleanup_ephemeral_artifacts(workspace: Path) -> None:
        """Elimina entornos y builds efímeros para no consumir disco.

        El código fuente se conserva (o se elimina según ``retention``); lo que
        nunca debe persistir son ``.venv``, ``node_modules``, ``dist`` ni caches
        de herramientas. En la siguiente generación se recrean desde el código
        clonado de GitHub.
        """
        for rel in (
            "src/backend/.venv",
            "src/frontend/node_modules",
            "src/frontend/dist",
            "dist",
            "build",
            ".venv",
            ".pytest_cache",
            ".ruff_cache",
            ".mypy_cache",
            ".kosmo/.bun-cache",
            ".kosmo/opencode-home",
            "src/backend/.pytest_cache",
            "src/backend/.ruff_cache",
            "src/backend/.mypy_cache",
        ):
            target = workspace / rel
            if target.is_symlink():
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)
            elif target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            elif target.is_file():
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)
        for db_dir in (workspace, workspace / "src" / "backend"):
            if not db_dir.is_dir():
                continue
            for pattern in ("*.db", "*.db-wal", "*.db-shm", "*.sqlite", "*.sqlite3"):
                for db_file in db_dir.glob(pattern):
                    if db_file.is_file():
                        with contextlib.suppress(OSError):
                            db_file.unlink(missing_ok=True)

    @staticmethod
    def _security_scan_text(path: Path, text: str) -> str:
        """Extrae solo código ejecutable; ignora comentarios, docstrings y tests."""
        return static_gates.security_scan_text(path, text)

    @classmethod
    def _security_contract_issues(cls, workspace: Path, spec_id: str | None) -> list[str]:
        """Impide publicar autenticación basada en cabeceras o localStorage del cliente."""
        return static_gates.security_contract_issues(workspace, spec_id)

    @staticmethod
    def _password_minimum_issue(root: Path) -> str | None:
        """Detecta campos ``password`` sin un mínimo razonable en Pydantic."""
        return static_gates.password_minimum_issue(root)

    @classmethod
    def _auth_contract_issues(cls, workspace: Path, spec_id: str | None) -> list[str]:
        """Si se crean credenciales, debe existir un login utilizable."""
        return static_gates.auth_contract_issues(workspace, spec_id)

    @staticmethod
    def _quality_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
        """Gates flexibles derivados del contrato de calidad de la spec."""
        return static_gates.quality_contract_issues(workspace, spec_id)

    @staticmethod
    def _is_environment_problem(message: str) -> bool:
        """Distingue fallos de infraestructura de fallos del código generado."""
        text = (message or "").lower()
        markers = (
            "sandbox_unavailable",
            "sandbox_start_failed",
            "sandbox_failed",
            "codegen_host_workspace_root",
            "postgresql de verificación no disponible",
            "sqlite de verificación no disponible",
            "bun is unable to write files to tempdir",
            "erofs",
            "playwright omitido",
            "e2e real requiere playwright",
            "executable doesn't exist",
            "chromium_headless_shell",
            "browser was not found",
            "docker-out-of-docker",
        )
        return any(marker in text for marker in markers)

    @staticmethod
    def _resolve_audit_char_budget(provider: str, model: str) -> int:
        """Calcula presupuesto de caracteres por lote según el context_window real del modelo."""
        context_window: int | None = None
        max_output: int | None = None
        with contextlib.suppress(Exception):
            from app.core.pricing.service import PricingCatalogService

            rate = PricingCatalogService.get_rate(provider, model, allow_miss_refresh=False)
            if rate is not None:
                context_window = rate.context_window
                max_output = rate.max_output_tokens
        if not context_window:
            with contextlib.suppress(Exception):
                from sqlalchemy import select as sa_select

                from app.core.catalog.models import ProviderModel
                from app.db.session import get_sync_session

                with get_sync_session() as db:
                    row = db.scalar(
                        sa_select(ProviderModel).where(
                            ProviderModel.provider == (provider or "").lower(),
                            ProviderModel.model_id == model,
                            ProviderModel.is_active.is_(True),
                        )
                    )
                    if row and row.context_window:
                        context_window = row.context_window

        effective_ctx = context_window if context_window and context_window > 0 else 32_000
        reserved = min(max_output or 4_096, 8_192) + 4_500
        safe_input_tokens = max(4_000, int((effective_ctx - reserved) * 0.50))
        return min(90_000, max(12_000, safe_input_tokens * 3))

    @staticmethod
    def _audit_symbol_index(ws: Path, files: list[Path]) -> str:
        """Índice compacto de archivos y símbolos/rutas para evitar falsos positivos entre lotes."""
        lines: list[str] = []
        for path in files:
            rel = path.relative_to(ws).as_posix()
            text = _read_generated_text(path)
            if not text:
                continue
            symbols: list[str] = []
            if path.suffix == ".py":
                try:
                    tree = ast.parse(text)
                    for stmt in tree.body:
                        if isinstance(stmt, ast.ClassDef):
                            symbols.append(f"class {stmt.name}")
                        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            symbols.append(stmt.name)
                except SyntaxError:
                    symbols = re.findall(r"^(?:def|async def|class)\s+([a-zA-Z_]\w*)", text, re.MULTILINE)
            else:
                symbols = [
                    m.group(1) or m.group(2)
                    for m in re.finditer(
                        r"export\s+(?:default\s+)?(?:async\s+)?function\s+([a-zA-Z_]\w*)|export\s+const\s+([a-zA-Z_]\w*)",
                        text,
                    )
                ]
            lines.append(f"- {rel}: {', '.join(symbols) if symbols else '(módulo)'}")
        return "\n".join(lines)

    @staticmethod
    def _split_code_for_audit(rel: str, text: str, max_block_chars: int) -> list[tuple[str, str]]:
        """Divide un archivo grande por unidades sintácticas (AST en Python o bloques de líneas) sin perder contenido."""
        if len(text) <= max_block_chars:
            return [(rel, text)]

        parts: list[str] = []
        if rel.endswith(".py"):
            try:
                tree = ast.parse(text)
                lines = text.splitlines(keepends=True)
                buf: list[str] = []
                buf_len = 0
                for stmt in tree.body:
                    start = max(0, getattr(stmt, "lineno", 1) - 1)
                    end = getattr(stmt, "end_lineno", len(lines)) or len(lines)
                    segment = "".join(lines[start:end])
                    if buf and buf_len + len(segment) > max_block_chars:
                        parts.append("".join(buf))
                        buf = [segment]
                        buf_len = len(segment)
                    else:
                        buf.append(segment)
                        buf_len += len(segment)
                if buf:
                    parts.append("".join(buf))
            except SyntaxError:
                parts = []

        if not parts:
            buf = []
            buf_len = 0
            for line in text.splitlines(keepends=True):
                if buf and buf_len + len(line) > max_block_chars:
                    parts.append("".join(buf))
                    buf = [line]
                    buf_len = len(line)
                else:
                    buf.append(line)
                    buf_len += len(line)
            if buf:
                parts.append("".join(buf))

        total_parts = len(parts)
        return [(f"{rel} [parte {idx}/{total_parts}]", chunk) for idx, chunk in enumerate(parts, start=1)]

    @classmethod
    def _build_audit_batches(
        cls,
        ws: Path,
        contract: ArchitectureContract,
        budget_chars: int,
    ) -> tuple[str, list[tuple[str, list[tuple[str, str]]]]]:
        """Arma lotes completos Backend y Frontend respetando el presupuesto del modelo sin descartar archivos."""
        backend_files: list[Path] = []
        be_mod = ws / contract.backend_dir
        if be_mod.is_dir():
            backend_files.extend(
                sorted(
                    p
                    for p in be_mod.rglob("*.py")
                    if "__pycache__" not in p.parts and p.name != "__init__.py"
                )
            )
        fe_files: list[Path] = []
        fe_src = ws / "src" / "frontend" / "src"
        if (fe_src / "App.tsx").is_file():
            fe_files.append(fe_src / "App.tsx")
        fe_api = fe_src / "api"
        if fe_api.is_dir():
            slug_tokens = [tok for tok in contract.module_slug.split("_") if len(tok) >= 4]
            fe_files.extend(
                sorted(
                    p
                    for p in fe_api.glob("*.ts*")
                    if p.name != "client.ts"
                    and (
                        contract.module_slug in p.stem.lower()
                        or any(tok in p.stem.lower() for tok in slug_tokens)
                    )
                )
            )
        fe_mod = ws / contract.frontend_dir
        if fe_mod.is_dir():
            fe_files.extend(
                sorted(
                    p
                    for p in fe_mod.rglob("*.ts*")
                    if p.is_file() and ".test." not in p.name and ".spec." not in p.name
                )
            )

        symbol_index = cls._audit_symbol_index(ws, backend_files + fe_files)
        max_single = max(6_000, int(budget_chars * 0.75))
        batches: list[tuple[str, list[tuple[str, str]]]] = []

        for scope_name, file_list in (("backend", backend_files), ("frontend", fe_files)):
            if not file_list:
                continue
            current: list[tuple[str, str]] = []
            current_chars = 0
            for path in file_list:
                rel = path.relative_to(ws).as_posix()
                text = _read_generated_text(path)
                if not text:
                    continue
                for label, chunk in cls._split_code_for_audit(rel, text, max_single):
                    block = f"\n--- {label} ---\n{chunk}"
                    if current and current_chars + len(block) > budget_chars:
                        batches.append((scope_name, current))
                        current = [(label, block)]
                        current_chars = len(block)
                    else:
                        current.append((label, block))
                        current_chars += len(block)
            if current:
                batches.append((scope_name, current))

        return symbol_index, batches

    @staticmethod
    def _is_audit_size_or_rate_error(exc: Exception) -> bool:
        msg = str(exc or "").lower()
        return any(
            tok in msg
            for tok in (
                "context_length",
                "context window",
                "maximum context",
                "prompt is too long",
                "too large",
                "request too large",
                "413",
                "rate_limit",
                "rate limit",
                "tokens per min",
                "tpm",
            )
        )

    def _invoke_audit_batch(
        self,
        *,
        task: CodegenTask,
        chat_model: Any,
        tracker: Any,
        sys_prompt: str,
        requirements_text: str,
        symbol_index: str,
        scope_name: str,
        items: list[tuple[str, str]],
        depth: int = 0,
    ) -> list[str]:
        """Ejecuta la auditoría de un lote con halving automático si algún proveedor rechaza el tamaño."""
        from langchain_core.messages import SystemMessage

        from app.modules.agents.common.content_sanitizers import extract_response_text
        from app.modules.codegen.technical_requirements import _extract_json

        code_text = "".join(block for _label, block in items)
        req_slice = requirements_text if len(requirements_text) <= 16_000 else requirements_text[:16_000]
        human_prompt = (
            f"=== REQUISITOS EARS ({task.spec_name}) ===\n{req_slice}\n\n"
            f"=== ÍNDICE COMPLETO DE ARCHIVOS Y SÍMBOLOS DEL MÓDULO (para contexto cruzado) ===\n{symbol_index}\n\n"
            f"=== LOTE ACTUAL ({scope_name.upper()} — no asumas ausente nada que esté en el índice anterior salvo si el símbolo pertenece a este lote) ===\n"
            f"{code_text}"
        )
        try:
            response = chat_model.invoke(
                [SystemMessage(content=sys_prompt), HumanMessage(content=human_prompt)],
                config={"callbacks": [tracker]},
            )
        except Exception as exc:
            if depth < 3 and self._is_audit_size_or_rate_error(exc):
                if len(items) > 1:
                    mid = len(items) // 2
                    left = self._invoke_audit_batch(
                        task=task,
                        chat_model=chat_model,
                        tracker=tracker,
                        sys_prompt=sys_prompt,
                        requirements_text=requirements_text,
                        symbol_index=symbol_index,
                        scope_name=scope_name,
                        items=items[:mid],
                        depth=depth + 1,
                    )
                    right = self._invoke_audit_batch(
                        task=task,
                        chat_model=chat_model,
                        tracker=tracker,
                        sys_prompt=sys_prompt,
                        requirements_text=requirements_text,
                        symbol_index=symbol_index,
                        scope_name=scope_name,
                        items=items[mid:],
                        depth=depth + 1,
                    )
                    return left + right
                if len(items) == 1 and len(items[0][1]) > 8_000:
                    label, block = items[0]
                    lines = block.splitlines(keepends=True)
                    if len(lines) > 20:
                        mid_l = len(lines) // 2
                        return self._invoke_audit_batch(
                            task=task,
                            chat_model=chat_model,
                            tracker=tracker,
                            sys_prompt=sys_prompt,
                            requirements_text=requirements_text,
                            symbol_index=symbol_index,
                            scope_name=scope_name,
                            items=[(f"{label} [a]", "".join(lines[:mid_l]))],
                            depth=depth + 1,
                        ) + self._invoke_audit_batch(
                            task=task,
                            chat_model=chat_model,
                            tracker=tracker,
                            sys_prompt=sys_prompt,
                            requirements_text=requirements_text,
                            symbol_index=symbol_index,
                            scope_name=scope_name,
                            items=[(f"{label} [b]", "".join(lines[mid_l:]))],
                            depth=depth + 1,
                        )
            raise

        parsed = _extract_json(extract_response_text(response))
        if not isinstance(parsed, dict) or parsed.get("compliant") is True:
            return []
        gaps: list[str] = []
        for entry in (parsed.get("gaps") or [])[:8]:
            if isinstance(entry, dict) and entry.get("issue"):
                req_id = str(entry.get("req_id") or "REQ").strip()
                gaps.append(f"Auditoría requisitos ({req_id}): {str(entry['issue']).strip()}")
        return gaps

    def _run_adversarial_requirements_audit(self, task: CodegenTask) -> list[str]:
        """Auditoría adversarial multi-lote sin truncamiento ciego sobre todo el código del módulo."""
        if task.level != "full" or not task.spec_id or task.publish_only:
            return []
        api_key = task.api_keys.get(task.provider, "")
        if not api_key:
            return []
        spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
        requirements_text = str(spec_docs.get("requirements") or "").strip()
        if not requirements_text:
            return []
        contract = ArchitectureContract.for_spec(task.spec_name, task.spec_id)
        budget_chars = self._resolve_audit_char_budget(task.provider, task.model)
        symbol_index, batches = self._build_audit_batches(task.workspace_dir, contract, budget_chars)
        if not batches:
            return []

        self._publish(task, status_event("verifying", "Ejecutando auditoría adversarial de requisitos..."))
        try:
            from app.modules.agents.common.model_factory import get_chat_model
            from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

            sys_prompt = (
                "Eres un auditor adversarial de QA y seguridad. Compara los Criterios de Aceptación EARS "
                "contra el código REAL del lote visible. Reporta ÚNICAMENTE brechas demostrables en los archivos de este lote: "
                "(1) criterios o ramas faltantes (p. ej. dice 'entidad A o entidad B' y solo valida una), "
                "(2) falta de protección de cuentas/roles críticos en endpoints hermanos, "
                "(3) endpoints expuestos en backend sin UI ni botón conectado (verifica primero el índice de archivos del módulo), o "
                "(4) formularios/estados rotos tras errores 403/404/423. "
                "PROHIBIDO reportar faltantes de funciones/vistas que aparezcan en otro archivo del ÍNDICE COMPLETO o en un bloque distinto al de este lote. "
                "NO inventes requisitos fuera del documento ni sugieras refactors de estilo. "
                "Responde SOLO JSON válido: "
                '{"compliant": bool, "gaps": [{"req_id": "REQ-XX", "issue": "descripción breve con archivo y símbolo exacto"}]}.'
            )
            chat_model = get_chat_model(task.provider, task.model, api_key, temperature=0.0)
            tracker = TokenUsageLoggerCallback(
                project_id=task.project_id,
                user_id=task.user_id,
                feature="code_generation",
                stage="AuditoriaRequisitos",
                agent_role="Auditor",
                provider=task.provider,
                model=task.model,
            )

            all_gaps: list[str] = []
            with ThreadPoolExecutor(max_workers=min(4, len(batches))) as pool:
                futures = [
                    pool.submit(
                        self._invoke_audit_batch,
                        task=task,
                        chat_model=chat_model,
                        tracker=tracker,
                        sys_prompt=sys_prompt,
                        requirements_text=requirements_text,
                        symbol_index=symbol_index,
                        scope_name=scope_name,
                        items=items,
                    )
                    for scope_name, items in batches
                ]
                for fut in futures:
                    all_gaps.extend(fut.result())

            seen: set[str] = set()
            deduped: list[str] = []
            for gap in all_gaps:
                key = gap.lower()
                if key not in seen:
                    seen.add(key)
                    deduped.append(gap)
                if len(deduped) >= 8:
                    break
            return deduped
        except Exception as exc:
            logger.warning("[CodegenService] Auditoría adversarial omitida: %s", exc)
            return []

    def _collect_precheck_problems(self, task: CodegenTask) -> tuple[list[str], list[str], list[str]]:
        """Separa fallos estructurales de advertencias heurísticas en prechecks."""
        ws = task.workspace_dir
        structural: list[str] = list(self._deploy_contract_fatal(ws))
        advisory: list[str] = []
        warnings: list[str] = list(self._deploy_contract_warnings(ws))

        if task.spec_id:
            spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
            tasks_valid = spec_docs.get("tasks_valid") is not False
            tasks_text = str(spec_docs.get("tasks") or "") if tasks_valid else ""
            if tasks_text and tasks_valid:
                contract = ArchitectureContract.for_spec(task.spec_name, task.spec_id)
                task_issues = verify_task_files(ws, tasks_text, contract)
                advisory.extend(f"Tarea incumplida: {issue}" for issue in task_issues)

            technical_raw = str(spec_docs.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
            if technical_raw:
                try:
                    technical_value = json.loads(technical_raw)
                    trace = build_traceability(ws, technical_value, tasks_text)
                    self._persist_traceability(task, technical_value, trace)
                    has_tasks = bool((tasks_text or "").strip())
                    for issue in trace.issues:
                        if not has_tasks and issue.endswith("sin tarea asociada"):
                            warnings.append(f"Trazabilidad: {issue}")
                        else:
                            advisory.append(f"Trazabilidad: {issue}")
                except (TypeError, ValueError, json.JSONDecodeError):
                    structural.append("El contrato técnico oculto no es un JSON válido.")

        quality_issues = self._quality_contract_issues(ws, task.spec_id)
        for issue in quality_issues:
            self._publish(task, event("text", text=f"▲ Calidad: {issue}"))
        advisory.extend(quality_issues)

        security_issues = self._security_contract_issues(ws, task.spec_id)
        for issue in security_issues:
            self._publish(task, event("text", text=f"▲ Seguridad: {issue}"))
        advisory.extend(security_issues)

        auth_issues = self._auth_contract_issues(ws, task.spec_id)
        for issue in auth_issues:
            self._publish(task, event("text", text=f"▲ Autenticación: {issue}"))
        advisory.extend(auth_issues)

        advisory.extend(self._check_spec_implementation(task))
        return structural, advisory, warnings

    async def _run_check_list(
        self,
        task: CodegenTask,
        verifier: SandboxVerifier,
        checks: list[tuple[str, str, list[str]]],
        fatal_problems: list[str],
        warnings: list[str],
        *,
        fail_fast: bool = True,
    ) -> bool:
        """Ejecuta una lista de checks dentro del mismo SandboxVerifier. Devuelve migration_guard_checked."""
        ws = task.workspace_dir
        loop = asyncio.get_running_loop()
        migration_guard_checked = False
        blocking_names = {
            "import app",
            "smoke backend",
            "build frontend",
            "smoke frontend (playwright)",
            "e2e frontend",
            "e2e frontend (real)",
            "ruff backend",
            "ruff backend (final)",
            "tsc frontend",
            "eslint frontend",
            "migrations postgres",
            "migrations sqlite",
            "pytest backend",
            "test frontend",
        }
        for name, cwd_rel, cmd in checks:
            if task.cancel_requested:
                break
            if (
                task.level != "full"
                and name in ("tsc frontend", "eslint frontend")
                and not (ws / "src" / "frontend" / "node_modules").exists()
            ):
                self._publish(
                    task,
                    event("text", text=f"[INFO] {name}: omitido (node_modules no instalado en nivel {task.level})"),
                )
                continue
            self._publish(task, status_event("verifying", name))
            check_started = time.monotonic()
            ok, msg = await loop.run_in_executor(None, verifier.run_check, name, cwd_rel, cmd)
            logger.info(
                "[codegen] verificación %s: %.2fs (%s)",
                name,
                time.monotonic() - check_started,
                "ok" if ok else "falló",
            )
            if ok and name == "prepare frontend":
                with contextlib.suppress(OSError):
                    stamp = ws / ".kosmo" / ".fe-deps.sha256"
                    stamp.parent.mkdir(parents=True, exist_ok=True)
                    stamp.write_text(
                        self._frontend_deps_hash(ws / "src" / "frontend"),
                        encoding="utf-8",
                    )
            if ok and name in {"migrations postgres", "migrations sqlite"}:
                guard_issues = self._migration_guard(ws)
                migration_guard_checked = True
                if guard_issues:
                    fatal_problems.extend(guard_issues)
                    if fail_fast:
                        break
            if not ok:
                if msg:
                    tail = msg[-800:].strip()
                    if len(msg) > 800 and "\n" in tail:
                        tail = tail.split("\n", 1)[1].strip() or tail
                else:
                    tail = "Error desconocido"
                if name in blocking_names:
                    fatal_problems.append(f"{name} falló:\n{tail}")
                    if fail_fast:
                        break
                else:
                    warnings.append(f"{name}: {tail}")
                    self._publish(
                        task,
                        event("text", text=f"▲ {name}: observaciones de verificación (no bloqueante)\n{msg}"),
                    )
            elif msg and "omitido" in msg:
                self._publish(task, event("text", text=f"[INFO] {msg}"))
        return migration_guard_checked

    async def _evaluate_verification_problems(
        self,
        task: CodegenTask,
        *,
        include_e2e: bool = True,
        run_prechecks: bool = True,
        only_e2e: bool = False,
        skip_backend: bool = False,
        fail_fast: bool = True,
        ignore_advisory: bool = False,
        advisory_out: list[str] | None = None,
        postgres: DatabaseSandbox | None = None,
        audit_fn: Callable[[], list[str]] | None = None,
        audit_out: dict[str, Any] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Ejecuta prechecks y toda la toolchain en 1 DatabaseSandbox + 1 SandboxVerifier."""
        ws = task.workspace_dir
        _remove_symlinks(ws)
        (ws / ".kosmo").mkdir(parents=True, exist_ok=True)
        if not only_e2e:
            if not skip_backend:
                (ws / ".kosmo" / "pytest-report.xml").unlink(missing_ok=True)
            (ws / ".kosmo" / "vitest-report.json").unlink(missing_ok=True)
        fatal_problems: list[str] = []
        warnings: list[str] = []

        if run_prechecks:
            structural, advisory, pre_warnings = self._collect_precheck_problems(task)
            fatal_problems.extend(structural)
            if advisory_out is not None:
                advisory_out.extend(advisory)
            if not ignore_advisory:
                fatal_problems.extend(advisory)
            warnings.extend(pre_warnings)

            # Solo cortar en fail_fast antes de Stage 1 si hay fallos ESTRUCTURALES;
            # si solo hay advisories, ejecutar igual las herramientas deterministas
            # (ruff/migrations/pytest/tsc/build) para entregar diagnóstico completo.
            if structural and fail_fast:
                return fatal_problems, warnings

        will_run_real_e2e = (
            include_e2e
            and not only_e2e
            and (ws / ".kosmo" / "e2e" / "runner.mjs").exists()
            and (ws / ".kosmo" / "e2e" / "run-real.sh").exists()
        )
        stage1_checks = self._verification_checks(
            ws,
            task.level,
            task.spec_id,
            include_e2e=False,
            allow_missing_frontend_deps=task.publish_only,
            skip_playwright_smoke=will_run_real_e2e,
        )
        if only_e2e:
            stage1_checks = [
                check
                for check in self._verification_checks(
                    ws,
                    task.level,
                    task.spec_id,
                    include_e2e=True,
                    allow_missing_frontend_deps=task.publish_only,
                )
                if "e2e frontend" in check[0]
            ]
        elif skip_backend:
            stage1_checks = [check for check in stage1_checks if check[1] != "src/backend"]

        owns_postgres = False
        postgres_failed = False
        verifier = None
        try:
            if (ws / "src" / "backend" / "alembic.ini").exists():
                if postgres is not None:
                    await asyncio.to_thread(postgres.reset_verify_database)
                else:
                    postgres = create_db_sandbox(task)
                    owns_postgres = True
                    try:
                        await asyncio.to_thread(postgres.start)
                    except Exception as exc:
                        db_label = "PostgreSQL" if isinstance(postgres, PostgresSandbox) else "SQLite"
                        fatal_problems.append(
                            f"{db_label} de verificación no disponible: {exc}"
                        )
                        await asyncio.to_thread(postgres.close)
                        postgres = None
                        postgres_failed = True
            if postgres_failed:
                # Aun sin sandbox de BD, ejecutar checks deterministas (ruff, pytest, tsc, build)
                # para que OpenCode reciba el diagnóstico real del código y no oculte errores.
                stage1_checks = [
                    check
                    for check in stage1_checks
                    if check[0] not in {"migrations postgres", "migrations sqlite", "e2e frontend (real)"}
                ]
                if not stage1_checks:
                    return fatal_problems, warnings
            if postgres is not None and postgres.dev_database_url and not only_e2e and not skip_backend:
                await asyncio.to_thread(postgres.reset_dev_database)
            verifier_env = None
            if postgres is not None:
                ran_migrations_in_pass = (
                    not only_e2e
                    and not skip_backend
                    and (ws / "src" / "backend" / "alembic.ini").exists()
                )
                verifier_env = {
                    "DATABASE_URL": postgres.database_url,
                    # Si `migrations postgres` acaba de migrar `kosmo_verify` vacía en esta pasada,
                    # `run-real.sh` no necesita dropear y re-migrar todo el esquema de nuevo.
                    "KOSMO_E2E_RESET_DB": "0" if ran_migrations_in_pass else "1",
                }
                if postgres.dev_database_url:
                    verifier_env["TEST_DATABASE_URL"] = postgres.dev_database_url
            verifier = SandboxVerifier(
                task,
                stage1_checks,
                network_name=postgres.network_name if postgres else None,
                extra_environment=verifier_env,
            )
            try:
                await asyncio.to_thread(verifier.start)
                self._active_verifiers[task.run_id] = verifier
            except Exception as exc:
                fatal_problems.append(f"sandbox_unavailable: {exc}")
                return fatal_problems, warnings

            audit_task: asyncio.Task[list[str]] | None = None
            if only_e2e:
                migration_guard_checked = await self._run_check_list(
                    task, verifier, stage1_checks, fatal_problems, warnings, fail_fast=fail_fast
                )
            else:
                prefix_names = {"prepare backend", "ruff backend", "import app"}
                prefix_checks = [c for c in stage1_checks if c[0] in prefix_names]
                backend_checks = [
                    c for c in stage1_checks if c[0] not in prefix_names and c[1] == "src/backend"
                ]
                frontend_checks = [
                    c for c in stage1_checks if c[0] not in prefix_names and c[1] != "src/backend"
                ]

                pre_prefix_fatal_count = len(fatal_problems)
                migration_guard_checked = await self._run_check_list(
                    task, verifier, prefix_checks, fatal_problems, warnings, fail_fast=fail_fast
                )
                prefix_failed = len(fatal_problems) > pre_prefix_fatal_count
                if prefix_failed and fail_fast:
                    _remove_symlinks(ws)
                    return fatal_problems, warnings

                if audit_fn is not None and not prefix_failed:
                    audit_task = asyncio.create_task(asyncio.to_thread(audit_fn))

                be_fatal: list[str] = []
                be_warnings: list[str] = []
                fe_fatal: list[str] = []
                fe_warnings: list[str] = []

                async def _run_backend_branch() -> bool:
                    if not backend_checks:
                        return False
                    return await self._run_check_list(
                        task, verifier, backend_checks, be_fatal, be_warnings, fail_fast=fail_fast
                    )

                async def _run_frontend_branch() -> bool:
                    if not frontend_checks:
                        return False
                    return await self._run_check_list(
                        task, verifier, frontend_checks, fe_fatal, fe_warnings, fail_fast=fail_fast
                    )

                be_guard_checked, _ = await asyncio.gather(
                    _run_backend_branch(),
                    _run_frontend_branch(),
                )
                migration_guard_checked = migration_guard_checked or be_guard_checked
                fatal_problems.extend(be_fatal)
                fatal_problems.extend(fe_fatal)
                warnings.extend(be_warnings)
                warnings.extend(fe_warnings)

                # Si Stage 1 pasó y se pidió E2E, evaluar E2E en el MISMO Postgres + SandboxVerifier
                # (aquí dist/index.html ya fue generado por build frontend).
                if not fatal_problems and include_e2e:
                    e2e_checks = [
                        check
                        for check in self._verification_checks(
                            ws,
                            task.level,
                            task.spec_id,
                            include_e2e=True,
                            allow_missing_frontend_deps=task.publish_only,
                        )
                        if "e2e frontend" in check[0]
                    ]
                    if e2e_checks:
                        await self._run_check_list(
                            task, verifier, e2e_checks, fatal_problems, warnings, fail_fast=fail_fast
                        )

            _remove_symlinks(ws)
            if not only_e2e and not migration_guard_checked:
                fatal_problems.extend(self._migration_guard(ws))
            if not only_e2e and not fatal_problems and task.spec_id:
                tech_raw = str(
                    task.documents.get("specs", {}).get(task.spec_id, {}).get(TECHNICAL_REQUIREMENTS_DOC_KEY) or ""
                )
                if tech_raw:
                    with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                        fatal_problems.extend(verify_executed_tests(ws, json.loads(tech_raw)))

            if not only_e2e and audit_task is not None:
                joined_fatal = "\n".join(fatal_problems)
                blocked_audit = any(
                    m in joined_fatal
                    for m in (
                        "ruff backend",
                        "import app",
                        "migrations postgres",
                        "migrations sqlite",
                        "sandbox_unavailable",
                        "PostgreSQL de verificación",
                        "SQLite de verificación",
                    )
                )
                if blocked_audit:
                    audit_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await audit_task
                else:
                    audit_gaps = await audit_task
                    if audit_out is not None:
                        audit_out["reviewed"] = True
                        audit_out["gaps"] = audit_gaps
        finally:
            if "audit_task" in locals() and audit_task is not None and not audit_task.done():
                audit_task.cancel()
            _remove_symlinks(ws)
            self._active_verifiers.pop(task.run_id, None)
            if verifier is not None:
                await asyncio.to_thread(verifier.close)
            if owns_postgres and postgres is not None:
                await asyncio.to_thread(postgres.close)

        return fatal_problems, warnings

    async def _verify_artifact_contract(self, task: CodegenTask) -> None:
        """Hard gates post-agente: solo lo ESTRUCTURAL bloquea el push."""
        fatal_problems, warnings = await self._evaluate_verification_problems(task, ignore_advisory=True)
        for warning in warnings:
            self._publish(
                task, event("text", text=f"▲ Advertencia de despliegue: {warning}")
            )
        if fatal_problems:
            raise CodegenError(
                "deploy_check_failed",
                "Contrato de despliegue o verificación violado: " + " | ".join(fatal_problems[:6]),
            )

    # ── Reconexión (estándar SSE) ────────────────────────────────────────

    async def attach(self, user_id: str, run_id: str, after: int = 0) -> AsyncIterator[CodegenEvent]:
        """Replay de eventos faltantes (seq > after) + transmisión en vivo."""
        task = self._runs.get(run_id)
        if task is None or task.user_id != user_id:
            raise CodegenError("run_not_found", "La generación no existe o ya expiró", 404)

        queue: asyncio.Queue[CodegenEvent | None] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_MAX)
        task.subscribers.add(queue)
        highest_replayed_seq = after

        try:
            # Replay desde el log asegurando no perder eventos emitidos durante la conexión
            for entry in list(task.event_log):
                if entry["seq"] > after:
                    yield CodegenEvent(kind=entry["kind"], payload=entry["payload"], seq=entry["seq"])
                    highest_replayed_seq = max(highest_replayed_seq, entry["seq"])

            if task.finished and not any(entry["seq"] > highest_replayed_seq for entry in task.event_log):
                return

            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    if task.finished:
                        break
                    yield CodegenEvent(kind="ping", payload={})
                    continue
                if ev is None:
                    break
                if ev.seq is not None and ev.seq <= highest_replayed_seq:
                    continue
                yield ev
                if ev.seq is not None:
                    highest_replayed_seq = max(highest_replayed_seq, ev.seq)
                if task.finished and queue.empty():
                    break
                if queue not in task.subscribers and queue.empty():
                    break
        finally:
            task.subscribers.discard(queue)

    def get_run_status(self, user_id: str, run_id: str) -> dict[str, Any] | None:
        task = self._runs.get(run_id)
        if task is None or task.user_id != user_id:
            return None
        fin = task.final_info
        return {
            "run_id": task.run_id,
            "active": not task.finished,
            "status": "running" if not task.finished else fin.get("status", "unknown"),
            "project_id": task.project_id,
            "project_name": getattr(task, "project_name", ""),
            "spec_id": task.spec_id,
            "spec_name": task.spec_name,
            "started_at": task.started_at,
            "files_count": fin.get("files_count"),
            "commit_sha": fin.get("commit_sha"),
            "repo_url": fin.get("repo_url"),
            "duration_minutes": fin.get("duration_minutes"),
            "usage": fin.get("usage"),
            "error": fin.get("error"),
            "warnings": fin.get("warnings"),
        }

    def list_runs(self, user_id: str, project_id: str | None = None) -> list[dict[str, Any]]:
        runs = []
        for task in list(self._runs.values()):
            if task.user_id != user_id:
                continue
            if project_id and task.project_id != project_id:
                continue
            runs.append(self.get_run_status(user_id, task.run_id) or {})
        return runs

    # ── Huérfanos ────────────────────────────────────────────────────────

    @staticmethod
    def reap_orphans() -> None:
        """Mata procesos huérfanos de reinicios previos del backend.

        1. opencode vía `{GENERATED_CODE_ROOT}/{user_id}/{project_id}/.run.pid` (árbol completo).
        2. Smoke servers huérfanos: procesos python/uvicorn lanzados por el agente dentro de
           un workspace (su CommandLine contiene GENERATED_CODE_ROOT) que no están en ningún
           árbol de run — p.ej. un `uvicorn backend.main:app` en background que sobrevivió.
        """
        import psutil

        root = Path(settings.generated_code_root).resolve()
        if root.exists():
            for pid_file in root.glob("*/*/.run.pid"):
                try:
                    pid = int(_read_generated_text(pid_file, max_bytes=128).strip())
                except (OSError, ValueError):
                    pid_file.unlink(missing_ok=True)
                    continue
                try:
                    proc = psutil.Process(pid)
                    cmdline = " ".join(proc.cmdline()).lower()
                    cwd = Path(proc.cwd()).resolve()
                    workspace = pid_file.parent.resolve()
                    if "opencode" not in cmdline or (cwd != workspace and workspace not in cwd.parents):
                        pid_file.unlink(missing_ok=True)
                        continue
                except psutil.NoSuchProcess:
                    pid_file.unlink(missing_ok=True)
                    continue
                except Exception:
                    pid_file.unlink(missing_ok=True)
                    continue
                try:
                    children = proc.children(recursive=True)
                    for child in reversed(children):
                        child.kill()
                    proc.kill()
                    logger.warning("Reaper: matado huérfano %s (pid=%s)", pid_file.parent, pid)
                except Exception:
                    logger.warning("Reaper: no se pudo matar pid=%s", pid, exc_info=True)
                pid_file.unlink(missing_ok=True)

            # Smoke servers huérfanos (python/uvicorn con el workspace en CommandLine o CWD).
            root_lower = str(root).lower()
            for proc in psutil.process_iter(attrs=["pid", "name", "cmdline", "cwd"]):
                try:
                    name = (proc.info.get("name") or "").lower()
                    cmd = " ".join(proc.info.get("cmdline") or [])
                    cwd_str = str(proc.info.get("cwd") or "").lower()
                except Exception:
                    continue
                if root_lower not in cmd.lower() and root_lower not in cwd_str:
                    continue
                if not (name.startswith("python") or name.startswith("uvicorn")):
                    continue
                try:
                    children = proc.children(recursive=True)
                    for child in reversed(children):
                        child.kill()
                    proc.kill()
                    logger.warning("Reaper: matado smoke server huérfano (pid=%s)", proc.info.get("pid"))
                except Exception:
                    logger.warning("Reaper: no se pudo matar smoke pid=%s", proc.info.get("pid"), exc_info=True)

        # Reconciliar filas doc_key="code" atascadas en status="running" tras un reinicio.
        try:
            with get_sync_session() as session:
                running_docs = session.execute(
                    select(Document).where(Document.doc_key == "code", Document.generated.is_(False))
                ).scalars().all()
                for doc in running_docs:
                    if not doc.content:
                        continue
                    try:
                        data = json.loads(doc.content)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(data, dict) and data.get("status") == "running":
                        data["status"] = "error"
                        data["error"] = "Generación interrumpida por reinicio del servidor."
                        doc.content = json.dumps(data, ensure_ascii=False)
                        doc.updated_at = datetime.now(UTC)
        except Exception:
            logger.debug("Reaper: no se pudieron reconciliar filas 'running' en BD", exc_info=True)

        try:
            client = RuntimeEnvironment.get_docker_client()
            for container in client.containers.list(
                all=True, filters={"label": "kosmo_managed=true"}
            ):
                with contextlib.suppress(Exception):
                    container.remove(force=True)
                    logger.warning("Reaper: eliminado contenedor huérfano %s", container.id[:12])
            for net in client.networks.list(filters={"label": "kosmo_managed=true"}):
                with contextlib.suppress(Exception):
                    net.remove()
                    logger.warning("Reaper: eliminada red huérfana %s", getattr(net, "name", net.id[:12]))
        except Exception:
            logger.debug("Reaper: Docker no disponible para reconciliar contenedores", exc_info=True)

    # ── Persistencia ─────────────────────────────────────────────────────

    @staticmethod
    def _commit_message(task: CodegenTask) -> str:
        """Mensaje del commit desde la plantilla del sistema (CODEGEN_COMMIT_MESSAGE_TEMPLATE)."""
        name = task.spec_name or "scaffold"
        try:
            return settings.codegen_commit_message_template.format(spec_name=name, spec_id=task.spec_id or "")
        except (KeyError, ValueError):
            prefix = "chore" if not task.spec_id else "feat"
            return f"{prefix}({name}): generación de código — spec {task.spec_id}"

    @staticmethod
    def _safe_persist(
        task: CodegenTask,
        artifacts: CodegenArtifacts,
        commit_info: dict[str, Any],
        status: str,
        generated: bool,
        error: str | None = None,
        duration_minutes: float | None = None,
        warnings: list[str] | None = None,
    ) -> None:
        """La persistencia nunca debe tumbar la generación: fallo → warning y seguir."""
        safe_error = (
            redact_secrets(error, task.api_keys.values())
            if error
            else error
        )
        try:
            CodegenService._persist_code_doc(
                task, artifacts, commit_info, status=status, generated=generated,
                error=safe_error, duration_minutes=duration_minutes, warnings=warnings,
            )
        except Exception:
            logger.warning("No se pudo persistir doc_key=code del run %s", task.run_id, exc_info=True)

    @staticmethod
    def _persist_code_doc(
        task: CodegenTask,
        artifacts: CodegenArtifacts,
        commit_info: dict[str, Any],
        status: str,
        generated: bool,
        error: str | None = None,
        duration_minutes: float | None = None,
        warnings: list[str] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "status": status,
            "spec_id": task.spec_id,
            "run_id": task.run_id,
            "commit_sha": commit_info.get("commit_sha"),
            "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
            "files_count": len(artifacts.files),
            "summary": artifacts.summary,
            "error": error,
            "duration_minutes": duration_minutes,
            "generated_at": datetime.now(UTC).isoformat(),
        }
        if warnings:
            payload["warnings"] = warnings
        content = json.dumps(
            payload,
            ensure_ascii=False,
        )
        try:
            p_uuid = uuid.UUID(str(task.project_id))
            s_uuid = uuid.UUID(str(task.spec_id)) if task.spec_id else None

            with get_sync_session() as session:
                stmt = select(Document).where(
                    Document.project_id == p_uuid,
                    Document.doc_key == "code",
                )
                if s_uuid:
                    stmt = stmt.where(Document.spec_id == s_uuid)
                else:
                    stmt = stmt.where(Document.spec_id.is_(None))

                doc = session.execute(stmt).scalar_one_or_none()
                if doc:
                    doc.content = content
                    doc.generated = generated
                    doc.updated_at = datetime.now(UTC)
                else:
                    doc = Document(
                        project_id=p_uuid,
                        spec_id=s_uuid,
                        doc_key="code",
                        content=content,
                        generated=generated,
                    )
                    session.add(doc)
            logger.info("Artefacto doc_key=code persistido exitosamente via ORM para run %s", task.run_id)
        except Exception as exc:
            logger.error("Error al persistir doc_key=code via ORM para run %s: %s", task.run_id, exc)
            raise

    @staticmethod
    def find_spec_id_for_run(user_id: str, project_id: str, run_id: str) -> str | None:
        """Busca el `spec_id` asociado a un `run_id` persistido en BD si expiró en RAM."""
        try:
            p_uuid = uuid.UUID(str(project_id).strip())
            u_uuid = uuid.UUID(str(user_id).strip())
        except (ValueError, TypeError, AttributeError):
            return None
        with get_sync_session() as session:
            project = session.get(Project, p_uuid)
            if not project or project.deleted_at is not None or project.owner_id != u_uuid:
                return None
            rows = session.execute(
                select(Document.spec_id, Document.content).where(
                    Document.project_id == p_uuid,
                    Document.doc_key == "code",
                    Document.spec_id.is_not(None),
                )
            ).all()
        for s_uuid, raw in rows:
            with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                if str(json.loads(raw or "{}").get("run_id") or "") == str(run_id):
                    return str(s_uuid)
        return None

    def reset_project_code(
        self,
        user_id: str,
        project_id: str,
        spec_id: str | None = None,
        from_phase: str | None = None,
        *,
        _ignore_active_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Elimina el registro de fases generadas en BD y purga el workspace local."""
        try:
            p_uuid = uuid.UUID(str(project_id).strip())
            u_uuid = uuid.UUID(str(user_id).strip())
            spec_uuid = uuid.UUID(str(spec_id).strip()) if spec_id else None
        except (ValueError, TypeError, AttributeError):
            raise CodegenError("project_not_found", "Proyecto no encontrado", 404) from None
        project_id = str(p_uuid)
        user_id = str(u_uuid)
        active = self.active_run(project_id)
        if active and active.run_id != _ignore_active_run_id:
            raise CodegenError("project_busy", "Hay una generación de código en curso en este proyecto", 409)
        docs_to_delete = [TECHNICAL_REQUIREMENTS_DOC_KEY, "code"]
        if from_phase == "design":
            docs_to_delete = [TECHNICAL_REQUIREMENTS_DOC_KEY, "code", "tasks", "design", "design_files"]
        elif from_phase == "tasks":
            docs_to_delete = [TECHNICAL_REQUIREMENTS_DOC_KEY, "code", "tasks"]

        with get_sync_session() as session:
            project = session.get(Project, p_uuid)
            if not project or project.deleted_at is not None or project.owner_id != u_uuid:
                raise CodegenError("project_not_found", "Proyecto no encontrado", 404)

            stmt = delete(Document).where(
                Document.project_id == p_uuid,
                Document.doc_key.in_(docs_to_delete),
            )
            if spec_uuid:
                stmt = stmt.where(Document.spec_id == spec_uuid)
            session.execute(stmt)
            session.commit()
            remaining_code = session.scalars(
                select(Document.id).where(
                    Document.project_id == p_uuid,
                    Document.doc_key == "code",
                    Document.generated.is_(True),
                )
            ).first()

        if spec_uuid is None or remaining_code is None:
            ws = project_workspace(user_id, project_id)
            if ws.exists():
                shutil.rmtree(ws, ignore_errors=True)

        logger.info(
            "Reset de codegen completado para user=%s project=%s spec=%s from_phase=%s",
            user_id, project_id, spec_id, from_phase,
        )
        return {"status": "ok", "message": f"Estado de generación ({', '.join(docs_to_delete)}) y workspace reiniciados exitosamente"}
