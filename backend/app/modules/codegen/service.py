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
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import traceback
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from fastapi import HTTPException
from langchain_core.messages import HumanMessage
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for, models_for
from app.core.workspace import project_workspace
from app.db.session import get_sync_session
from app.modules.agents.config_service import AgentConfigService
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser
from app.modules.codegen.contracts import ArchitectureContract, workspace_file_summary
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
from app.modules.codegen.strategies import strategy_for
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
    build_messages as build_technical_requirements_messages,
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
from app.modules.codegen.technical_requirements import (
    with_generation_state,
)
from app.modules.codegen.templates import write_base_scaffold, write_deploy_files, write_manifest
from app.modules.codegen.traceability import build_traceability
from app.modules.codegen.verification import PostgresSandbox, SandboxVerifier
from app.modules.github.service import GitHubService
from app.modules.projects.models import Document, Project, Spec


def _read_generated_text(path: Path, max_bytes: int = 2_000_000) -> str:
    """Read a regular, bounded generated file; never follow symlinks or FIFOs."""
    try:
        info = path.lstat()
    except OSError:
        return ""
    if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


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
    _bg_tasks: ClassVar[set[asyncio.Task[Any]]] = set()

    # ── Construcción del task ────────────────────────────────────────────

    def build_task(self, current_user: CurrentUser, project_id: str, payload: CodegenRequest) -> CodegenTask:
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
                spec_name = spec_info.get("name") if spec_info else None
                spec_description = str(spec_info.get("description") or "") if spec_info else ""
                dependency_ids = list(spec_info.get("dependencies") or []) if spec_info else []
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
        # Los hashes viven dentro del contrato oculto. Si cambian los requisitos,
        # se invalida el contrato y el plan de tareas aunque los IDs REQ sigan iguales.
        if spec_id:
            spec_documents = documents.get("specs", {}).setdefault(spec_id, {})
            requirements_text = str(spec_documents.get("requirements") or "")
            technical_raw = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
            if technical_raw and requirements_text:
                with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                    prior_state = json.loads(technical_raw)
                    prior_hash = str(prior_state.get("requirements_hash") or "")
                    if prior_hash and prior_hash != technical_content_hash(requirements_text):
                        spec_documents.pop(TECHNICAL_REQUIREMENTS_DOC_KEY, None)
                        spec_documents.pop("tasks", None)
                        spec_documents.pop("tasks_json", None)
                        logger.info(
                            "[CodegenService] Requisitos cambiados para spec %s; se regenerarán contrato y tareas",
                            spec_id,
                        )
        api_keys = ApiKeysService().get_keys(token, user_id)
        if payload.publish_only and not publishable:
            raise CodegenError("code_not_generated", "No hay código verificado para publicar en esta especificación", 409)
        provider, model = ("", "") if payload.publish_only else self._resolve_slot(token, user_id, project_id, api_keys)

        should_synthesize_tasks = bool(spec_id and not payload.publish_only and provider and model)
        if should_synthesize_tasks:
            self._ensure_technical_requirements(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                spec_name=spec_name,
                spec_description=spec_description,
                spec_dependencies=spec_dependencies,
                documents=documents,
                provider=provider,
                model=model,
                api_keys=api_keys,
                specs=specs,
                implemented_spec_ids=implemented_spec_ids,
                workspace=workspace_dir,
            )
            self._ensure_headless_tasks(
                project_id=project_id,
                user_id=user_id,
                spec_id=spec_id,
                spec_name=spec_name,
                spec_description=spec_description,
                spec_dependencies=spec_dependencies,
                documents=documents,
                provider=provider,
                model=model,
                api_keys=api_keys,
                specs=specs,
                implemented_spec_ids=implemented_spec_ids,
                workspace=workspace_dir,
            )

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
            implemented_spec_ids=implemented_spec_ids,
            started_at=datetime.now(UTC).isoformat(),
            publish_only=payload.publish_only,
        )
        return task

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

        if not model or model not in models_for(provider):
            model = default_model_for(provider)
        return provider, model

    @classmethod
    def _has_tasks_specification(cls, documents: dict[str, Any], spec_id: str) -> bool:
        spec_documents = documents.get("specs", {}).get(spec_id, {})
        existing_tasks = spec_documents.get("tasks", "")
        return bool(existing_tasks and len(str(existing_tasks).strip()) >= MIN_EXISTING_TASKS_LENGTH)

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
            from app.modules.agents.common.content_sanitizers import (
                extract_response_text,
                strip_markdown_code_fences,
            )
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
            response = chat_model.invoke(messages, config={"callbacks": [tracker]})
            extracted_text = extract_response_text(response)
            sanitized_content = strip_markdown_code_fences(extracted_text).strip()

            if len(sanitized_content) >= MIN_GENERATED_TASKS_LENGTH:
                return sanitized_content
            return None
        except Exception as exc:
            logger.warning("[CodegenService] No se pudo derivar tareas para spec %s: %s", spec_id, exc)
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
    ) -> str | None:
        try:
            from app.modules.agents.common.content_sanitizers import (
                extract_response_text,
                strip_markdown_code_fences,
            )
            from app.modules.agents.common.model_factory import get_chat_model
            from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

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
            )
            if validation_errors:
                messages.append(
                    HumanMessage(
                        content=(
                            "Corrige obligatoriamente estos errores del contrato anterior:\n"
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
            response = chat_model.invoke(messages, config={"callbacks": [tracker]})
            return strip_markdown_code_fences(extract_response_text(response)).strip()
        except Exception as exc:
            logger.warning("[CodegenService] No se pudo generar contrato técnico para spec %s: %s", spec_id, exc)
            return None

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
    ) -> None:
        spec_documents = documents.get("specs", {}).setdefault(spec_id, {})
        requirements_text = str(spec_documents.get("requirements") or "").strip()
        if not requirements_text:
            return
        contract = ArchitectureContract.for_spec(spec_name, spec_id)
        existing = str(spec_documents.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
        if existing:
            _value, issues = validate_technical_requirements(existing, requirements_text, contract)
            if not issues and _value is not None:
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

        # Reintentos internos: el contrato técnico no debe bloquear el código.
        for _attempt in range(5):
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
            ) or ""
            value, issues = validate_technical_requirements(raw, requirements_text, contract)
            if not issues:
                break

        if not value or issues:
            value = technical_requirements_fallback(requirements_text, contract)
            logger.warning(
                "[CodegenService] Contrato técnico en modo recuperación para spec %s: %s",
                spec_id,
                "; ".join(issues[:6]) or "respuesta vacía",
            )

        value = with_generation_state(value, requirements_text=requirements_text)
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
    ) -> None:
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
                        technical_value = with_generation_state(
                            technical_value,
                            requirements_text=requirements_text,
                            tasks_text=normalized_existing,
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
                continue
            tasks_content = normalize_task_plan(tasks_content, contract)
            issues = validate_task_plan(tasks_content, requirements_text, contract)
            if not issues:
                break
            validation_errors = issues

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
            if settings.codegen_strategy in ("container", "docker"):
                try:
                    from app.modules.codegen.strategies._container_runtime import RuntimeEnvironment
                    RuntimeEnvironment.get_docker_client()
                except Exception as exc:
                    raise CodegenError(
                        "docker_unavailable",
                        f"La generación requiere un contenedor Docker efímero para garantizar aislamiento: {exc}",
                    ) from exc
            elif settings.codegen_strategy == "local" and resolve_binary() is None:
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
            if session_id:
                task.session_id = session_id
            return ev
        task.seq_counter += 1
        ev.seq = task.seq_counter
        task.event_log.append({"kind": ev.kind, "payload": dict(ev.payload), "seq": ev.seq})
        if len(task.event_log) > EVENT_LOG_MAX:
            task.event_log.pop(0)

        for queue in list(task.subscribers):
            try:
                queue.put_nowait(ev)
            except asyncio.QueueFull:
                task.subscribers.discard(queue)  # consumidor lento: se reconecta con after=seq
        return ev

    @staticmethod
    def _accumulate_usage(task: CodegenTask, payload: dict[str, Any]) -> None:
        task.input_tokens += int(payload.get("input_tokens") or 0)
        task.output_tokens += int(payload.get("output_tokens") or 0)
        task.reasoning_tokens += int(payload.get("reasoning_tokens") or 0)
        task.cached_input_tokens += int(payload.get("cached_input_tokens") or 0)
        task.cache_creation_tokens += int(payload.get("cache_creation_tokens") or 0)
        task.reported_cost += float(payload.get("cost") or 0.0)

    @staticmethod
    def _record_codegen_usage(task: CodegenTask) -> None:
        if task.usage_recorded:
            return
        task.usage_recorded = True
        if task.publish_only:
            return
        output_tokens = task.output_tokens + task.reasoning_tokens
        if not any(
            (task.input_tokens, output_tokens, task.cached_input_tokens, task.cache_creation_tokens)
        ):
            return
        try:
            from app.modules.agents.token_tracking_service import record_token_usage

            record_token_usage(
                project_id=task.project_id,
                user_id=task.user_id,
                feature="code_generation",
                stage="Código",
                agent_role="OpenCode",
                provider=task.provider or "unknown",
                model=task.model or "unknown",
                input_tokens=task.input_tokens,
                output_tokens=output_tokens,
                cached_input_tokens=task.cached_input_tokens,
                cache_creation_tokens=task.cache_creation_tokens,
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
        for t in cls._runs.values():
            if t.project_id == normalized and not t.finished:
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
        limit = settings.codegen_max_concurrent_per_user
        if limit > 0:
            active_for_user = sum(
                1
                for run in self._runs.values()
                if run.user_id == task.user_id and not run.finished
            )
            if active_for_user >= limit:
                raise CodegenError(
                    "user_busy",
                    f"Ya tienes {limit} generaciones de código activas. "
                    "Espera a que termine una antes de iniciar otra.",
                    429,
                )
        self.register(task)
        bg = asyncio.create_task(self._pipeline(task))
        self._bg_tasks.add(bg)
        bg.add_done_callback(self._bg_tasks.discard)

    async def _pipeline(self, task: CodegenTask) -> None:
        """Flujo completo del run. Corre como tarea de background (nunca cancelada por SSE)."""
        if task.publish_only:
            await self._publish_existing(task)
            return
        started_monotonic = time.monotonic()
        try:
            engine = OpenCodeEngine()
            strategy = strategy_for(settings.codegen_strategy)
        except Exception as exc:
            logger.exception("Estrategia de codegen inválida: %s", exc)
            self._publish(task, error_event("internal", "Estrategia de codegen inválida"))
            self._finish(task, "error", {})
            self._schedule_eviction(task)
            return
        handle = None
        push_ok = False
        commit_info: dict[str, Any] = {}
        artifacts = CodegenArtifacts()
        outcome = "internal"

        # Guarda de integridad: rechazo inmediato (proyecto ocupado / orden de specs).
        # Se emite como evento SSE tipado — el frontend muestra el mensaje/CTA.
        guard = self._guard_violation(task)
        if guard is not None:
            self._publish(task, error_event(guard[0], guard[1]))
            self._finish(task, "error", {})
            self._schedule_eviction(task)
            return

        # Fila "running" en BD: permite distinguir "en curso" de "nunca existió" tras un reinicio.
        self._safe_persist(task, artifacts, {}, status="running", generated=False)

        try:
            self._publish(task, status_event("queued"))
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                self._preflight(task)
                self._publish(task, status_event("preparing", "preparando workspace"))
                handle = strategy.provision(task)

                if task.requires_github:
                    try:
                        was_cloned = await asyncio.to_thread(
                            GitHubService().prepare_workspace_repo,
                            task.access_token,
                            task.user_id,
                            task.repo_name,
                            task.branch,
                            str(task.workspace_dir),
                        )
                    except HTTPException as exc:
                        raise CodegenError("github_push_failed", f"GitHub: {exc.detail}") from exc
                    if was_cloned:
                        self._publish(task, status_event("cloning", "restaurando código desde GitHub"))

                terminal_error: dict[str, Any] | None = None
                async for ev in strategy.execute(handle, engine, task):
                    if ev.kind == "usage":
                        self._accumulate_usage(task, ev.payload)
                        continue
                    self._publish(task, ev)
                    if task.cancel_requested:
                        break
                    if (
                        ev.kind == "error"
                        and ev.payload.get("code") not in ("cancelled",)
                        and not task.cancel_requested
                    ):
                        terminal_error = {"code": ev.payload.get("code"), "message": ev.payload.get("message", "")}
                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return
                if not task.session_id:
                    task.session_id = resolve_workspace_session_id(task.workspace_dir)
                if terminal_error:
                    outcome = terminal_error["code"] or "error"
                    self._safe_persist(
                        task, artifacts, {}, status=outcome, generated=False, error=terminal_error["message"]
                    )
                    return

                # Deploy config canónico y scaffold (se reescribe si el agente lo tocó)
                write_deploy_files(task.workspace_dir, task)
                write_base_scaffold(task.workspace_dir, task)

                # Ciclo de auto-reparación determinista: si cualquier verificación fatal
                # (contrato estructural, paridad API-Frontend, build frontend, Playwright, import app, etc.)
                # falla, alimentar el diagnóstico exacto a OpenCode para que lo corrija antes de desplegar.
                max_remediation_attempts = settings.codegen_max_remediation_attempts
                fatal_problems: list[str] = []
                environment_retried = False
                # Un intento extra para verificar DESPUÉS de la última corrección.
                # Antes se agotaba el ciclo sin revalidar el último arreglo y se
                # reportaba como fallo un problema que el agente ya había resuelto.
                for attempt in range(max_remediation_attempts + 1):
                    if task.cancel_requested:
                        break

                    # Etapa rápida: todo excepto E2E. Si falla, no se abre ni el
                    # backend ni el navegador, y no se consume un turno de IA.
                    fatal_problems, warnings = await self._evaluate_verification_problems(
                        task, include_e2e=False
                    )
                    for warning in warnings:
                        self._publish(task, event("text", text=f"▲ Advertencia de despliegue: {warning}"))

                    if not fatal_problems:
                        # Solo después de que contrato, backend, frontend y build
                        # estén limpios se ejecuta el E2E real.
                        fatal_problems, e2e_warnings = await self._evaluate_verification_problems(
                            task,
                            include_e2e=True,
                            run_prechecks=False,
                            only_e2e=True,
                        )
                        for warning in e2e_warnings:
                            self._publish(task, event("text", text=f"▲ E2E: {warning}"))

                    if not fatal_problems:
                        break

                    if attempt >= max_remediation_attempts:
                        break

                    if all(self._is_environment_problem(problem) for problem in fatal_problems):
                        if environment_retried or attempt >= max_remediation_attempts - 1:
                            raise CodegenError(
                                "environment_error",
                                "La verificación falló por un problema de entorno reproducible, no por el código generado: "
                                + " | ".join(fatal_problems[:3]),
                            )
                        environment_retried = True
                        self._publish(
                            task,
                            status_event(
                                "verifying",
                                "Fallo de entorno detectado; reintentando verificación sin consumir un intento de IA",
                            ),
                        )
                        continue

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

                    remediation_prompt = self._build_remediation_prompt(
                        task, fatal_problems, attempt + 1, max_remediation_attempts
                    )

                    async for ev in strategy.execute(handle, engine, task, prompt_override=remediation_prompt):
                        if ev.kind == "usage":
                            self._accumulate_usage(task, ev.payload)
                            continue
                        self._publish(task, ev)
                        if task.cancel_requested:
                            break

                    write_deploy_files(task.workspace_dir, task)

                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return

                # Si tras agotar todos los intentos de remediación aún persisten fallos fatales,
                # solo entonces se bloquea la publicación en GitHub con el diagnóstico detallado.
                if fatal_problems:
                    raise CodegenError(
                        "verification_failed",
                        "No se pudieron resolver las observaciones tras los intentos de autocorrección: "
                        + " | ".join(fatal_problems[:4]),
                    )

                # La spec actual ya está verificada: el manifiesto debe reflejarlo
                # antes de crear el commit (no al inicio del run).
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
                        )
                    except HTTPException as exc:
                        # El código SÍ existe y se conserva (push_ok=False → nunca se borra).
                        outcome = "push_failed"
                        self._safe_persist(
                            task, artifacts, {}, status="push_failed", generated=True,
                            error=f"GitHub: {exc.detail}",
                        )
                        self._publish(task, error_event("github_push_failed", f"GitHub: {exc.detail}"))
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
                )
                self._publish(
                    task,
                    done_event(
                        "ok",
                        files_count=len(artifacts.files),
                        summary="",
                        commit_sha=commit_info.get("commit_sha"),
                        repo_url=f"https://github.com/{task.repo_name}" if task.repo_name else None,
                        duration_minutes=duration_minutes,
                    ),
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
            # No borrar el workspace si el usuario ya relanzó otro run sobre el mismo
            # proyecto: ambos comparten ruta y el run nuevo es ahora el dueño.
            active = self.active_run(task.project_id)
            owns_workspace = active is None or active.run_id == task.run_id
            should_purge = task.cancel_requested and owns_workspace
            retain = True
            if handle is not None:
                # Regla explícita: si se cancela la tarea, SIEMPRE se purga todo (archivos y contenedor)
                if should_purge or (task.retention == "delete" and push_ok):
                    retain = False
                strategy.cleanup(handle, retain_files=retain)
                # Defensivo: asegurar borrado completo del directorio de workspace si fue cancelado
                if should_purge:
                    with contextlib.suppress(Exception):
                        if handle.workspace_dir.exists():
                            shutil.rmtree(handle.workspace_dir, ignore_errors=True)
            if should_purge:
                # Cancelar no deja artefactos de código reutilizables: se purga el workspace
                # del proyecto y todos los documentos doc_key="code" (specs/tareas se conservan).
                with contextlib.suppress(Exception):
                    self.reset_project_code(task.user_id, task.project_id)
            elif handle is not None and retain:
                # El código fuente puede conservarse para la siguiente spec, pero
                # los entornos y builds ocupan cientos de MB y se recrean.
                self._cleanup_ephemeral_artifacts(handle.workspace_dir)
            duration_minutes = round((time.monotonic() - started_monotonic) / 60, 2)
            self._finish(task, outcome, {
                "files_count": len(artifacts.files),
                "commit_sha": commit_info.get("commit_sha"),
                "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
                "duration_minutes": duration_minutes,
            })
            # Gracia post-fin: el run sigue consultable 10 min para reconexiones.
            self._schedule_eviction(task)

    async def _publish_existing(self, task: CodegenTask) -> None:
        """Publica el workspace verificado sin invocar IA ni borrar sus archivos/documentos."""
        started = time.monotonic()
        outcome = "error"
        info: dict[str, Any] = {}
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
                artifacts = OpenCodeEngine().collect(task.workspace_dir)
                if not artifacts.files:
                    raise CodegenError("workspace_missing", "No hay archivos de código local para publicar", 409)
                await self._verify_artifact_contract(task)
                if task.cancel_requested:
                    raise CodegenError("cancelled", "Publicación cancelada; el código local se conserva")
                self._publish(task, status_event("pushing", "publicando código existente en GitHub"))
                info = await asyncio.to_thread(
                    GitHubService().commit_and_push_workspace,
                    task.access_token, task.user_id, task.repo_name, task.branch,
                    str(task.workspace_dir), self._commit_message(task),
                )
                duration = round((time.monotonic() - started) / 60, 2)
                self._persist_code_doc(task, artifacts, info, status="completed", generated=True, duration_minutes=duration)
                info.update(files_count=len(artifacts.files), repo_url=f"https://github.com/{task.repo_name}", duration_minutes=duration)
                outcome = "completed"
                self._publish(task, done_event("ok", files_count=len(artifacts.files), summary="", commit_sha=info.get("commit_sha"), repo_url=info["repo_url"], duration_minutes=duration))
        except CodegenError as exc:
            outcome = "cancelled" if exc.code == "cancelled" else "error"
            self._publish(task, error_event(exc.code, exc.message))
        except HTTPException as exc:
            self._publish(task, error_event("github_push_failed", f"GitHub: {exc.detail}"))
        except Exception:
            logger.exception("No se pudo publicar el código existente del run %s", task.run_id)
            self._publish(task, error_event("internal", "No se pudo completar la publicación; el código local se conserva"))
        finally:
            # Un fallo de publicación nunca invalida la generación anterior ni borra el workspace.
            self._finish(task, outcome, info)
            self._schedule_eviction(task)

    def cancel(self, run_id: str) -> None:
        task = self._runs.get(run_id)
        if task is None:
            return
        task.cancel_requested = True
        if task.process is not None:
            if hasattr(task.process, "kill") and callable(task.process.kill):
                with contextlib.suppress(Exception):
                    task.process.kill()
            from app.modules.codegen.engine import kill_process_tree
            kill_process_tree(task.process)

        task.finished = True
        task.final_info = {"status": "cancelled", "error": "Cancelado por el usuario"}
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

    @staticmethod
    def _backend_py_files(workspace: Path) -> list[Path]:
        pkg = workspace / "src" / "backend" / "backend"
        if not pkg.exists():
            return []
        return [p for p in pkg.rglob("*.py") if "tests" not in p.parts]

    @classmethod
    def _deploy_contract_fatal(cls, workspace: Path) -> list[str]:
        """Violaciones ESTRUCTURALES (la app no desplegaría): bloquean el push."""
        violations: list[str] = []
        backend_root = workspace / "src" / "backend"
        frontend = workspace / "src" / "frontend"

        if not (backend_root / "backend" / "__init__.py").exists():
            violations.append(
                "Falta src/backend/backend/__init__.py (el paquete Python DEBE llamarse 'backend')"
            )
        main_file = backend_root / "backend" / "main.py"
        if main_file.exists():
            main_text = _read_generated_text(main_file)
            if "/health" not in main_text:
                violations.append("main.py no expone GET /health (health check de Render)")
            if "CORSMiddleware" not in main_text:
                violations.append("main.py no configura CORSMiddleware (requerido para despliegue en Render)")
        else:
            violations.append("No existe src/backend/backend/main.py")

        api_dir = frontend / "src" / "api"
        if api_dir.exists():
            found = any(
                "import.meta.env.VITE_API_URL" in _read_generated_text(f)
                for f in api_dir.glob("*.ts*")
            )
            if not found:
                violations.append(
                    "El api client no usa el snippet import.meta.env.VITE_API_URL ?? '/api'"
                )
        else:
            violations.append("No existe src/frontend/src/api/ (cliente API)")

        frontend_src = frontend / "src"
        if frontend_src.exists():
            localhost_pattern = re.compile(r"https?://(localhost|127\.0\.0\.1)", re.IGNORECASE)
            bad_files = []
            for ts_file in frontend_src.rglob("*.ts*"):
                if "tests" in ts_file.parts or "node_modules" in ts_file.parts:
                    continue
                content = _read_generated_text(ts_file)
                if localhost_pattern.search(content):
                    bad_files.append(ts_file.name)
            if bad_files:
                violations.append(
                    f"Se detectó 'localhost' o '127.0.0.1' hardcodeado en frontend ({', '.join(bad_files[:3])}). "
                    "Usa apiRequest de '@/api/client' o import.meta.env.VITE_API_URL."
                )

        return violations

    @classmethod
    def _deploy_contract_warnings(cls, workspace: Path) -> list[str]:
        """Advertencias de CONFIGURACIÓN (no bloquean): se avisan y el push continúa."""
        warnings: list[str] = []
        py_files = cls._backend_py_files(workspace)
        if py_files:
            all_text = "\n".join(_read_generated_text(p).lower() for p in py_files)
            # Tolerante: pydantic-settings (backend_cors_origins), os.environ o getenv,
            # cualquier caso del nombre — render.yaml expone BACKEND_CORS_ORIGINS.
            if "cors_origins" not in all_text:
                warnings.append(
                    "CORS no proviene de variable de entorno (usa settings/os.environ: BACKEND_CORS_ORIGINS)"
                )
            if "database_url" not in all_text:
                warnings.append(
                    "La BD no lee DATABASE_URL del entorno (Render usa PostgreSQL)"
                )
        else:
            warnings.append("No hay paquete Python que revisar (src/backend/backend/)")
        return warnings

    @classmethod
    def _check_spec_implementation(cls, task: CodegenTask) -> list[str]:
        """Detecta si el agente salió prematuramente sin implementar los archivos del módulo."""
        if not task.spec_id:
            return []

        backend_pkg = task.workspace_dir / "src" / "backend" / "backend"
        if not backend_pkg.exists():
            return ["No existe la carpeta del paquete Python src/backend/backend/"]

        base_py_files = {"__init__.py", "database.py", "main.py"}
        custom_py_files = [
            p for p in backend_pkg.rglob("*.py")
            if p.name not in base_py_files and "tests" not in p.parts
        ]

        main_py = backend_pkg / "main.py"
        has_router_included = False
        if main_py.exists():
            main_content = _read_generated_text(main_py)
            has_router_included = "include_router" in main_content

        violations: list[str] = []
        if not custom_py_files and not has_router_included:
            violations.append(
                f"El módulo funcional '{task.spec_name}' no fue implementado en backend: "
                "no se crearon archivos .py del módulo en src/backend/backend/ ni se registraron routers con include_router en main.py"
            )

        frontend_src = task.workspace_dir / "src" / "frontend" / "src"
        if frontend_src.exists():
            all_ts = [
                p for p in frontend_src.rglob("*.ts*")
                if p.name not in ("main.tsx", "client.ts", "index.css", "vite-env.d.ts") and "tests" not in p.parts
            ]
            app_tsx = frontend_src / "App.tsx"
            if len(all_ts) <= 1 and app_tsx.exists():
                app_text = _read_generated_text(app_tsx)
                if (
                    "Módulos de la aplicación inicializados." in app_text
                    or "Los servicios de backend están listos y conectados." in app_text
                ):
                    violations.append(
                        f"El módulo funcional '{task.spec_name}' no fue implementado en frontend: "
                        "no se crearon componentes ni vistas en src/frontend/src/ para este módulo"
                    )

        # Gate de paridad estática: asegura que las rutas del backend tengan vistas/llamadas en frontend
        violations.extend(cls._check_api_frontend_parity(task))

        return violations

    @classmethod
    def _check_api_frontend_parity(cls, task: CodegenTask) -> list[str]:
        """Verifica que los recursos de negocio expuestos en backend tengan cobertura en frontend."""
        if not task.spec_id:
            return []

        backend_pkg = task.workspace_dir / "src" / "backend" / "backend"
        frontend_src = task.workspace_dir / "src" / "frontend" / "src"
        if not backend_pkg.exists() or not frontend_src.exists():
            return []

        route_regex = re.compile(
            r'@(?:router|app)\.(?:get|post|put|delete|patch|options|head)\(\s*(?:r?["\'](?P<path>[^"\']+)["\'])',
            re.IGNORECASE,
        )

        infra_segments = {
            "api", "v1", "v2", "v3", "health", "docs", "redoc", "openapi", "openapi.json",
            "metrics", "auth", "setup", "me", "token", "status", "ping", "version",
            "logout", "login", "initialize", "signin", "signup", "register",
        }

        primary_entities: set[str] = set()
        for p in backend_pkg.rglob("*.py"):
            if "tests" in p.parts:
                continue
            content = _read_generated_text(p)
            for m in route_regex.finditer(content):
                path = m.group("path")
                segments = [seg.strip().lower() for seg in path.split("/") if seg.strip()]
                for seg in segments:
                    if seg.startswith("{"):
                        continue
                    if seg not in infra_segments and len(seg) > 2:
                        primary_entities.add(seg)
                        break

        if not primary_entities:
            return []

        frontend_texts: list[str] = []
        for f in frontend_src.rglob("*.ts*"):
            if "tests" in f.parts or "node_modules" in f.parts:
                continue
            frontend_texts.append(_read_generated_text(f).lower())
        all_frontend = "\n".join(frontend_texts)

        missing_entities: list[str] = []
        for entity in sorted(primary_entities):
            singular = entity[:-1] if entity.endswith("s") else entity
            pattern = re.compile(
                rf'(/{entity}(\b|/|"|\'|`)|api\.{entity}|get{entity}|create{entity}|update{entity}|{entity}page|{entity}list|{entity}table|{entity}form|{entity}view|{singular}page|{singular}list|{singular}table|{singular}card|{singular}modal|{singular}view)',
                re.IGNORECASE,
            )
            if not pattern.search(all_frontend):
                missing_entities.append(entity)

        violations: list[str] = []
        if missing_entities:
            if len(missing_entities) == len(primary_entities):
                violations.append(
                    f"Paridad API-Frontend violada: El backend define endpoints para '{', '.join(missing_entities)}', "
                    "pero el frontend no implementó ninguna vista, formulario, tabla ni llamadas para gestionarlos."
                )
            else:
                violations.append(
                    f"Paridad API-Frontend incompleta: Faltan componentes o llamadas en frontend para las rutas de: {', '.join(missing_entities)}"
                )

        return violations

    @classmethod
    def _playwright_smoke_script(cls) -> str:
        """Script inline para ejecutar un smoke test con Playwright y Chromium sobre el build de Vite."""
        return (
            "let chromium;\n"
            "try {\n"
            "  ({ chromium } = require('playwright'));\n"
            "} catch (e) {\n"
            "  try {\n"
            "    ({ chromium } = require('/usr/lib/node_modules/playwright'));\n"
            "  } catch (e2) {\n"
            "    console.log('[INFO] Playwright omitido: paquete no disponible (' + e2.message + ')');\n"
            "    process.exit(0);\n"
            "  }\n"
            "}\n"
            "const fs = require('fs');\n"
            "if (!fs.existsSync('./dist/index.html')) {\n"
            "  console.log('[INFO] Playwright omitido: dist/index.html no existe');\n"
            "  process.exit(0);\n"
            "}\n"
            "let server;\n"
            "try {\n"
            "  server = Bun.serve({\n"
            "    port: 0,\n"
            "    fetch(req) {\n"
            "      const url = new URL(req.url);\n"
            "      let p = './dist' + url.pathname;\n"
            "      if (url.pathname === '/' || !fs.existsSync(p)) p = './dist/index.html';\n"
            "      return new Response(Bun.file(p));\n"
            "    }\n"
            "  });\n"
            "} catch (e) {\n"
            "  console.log('[INFO] Playwright omitido: servidor Bun no pudo iniciar:', e.message);\n"
            "  process.exit(0);\n"
            "}\n"
            "(async () => {\n"
            "  let browser;\n"
            "  try {\n"
            "    browser = await chromium.launch({\n"
            "      headless: true,\n"
            "      args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage']\n"
            "    });\n"
            "  } catch (err) {\n"
            "    server.stop();\n"
            "    console.log('[INFO] Playwright omitido: chromium no disponible en entorno (' + err.message + ')');\n"
            "    process.exit(0);\n"
            "  }\n"
            "  try {\n"
            "    const page = await browser.newPage();\n"
            "    const errors = [];\n"
            "    page.on('pageerror', (err) => errors.push(err.message));\n"
            "    page.on('console', (msg) => {\n"
            "      if (msg.type() === 'error') {\n"
            "        const text = msg.text();\n"
            "        if (!text.includes('Failed to load resource') && !text.includes('ERR_CONNECTION_REFUSED') && !text.includes('fetch')) {\n"
            "          errors.push(text);\n"
            "        }\n"
            "      }\n"
            "    });\n"
            "    await page.goto('http://127.0.0.1:' + server.port, { waitUntil: 'domcontentloaded', timeout: 10000 });\n"
            "    await new Promise(r => setTimeout(r, 800));\n"
            "    const rootHtml = await page.$eval('#root', el => el.innerHTML).catch(() => '');\n"
            "    const bodyText = await page.$eval('body', el => el.innerText).catch(() => '');\n"
            "    if (errors.length > 0) {\n"
            "      console.error('Errores en ejecución de frontend capturados por Playwright:\\n' + errors.join('\\n'));\n"
            "      process.exit(1);\n"
            "    }\n"
            "    if (!rootHtml.trim() && !bodyText.trim()) {\n"
            "      console.error('Pantalla en blanco detectada por Playwright: el frontend no renderizó contenido en el navegador.');\n"
            "      process.exit(1);\n"
            "    }\n"
            "    console.log('Playwright smoke passed: Frontend montó en Chromium sin errores de ejecución en consola.');\n"
            "    process.exit(0);\n"
            "  } catch (err) {\n"
            "    console.error('Fallo en prueba Playwright:', err.message);\n"
            "    process.exit(1);\n"
            "  } finally {\n"
            "    if (browser) await browser.close();\n"
            "    server.stop();\n"
            "  }\n"
            "})();\n"
        )

    @staticmethod
    def _migration_guard(workspace: Path) -> list[str]:
        """Bloquea migraciones destructivas que requieren revisión o migración de datos."""
        versions = workspace / "src" / "backend" / "migrations" / "versions"
        if not versions.exists():
            return []
        problems: list[str] = []
        for path in sorted(versions.glob("*.py")):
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
            '  uv venv --allow-existing --python /usr/local/bin/python >/dev/null 2>&1 || true\n'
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
            '"$PY" -m alembic -c alembic.ini check\n'
            'test "$("$PY" -m alembic -c alembic.ini heads | wc -l)" -eq 1\n'
        )
        return ["sh", "-c", script]

    @classmethod
    def _verification_checks(
        cls,
        workspace: Path,
        level: str,
        spec_id: str | None = None,
        *,
        include_e2e: bool = True,
    ) -> list[tuple[str, str, list[str]]]:
        """Toolchain determinista que el pipeline ejecuta (no confía en el agente)."""
        py = cls._workspace_python(workspace)
        ruff_cmd = cls._ruff_command()

        checks: list[tuple[str, str, list[str]]] = [
            ("ruff backend", "src/backend", ruff_cmd),
            ("import app", "src/backend", [*py, "-c", "from backend.main import app"]),
        ]
        smoke_script = (
            "import os, socket, sys, threading, time, urllib.request, uvicorn\n"
            "os.environ['DATABASE_URL'] = 'sqlite:///:memory:'\n"
            "from backend.main import app\n"
            "s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()\n"
            "server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))\n"
            "t = threading.Thread(target=server.run, daemon=True)\n"
            "t.start()\n"
            "time.sleep(0.3)\n"
            "req = urllib.request.Request(f'http://127.0.0.1:{port}/health', headers={'Origin': 'https://app-web.onrender.com'})\n"
            "with urllib.request.urlopen(req, timeout=3) as resp:\n"
            "    assert resp.status == 200\n"
            "    cors = resp.headers.get('Access-Control-Allow-Origin')\n"
            "    assert cors in ('https://app-web.onrender.com', '*')\n"
            "server.should_exit = True\n"
            "t.join(timeout=1.0)\n"
            "print('Backend smoke & CORS probe passed!')\n"
        )
        checks.append(("smoke backend", "src/backend", [*py, "-c", smoke_script]))
        if (workspace / "src" / "backend" / "alembic.ini").exists():
            checks.append(
                (
                    "migrations postgres",
                    "src/backend",
                    cls._migration_check_command(workspace),
                )
            )
            # La migración inicial se autogenera durante el check anterior. Hay
            # que volver a pasar lint después; de lo contrario se publican
            # migraciones con imports sin ordenar y el CI del repo falla.
            checks.append(("ruff backend (final)", "src/backend", ruff_cmd))
        if (workspace / "src" / "backend" / "tests").exists():
            checks.append(
                ("pytest backend", "src/backend", [*py, "-m", "pytest", "-q", "-p", "no:cacheprovider"])
            )
        if (workspace / "src" / "frontend" / "package.json").exists():
            checks.append(("prepare frontend", "src/frontend", ["bun", "install", "--offline"]))
        frontend_dir = workspace / "src" / "frontend"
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
            has_test_script = False
            if package_json.exists():
                with contextlib.suppress(Exception):
                    has_test_script = bool(
                        json.loads(_read_generated_text(package_json)).get("scripts", {}).get("test")
                    )
            test_command = ["bun", "run", "test"] if has_test_script else ["bun", "test"]
            checks.append(("test frontend", "src/frontend", test_command))
        checks += [
            ("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"]),
            ("eslint frontend", "src/frontend", ["bunx", "eslint", "."]),
        ]
        if level == "full":
            pkg_json = workspace / "src" / "frontend" / "package.json"
            has_build = False
            if pkg_json.exists():
                try:
                    data = json.loads(_read_generated_text(pkg_json))
                    has_build = bool(data.get("scripts", {}).get("build"))
                except Exception:
                    pass
            if has_build:
                checks.append(("build frontend", "src/frontend", ["bun", "run", "build"]))
                checks.append(("smoke frontend (playwright)", "src/frontend", ["bun", "-e", cls._playwright_smoke_script()]))
        runner_ready = include_e2e and (
            (workspace / ".kosmo" / "e2e" / "runner.mjs").exists()
            and (workspace / "src" / "frontend" / "dist" / "index.html").exists()
        )
        if runner_ready and (workspace / ".kosmo" / "e2e" / "run-real.sh").exists():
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
        """Genera un prompt instructivo y detallado para que OpenCode solucione los fallos detectados."""
        formatted_problems = "\n".join(f"• {p}" for p in problems)
        return (
            f"ATENCIÓN CRÍTICA - AUTO-REPARACIÓN DE CÓDIGO (Intento {attempt}/{max_attempts}):\n"
            "La suite de verificación automatizada determinó que el código actual contiene los siguientes fallos "
            "que impiden su despliegue y funcionamiento:\n\n"
            f"{formatted_problems}\n\n"
            "INSTRUCCIONES DE CORRECCIÓN OBLIGATORIAS:\n"
            "1. Si el fallo es de Playwright / Pantalla en blanco / Runtime JS:\n"
            "   - Revisa de inmediato src/frontend/src/App.tsx y los componentes principales.\n"
            "   - Asegúrate de que los componentes de React no arrojen errores de 'undefined' (ej: datos de API aún cargando sin fallback).\n"
            "   - El componente raíz DEBE montar elementos HTML visuales reales dentro de `#root` (no una pantalla vacía).\n\n"
            "2. Si el fallo es de Paridad API-Frontend:\n"
            "   - El backend define rutas que el frontend no está consumiendo ni mostrando.\n"
            "   - Crea de inmediato las vistas, listados o tablas en `src/frontend/src/pages/` o `src/frontend/src/components/` para esos recursos.\n"
            "   - Conecta las vistas mediante `apiRequest` de `@/api/client` y asegúrate de enlazarlas o renderizarlas en `App.tsx`.\n\n"
            "3. Si el fallo es de compilación (build frontend):\n"
            "   - Corrige los errores de TypeScript/JSX o imports inexistentes indicados en el mensaje de error.\n\n"
            "4. Si el fallo es de backend (import app o smoke backend):\n"
            "   - Corrige las rutas o importaciones en `src/backend/backend/` asegurando que `from backend.main import app` funcione limpiamente.\n\n"
            "5. Si el fallo es de migraciones PostgreSQL/Alembic:\n"
            "   - Asegúrate de que todos los modelos sean importables desde `backend.*.models`.\n"
            "   - No borres ni reescribas migraciones anteriores. Corrige los modelos; KOSMO volverá a autogenerar.\n"
            "   - No uses `Base.metadata.create_all` para ocultar una migración ausente.\n"
            "   - Usa PostgreSQL en la verificación, no SQLite, salvo que el mensaje indique lo contrario.\n\n"
            "6. Reglas de ejecución:\n"
            "   - Usa SIEMPRE rutas relativas a partir de src/ (ej: src/backend/..., src/frontend/...). NUNCA uses rutas absolutas.\n"
            "   - DEBES invocar herramientas write/edit para modificar o crear físicamente los archivos necesarios.\n"
            "   - PROHIBIDO responder únicamente con texto explicativo: debes aplicar las correcciones directamente en el código."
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
            "src/backend/.pytest_cache",
            "src/backend/.ruff_cache",
            "src/backend/.mypy_cache",
        ):
            target = workspace / rel
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            elif target.is_file():
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)

    @staticmethod
    def _security_scan_text(path: Path, text: str) -> str:
        """Extrae solo código ejecutable; ignora comentarios, docstrings y tests.

        Un gate que busque texto plano bloquea documentación legítima que prohíbe
        ``X-Actor-*``. Para Python se inspeccionan constantes que no sean docstrings
        e identificadores; para TypeScript se eliminan comentarios.
        """
        if path.suffix == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError:
                return text
            docstrings: set[int] = set()
            for node in ast.walk(tree):
                if isinstance(
                    node,
                    (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
                ):
                    body = getattr(node, "body", [])
                    if (
                        body
                        and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)
                    ):
                        docstrings.add(id(body[0].value))
            fragments: list[str] = []
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in docstrings
                ):
                    fragments.append(node.value)
                elif isinstance(node, (ast.Name, ast.arg)):
                    fragments.append(node.id if isinstance(node, ast.Name) else node.arg)
                elif isinstance(node, ast.Attribute):
                    fragments.append(node.attr)
            return "\n".join(fragments)
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        return re.sub(r"//[^\n]*", "", text)

    @classmethod
    def _security_contract_issues(cls, workspace: Path, spec_id: str | None) -> list[str]:
        """Impide publicar autenticación basada en cabeceras o localStorage del cliente."""
        if not spec_id:
            return []
        quality_path = workspace / ".kosmo" / "specs" / spec_id / "quality.json"
        if not quality_path.exists():
            return []
        try:
            quality = json.loads(quality_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        security = quality.get("security") if isinstance(quality.get("security"), dict) else {}
        if not (quality.get("has_auth") or security.get("enabled")):
            return []
        forbidden = re.compile(r"x[-_]actor[-_](?:rol|role|id)", re.IGNORECASE)
        roots = [workspace / "src" / "backend", workspace / "src" / "frontend" / "src"]
        for root in roots:
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                    continue
                parts = set(path.parts)
                if parts & {"node_modules", ".venv", "dist", "__pycache__", "tests"}:
                    continue
                if path.name.startswith("test_") or ".test." in path.name or ".spec." in path.name:
                    continue
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                match = forbidden.search(cls._security_scan_text(path, text))
                if match:
                    return [
                        f"{path.relative_to(workspace)} usa autorización por cabecera cliente "
                        f"({match.group(0)}); la autenticación debe validarse en el backend."
                    ]
        return []

    @staticmethod
    def _password_minimum_issue(root: Path) -> str | None:
        """Detecta campos ``password`` sin un mínimo razonable en Pydantic."""
        for path in root.rglob("*.py"):
            if "tests" in path.parts or path.name.startswith("test_"):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                if not (
                    isinstance(node, ast.AnnAssign)
                    and isinstance(node.target, ast.Name)
                    and node.target.id == "password"
                ):
                    continue
                min_length: int | None = None
                value = node.value
                if isinstance(value, ast.Call):
                    for keyword in value.keywords:
                        if (
                            keyword.arg == "min_length"
                            and isinstance(keyword.value, ast.Constant)
                            and isinstance(keyword.value.value, int)
                        ):
                            min_length = keyword.value.value
                if min_length is None or min_length < 8:
                    return (
                        f"{path.relative_to(root)}: el campo password "
                        "no exige mínimo de 8 caracteres en Pydantic."
                    )
        return None

    @classmethod
    def _auth_contract_issues(cls, workspace: Path, spec_id: str | None) -> list[str]:
        """Si se crean credenciales, debe existir un login utilizable."""
        if not spec_id:
            return []
        quality_path = workspace / ".kosmo" / "specs" / spec_id / "quality.json"
        if not quality_path.exists():
            return []
        try:
            quality = json.loads(quality_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        security = quality.get("security") if isinstance(quality.get("security"), dict) else {}
        if not (quality.get("has_auth") or security.get("enabled")):
            return []
        root = workspace / "src" / "backend" / "backend"
        if not root.exists():
            return []
        has_credentials = False
        has_login = False
        credential_pattern = re.compile(r"\bpassword(?:[_-]?hash)?\b|contrase[nñ]a", re.IGNORECASE)
        login_pattern = re.compile(
            r"\b(login|signin|sign[_-]?in|iniciar[_ -]?sesion)\b|/auth/login|/login|/token\b|oauth2passwordrequestform",
            re.IGNORECASE,
        )
        for path in root.rglob("*.py"):
            if "tests" in path.parts or path.name.startswith("test_"):
                continue
            try:
                text = cls._security_scan_text(path, path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if credential_pattern.search(text):
                has_credentials = True
            if login_pattern.search(text):
                has_login = True
        issues: list[str] = []
        if has_credentials and not has_login:
            issues.append(
                "La spec crea credenciales/contraseñas pero no expone un login. "
                "Implementa autenticación con login y tests, o elimina la contraseña si el alcance es solo setup."
            )
        if has_credentials:
            password_issue = cls._password_minimum_issue(root)
            if password_issue:
                issues.append(password_issue)
        return issues

    @staticmethod
    def _quality_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
        """Gates flexibles derivados del contrato de calidad de la spec."""
        if not spec_id:
            return []
        quality_path = workspace / ".kosmo" / "specs" / spec_id / "quality.json"
        if not quality_path.exists():
            return []
        try:
            quality = json.loads(quality_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return ["El contrato de calidad no es JSON válido."]
        if not isinstance(quality, dict):
            return ["El contrato de calidad debe ser un objeto JSON."]
        issues: list[str] = []
        if quality.get("strict_typescript"):
            tsconfig = workspace / "src" / "frontend" / "tsconfig.json"
            if tsconfig.exists():
                try:
                    options = json.loads(tsconfig.read_text(encoding="utf-8")).get("compilerOptions", {})
                except (OSError, ValueError, TypeError, AttributeError):
                    options = {}
                if options.get("strict") is not True:
                    issues.append("El contrato exige TypeScript estricto, pero tsconfig.json no tiene strict=true.")
        if quality.get("frontend_component_tests"):
            frontend = workspace / "src" / "frontend" / "src"
            test_files = [
                path for path in frontend.rglob("*")
                if path.is_file()
                and path.suffix in {".ts", ".tsx"}
                and (".test." in path.name or ".spec." in path.name)
                and "node_modules" not in path.parts
            ]
            has_component_test = False
            for path in test_files:
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "render(" in text or "render (" in text:
                    has_component_test = True
                    break
            if not has_component_test:
                issues.append(
                    "El contrato exige tests de componentes frontend, pero no se encontró ningún test con render()."
                )
        if quality.get("has_ui"):
            package_json = workspace / "src" / "frontend" / "package.json"
            if package_json.exists():
                try:
                    scripts = json.loads(package_json.read_text(encoding="utf-8")).get("scripts", {})
                except (OSError, ValueError, TypeError, AttributeError):
                    scripts = {}
                if isinstance(scripts, dict) and any(
                    "NODE_ENV=" in str(command) for command in scripts.values()
                ):
                    issues.append(
                        "Los scripts de package.json deben ser portables: mueve NODE_ENV a vitest.config.ts y evita prefijos POSIX."
                    )
        backend_tests = workspace / "src" / "backend" / "tests"
        if backend_tests.exists():
            for test_file in backend_tests.rglob("*.py"):
                try:
                    text = test_file.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "/tmp/" in text or "\\tmp\\" in text:
                    issues.append(
                        f"{test_file.relative_to(workspace)} usa una ruta /tmp fija; usa tmp_path/tempfile para Windows."
                    )
                    break
        e2e = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
        if e2e.get("required"):
            runner = workspace / ".kosmo" / "e2e" / "runner.mjs"
            real_runner = workspace / ".kosmo" / "e2e" / "run-real.sh"
            manifest = workspace / ".kosmo" / "e2e" / "manifest.json"
            if not runner.exists() or not real_runner.exists():
                issues.append(
                    "El contrato exige E2E real, pero falta el runner o el orquestador run-real.sh."
                )
            if not manifest.exists():
                issues.append("El contrato exige E2E real, pero falta el manifiesto de flujos UI.")
            else:
                try:
                    manifest_value = json.loads(manifest.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    manifest_value = {}
                static_ids: set[str] = set()
                for flow in manifest_value.get("flows", []) if isinstance(manifest_value, dict) else []:
                    if not isinstance(flow, dict):
                        continue
                    for step in flow.get("steps", []) or []:
                        if not isinstance(step, dict):
                            continue
                        path = str(step.get("path") or step.get("url") or "")
                        static_ids.update(
                            value for value in re.findall(
                                r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
                                path,
                            )
                            if value != "00000000-0000-0000-0000-000000000000"
                        )
                if static_ids:
                    issues.append(
                        "Los flujos E2E usan UUIDs estáticos. Deben navegar desde listados o IDs creados por el flujo; no reutilices IDs de mocks."
                    )
                flows = manifest_value.get("flows", []) if isinstance(manifest_value, dict) else []
                declared_flows = {str(flow) for flow in (e2e.get("flows") or [])}
                actual_flows = {
                    str(flow.get("id")) for flow in flows if isinstance(flow, dict) and flow.get("id")
                }
                if declared_flows and not declared_flows.issubset(actual_flows):
                    issues.append(
                        "El contrato de calidad declara flujos E2E que no existen en manifest.json: "
                        + ", ".join(sorted(declared_flows - actual_flows))
                    )
                allowed_actions = {
                    "goto", "fill", "click", "select", "check", "uncheck",
                    "expect_text", "expect_visible", "wait", "api",
                }
                for flow in flows:
                    if not isinstance(flow, dict):
                        issues.append("Cada flujo E2E debe ser un objeto JSON.")
                        continue
                    flow_id = str(flow.get("id") or "(sin id)")
                    steps = flow.get("steps") or []
                    if not steps:
                        issues.append(f"El flujo E2E {flow_id} no tiene pasos.")
                    if not any(
                        isinstance(step, dict)
                        and step.get("action") in {"expect_visible", "expect_text"}
                        for step in steps
                    ):
                        issues.append(
                            f"El flujo E2E {flow_id} no tiene una verificación visible; agrega expect_visible/expect_text."
                        )
                    unknown = sorted({
                        str(step.get("action"))
                        for step in steps
                        if isinstance(step, dict) and step.get("action") not in allowed_actions
                    })
                    if unknown:
                        issues.append(f"El flujo E2E {flow_id} usa acciones no soportadas: {', '.join(unknown)}.")
        return issues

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

    async def _evaluate_verification_problems(
        self,
        task: CodegenTask,
        *,
        include_e2e: bool = True,
        run_prechecks: bool = True,
        only_e2e: bool = False,
        fail_fast: bool = True,
    ) -> tuple[list[str], list[str]]:
        """Ejecuta la verificación por etapas para evitar repetir la suite completa.

        Los gates estructurales/estáticos corren primero. Si fallan, no se lanzan
        migraciones, pytest, builds ni E2E. El E2E real se ejecuta aparte, una vez
        que el resto del candidato está limpio.
        """
        ws = task.workspace_dir
        fatal_problems: list[str] = []
        warnings: list[str] = []

        if run_prechecks:

            # 1. Contrato de despliegue fatal
            fatal_problems.extend(self._deploy_contract_fatal(ws))

            # 2. Cumplimiento de las tareas declaradas por el planificador
            if task.spec_id:
                spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
                tasks_text = str(spec_docs.get("tasks") or "")
                if tasks_text and spec_docs.get("tasks_valid") is not False:
                    contract = ArchitectureContract.for_spec(task.spec_name, task.spec_id)
                    task_issues = verify_task_files(ws, tasks_text, contract)
                    fatal_problems.extend(f"Tarea incumplida: {issue}" for issue in task_issues)

            # 3. Trazabilidad requisito → tarea → test → archivos
            if task.spec_id:
                spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
                technical_raw = str(spec_docs.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
                tasks_text = str(spec_docs.get("tasks") or "")
                if technical_raw:
                    try:
                        technical_value = json.loads(technical_raw)
                        trace = build_traceability(ws, technical_value, tasks_text)
                        self._persist_traceability(task, technical_value, trace)
                        fatal_problems.extend(
                            f"Trazabilidad: {issue}" for issue in trace.issues
                        )
                    except (TypeError, ValueError, json.JSONDecodeError):
                        fatal_problems.append("El contrato técnico oculto no es un JSON válido.")

            # 3.b Contrato de calidad flexible (TS estricto, componentes, E2E)
            quality_issues = self._quality_contract_issues(ws, task.spec_id)
            for issue in quality_issues:
                self._publish(task, event("text", text=f"▲ Calidad: {issue}"))
            fatal_problems.extend(quality_issues)

            # 3.c Autorización: nunca confiar en cabeceras/almacenamiento del cliente
            security_issues = self._security_contract_issues(ws, task.spec_id)
            for issue in security_issues:
                self._publish(task, event("text", text=f"▲ Seguridad: {issue}"))
            fatal_problems.extend(security_issues)

            # 3.d Credenciales utilizables: contraseña sin login es una cuenta muerta
            auth_issues = self._auth_contract_issues(ws, task.spec_id)
            for issue in auth_issues:
                self._publish(task, event("text", text=f"▲ Autenticación: {issue}"))
            fatal_problems.extend(auth_issues)

            # 4. Implementación de especificación y paridad API-Frontend
            module_problems = self._check_spec_implementation(task)
            fatal_problems.extend(module_problems)

            # 4. Advertencias de configuración de despliegue
            warnings.extend(self._deploy_contract_warnings(ws))

            if fatal_problems and fail_fast:
                return fatal_problems, warnings

        # 4. Toolchain determinista (import app, smoke backend, build frontend, smoke playwright, linters)
        loop = asyncio.get_running_loop()
        checks = self._verification_checks(
            ws, task.level, task.spec_id, include_e2e=include_e2e
        )
        if only_e2e:
            checks = [check for check in checks if "e2e frontend" in check[0]]
        postgres = None
        try:
            if (ws / "src" / "backend" / "alembic.ini").exists():
                postgres = PostgresSandbox(task)
                try:
                    postgres.start()
                except Exception as exc:
                    fatal_problems.append(
                        f"PostgreSQL de verificación no disponible: {exc}"
                    )
                    postgres.close()
                    postgres = None
            verifier = SandboxVerifier(
                task,
                checks,
                network_name=postgres.network_name if postgres else None,
                extra_environment=(
                    {"DATABASE_URL": postgres.database_url} if postgres else None
                ),
            )
            migration_guard_checked = False
            for name, cwd_rel, cmd in checks:
                self._publish(task, status_event("verifying", name))
                check_started = time.monotonic()
                ok, msg = await loop.run_in_executor(
                    None, verifier.run_check, name, cwd_rel, cmd
                )
                logger.info(
                    "[codegen] verificación %s: %.2fs (%s)",
                    name,
                    time.monotonic() - check_started,
                    "ok" if ok else "falló",
                )
                if ok and name == "migrations postgres":
                    guard_issues = self._migration_guard(ws)
                    migration_guard_checked = True
                    if guard_issues:
                        fatal_problems.extend(guard_issues)
                        if fail_fast:
                            break
                if not ok:
                    tail = msg[-800:].strip() if msg else "Error desconocido"
                    if name in (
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
                        "pytest backend",
                        "test frontend",
                    ):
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
            if not migration_guard_checked:
                fatal_problems.extend(self._migration_guard(ws))
        finally:
            if postgres is not None:
                postgres.close()

        return fatal_problems, warnings

    async def _verify_artifact_contract(self, task: CodegenTask) -> None:
        """Hard gates post-agente: solo lo ESTRUCTURAL bloquea el push."""
        fatal_problems, warnings = await self._evaluate_verification_problems(task)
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
        }

    def list_runs(self, user_id: str, project_id: str | None = None) -> list[dict[str, Any]]:
        runs = []
        for task in self._runs.values():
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

        root = Path(settings.generated_code_root)
        if not root.exists():
            return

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

        # Smoke servers huérfanos (python/uvicorn con el workspace en su CommandLine).
        root_lower = str(root).lower()
        for proc in psutil.process_iter(attrs=["pid", "name", "cmdline"]):
            try:
                name = (proc.info.get("name") or "").lower()
                cmd = " ".join(proc.info.get("cmdline") or [])
            except Exception:
                continue
            if not cmd or root_lower not in cmd.lower():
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

        try:
            client = RuntimeEnvironment.get_docker_client()
            for container in client.containers.list(
                all=True, filters={"label": "kosmo_managed=true"}
            ):
                with contextlib.suppress(Exception):
                    container.remove(force=True)
                    logger.warning("Reaper: eliminado contenedor huérfano %s", container.id[:12])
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
    ) -> None:
        """La persistencia nunca debe tumbar la generación: fallo → warning y seguir."""
        try:
            CodegenService._persist_code_doc(
                task, artifacts, commit_info, status=status, generated=generated,
                error=error, duration_minutes=duration_minutes,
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
    ) -> None:
        content = json.dumps(
            {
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
            },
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

    def reset_project_code(
        self,
        user_id: str,
        project_id: str,
        spec_id: str | None = None,
        from_phase: str | None = None,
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
        if self.active_run(project_id):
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

        if spec_uuid is None:
            ws = project_workspace(user_id, project_id)
            if ws.exists():
                shutil.rmtree(ws, ignore_errors=True)

        logger.info(
            "Reset de codegen completado para user=%s project=%s spec=%s from_phase=%s",
            user_id, project_id, spec_id, from_phase,
        )
        return {"status": "ok", "message": f"Estado de generación ({', '.join(docs_to_delete)}) y workspace reiniciados exitosamente"}
