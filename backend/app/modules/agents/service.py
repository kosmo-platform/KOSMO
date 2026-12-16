"""AgentsService — Orquestación central del pipeline SDD y del asistente de chat por fase."""
from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any, ClassVar

from fastapi import HTTPException

from app.core.external_services import to_agent_slot_stage_key
from app.modules.agents.chat.chat_persistence import (
    ProposalStatusConflictError,
    get_chat_history_from_db,
    save_chat_message_to_db,
    update_chat_message_proposal_status,
)
from app.modules.agents.chat.chat_runners import (
    run_design_chat_agent,
    run_discovery_chat_agent,
    run_overview_chat_agent,
    run_requirements_chat_agent,
    run_roadmap_chat_agent,
    run_specs_chat_agent,
    stream_chat_agent,
)
from app.modules.agents.common.document_language import DOCUMENT_PHASES
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.config_service import DEFAULT_RUBRICS, AgentConfigService
from app.modules.agents.credential_resolver import resolve_slot_provider_model_and_key
from app.modules.agents.design_generation import DESIGN_TIMEOUT_SECONDS
from app.modules.agents.runners.design_runner import run_design_agent
from app.modules.agents.runners.discovery_runner import run_discovery_agent
from app.modules.agents.runners.overview_runner import run_overview_agent
from app.modules.agents.runners.requirements_runner import run_requirements_agent
from app.modules.agents.runners.roadmap_runner import run_roadmap_agent
from app.modules.agents.runners.specs_runner import run_specs_agent
from app.modules.agents.runners.tasks_runner import run_tasks_agent
from app.modules.api_keys.service import ApiKeysService


@dataclass(frozen=True)
class PreparedPhaseGeneration:
    """Dependencias resueltas antes de iniciar el stream SSE de generación."""

    doc_key: str
    phase_key: str
    run_agent: Callable[[PhaseExecutionContext], dict]
    provider: str
    model_name: str
    api_key: str
    keys: dict[str, str]
    configs: dict[str, dict]
    content_language: str


class AgentsService:
    """Servicio de aplicación para ejecución de fases SDD, chat contextual y configuraciones."""

    PHASE_RUNNERS: ClassVar[dict[str, tuple[Callable[[PhaseExecutionContext], dict], str]]] = {
        "roadmap": (run_roadmap_agent, "roadmap.creator"),
        "specs": (run_specs_agent, "specs.creator"),
        "overview": (run_overview_agent, "overview.creator"),
        "requirements": (run_requirements_agent, "requirements.creator"),
        "design": (run_design_agent, "design.creator"),
        "tasks": (run_tasks_agent, "tasks.creator"),
    }

    CHAT_RUNNERS: ClassVar[dict[str, tuple[Callable[..., dict], bool]]] = {
        "specs": (run_specs_chat_agent, False),
        "overview": (run_overview_chat_agent, True),
        "requirements": (run_requirements_chat_agent, True),
        "roadmap": (run_roadmap_chat_agent, False),
        "design": (run_design_chat_agent, True),
    }

    @classmethod
    def assert_phase_writable(cls, project_id: str, spec_id: str | None) -> None:
        """Valida integridad de codegen y orden estricto spec-por-spec antes de escribir/generar."""
        from app.modules.codegen.lock import (
            CodegenLock,
            LockedError,
            locked_error_to_http_exception,
        )
        from app.modules.codegen.service import CodegenService

        try:
            lock = CodegenLock(project_id)
            lock.assert_doc_writable(spec_id, CodegenService.get_active_generation(project_id))
            if spec_id:
                lock.assert_phase_order(spec_id)
        except LockedError as exc:
            raise locked_error_to_http_exception(exc) from exc

    @classmethod
    def resolve_phase_runner(
        cls, doc_key: str
    ) -> tuple[Callable[[PhaseExecutionContext], dict], str]:
        return cls.PHASE_RUNNERS.get(doc_key, (run_discovery_agent, "discovery.creator"))

    @classmethod
    def resolve_chat_runner(cls, phase_key: str) -> tuple[Callable[..., dict], bool]:
        return cls.CHAT_RUNNERS.get(phase_key, (run_discovery_chat_agent, False))

    @classmethod
    def prepare_phase_generation(
        cls,
        *,
        project_id: str,
        user_id: str,
        doc_key: str,
        requested_provider: str | None,
        requested_model: str | None,
        project_language: str | None = None,
    ) -> PreparedPhaseGeneration:
        keys = ApiKeysService().get_keys(user_id)
        configs = AgentConfigService().get_or_default(user_id, project_id)
        run_agent, creator_slot_key = cls.resolve_phase_runner(doc_key)
        slot_config = configs.get(creator_slot_key, {})
        provider, model_name, api_key = resolve_slot_provider_model_and_key(
            keys=keys,
            slot_config=slot_config,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )
        phase_key = doc_key if doc_key != "brief" else "discovery"
        resolved_language = (
            (project_language or "es") if doc_key in DOCUMENT_PHASES else "es"
        )
        return PreparedPhaseGeneration(
            doc_key=doc_key,
            phase_key=phase_key,
            run_agent=run_agent,
            provider=provider,
            model_name=model_name,
            api_key=api_key,
            keys=keys,
            configs=configs,
            content_language=resolved_language,
        )

    @classmethod
    def build_execution_context(
        cls,
        *,
        prepared: PreparedPhaseGeneration,
        project_id: str,
        user_id: str,
        access_token: str,
        spec_id: str | None,
        evaluation_listener: Any,
        status_listener: Any,
        cancelled: Any,
    ) -> PhaseExecutionContext:
        reviewer_slot_config = prepared.configs.get(f"{prepared.phase_key}.reviewer", {})
        configured_rev_provider = (reviewer_slot_config.get("provider") or "").strip()
        if configured_rev_provider and prepared.keys.get(configured_rev_provider):
            rev_provider = configured_rev_provider
            rev_model = reviewer_slot_config.get("model") or prepared.model_name
            rev_api_key = prepared.keys[configured_rev_provider]
        else:
            rev_provider = prepared.provider
            rev_model = prepared.model_name
            rev_api_key = prepared.api_key

        return PhaseExecutionContext(
            project_id=project_id,
            user_id=user_id,
            access_token=access_token,
            api_key=prepared.api_key,
            provider=prepared.provider,
            model_name=prepared.model_name,
            custom_template=None,
            evaluation_listener=evaluation_listener,
            status_listener=status_listener,
            spec_id=spec_id,
            cancelled=cancelled,
            deadline=time.monotonic() + DESIGN_TIMEOUT_SECONDS,
            reviewer_provider=rev_provider,
            reviewer_model=rev_model,
            reviewer_api_key=rev_api_key,
            reviewer_rubric=DEFAULT_RUBRICS.get(prepared.phase_key),
            max_iterations=3,
            content_language=prepared.content_language,
        )

    @classmethod
    def resolve_chat_credentials(
        cls,
        *,
        user_id: str,
        project_id: str,
        phase_or_document_key: str,
        requested_provider: str | None,
        requested_model: str | None,
    ) -> tuple[str, str, str]:
        keys = ApiKeysService().get_keys(user_id)
        configs = AgentConfigService().get_or_default(user_id, project_id)
        slot_prefix = to_agent_slot_stage_key(phase_or_document_key)
        chat_slot = configs.get("chat", {})
        creator_slot = configs.get(f"{slot_prefix}.creator", {})
        slot_config = (
            chat_slot
            if chat_slot.get("provider") and chat_slot.get("model")
            else creator_slot
        )
        return resolve_slot_provider_model_and_key(
            keys=keys,
            slot_config=slot_config,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )

    @classmethod
    def execute_sync_chat(
        cls,
        *,
        project_id: str,
        user_id: str,
        phase_or_document_key: str,
        message: str,
        spec_id: str | None = None,
        current_content: str | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
    ) -> dict[str, Any]:
        provider, model_name, api_key = cls.resolve_chat_credentials(
            user_id=user_id,
            project_id=project_id,
            phase_or_document_key=phase_or_document_key,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )

        save_chat_message_to_db(
            user_id=user_id,
            project_id=project_id,
            doc_key=phase_or_document_key,
            spec_id=spec_id,
            role="user",
            agent_name=None,
            message_text=message,
        )

        chat_runner, accepts_spec_id = cls.resolve_chat_runner(phase_or_document_key)
        runner_kwargs: dict[str, Any] = {
            "project_id": project_id,
            "user_id": user_id,
            "api_key": api_key,
            "provider": provider,
            "model_name": model_name,
            "message": message,
            "current_content": current_content,
        }
        if accepts_spec_id:
            runner_kwargs["spec_id"] = spec_id

        chat_result = chat_runner(**runner_kwargs)

        raw_proposal = chat_result.get("proposal")
        proposal_data = (
            raw_proposal
            if chat_result.get("has_proposal") and isinstance(raw_proposal, dict)
            else None
        )
        if proposal_data is not None:
            proposal_data["status"] = "pending"
            if chat_result.get("downstream_impacts"):
                proposal_data["downstream_impacts"] = chat_result.get("downstream_impacts")
        elif chat_result.get("has_proposal") and not isinstance(raw_proposal, dict):
            chat_result["has_proposal"] = False
            chat_result["proposal"] = None

        if not proposal_data and chat_result.get("architecture_alert"):
            proposal_data = {"architecture_alert": chat_result.get("architecture_alert")}

        saved_msg = save_chat_message_to_db(
            user_id=user_id,
            project_id=project_id,
            doc_key=phase_or_document_key,
            spec_id=spec_id,
            role="agent",
            agent_name=f"Asistente de {phase_or_document_key.capitalize()}",
            message_text=chat_result.get("reply_text", ""),
            proposal_json=proposal_data,
        )

        if saved_msg and chat_result.get("has_proposal") and isinstance(chat_result.get("proposal"), dict):
            msg_id = str(saved_msg.get("id"))
            chat_result["proposal"]["id"] = msg_id
            chat_result["proposal"]["message_id"] = msg_id
            chat_result["proposal"]["status"] = "pending"

        return chat_result

    @classmethod
    def prepare_stream_chat(
        cls,
        *,
        project_id: str,
        user_id: str,
        phase_or_document_key: str,
        message: str,
        spec_id: str | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
    ) -> tuple[str, str, str]:
        provider, model_name, api_key = cls.resolve_chat_credentials(
            user_id=user_id,
            project_id=project_id,
            phase_or_document_key=phase_or_document_key,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )
        save_chat_message_to_db(
            user_id=user_id,
            project_id=project_id,
            doc_key=phase_or_document_key,
            spec_id=spec_id,
            role="user",
            agent_name=None,
            message_text=message,
        )
        return provider, model_name, api_key

    @classmethod
    def stream_chat_events(
        cls,
        *,
        doc_key: str,
        project_id: str,
        user_id: str,
        api_key: str,
        provider: str,
        model_name: str,
        message: str,
        current_content: str | None,
        spec_id: str | None,
    ) -> AsyncIterator[dict[str, Any]]:
        return stream_chat_agent(
            doc_key=doc_key,
            project_id=project_id,
            user_id=user_id,
            api_key=api_key,
            provider=provider,
            model_name=model_name,
            message=message,
            current_content=current_content,
            spec_id=spec_id,
        )

    @classmethod
    def get_chat_history(
        cls,
        *,
        project_id: str,
        doc_key: str,
        spec_id: str | None,
    ) -> list[dict[str, Any]]:
        return get_chat_history_from_db(
            project_id=project_id,
            doc_key=doc_key,
            spec_id=spec_id,
        )

    @classmethod
    def update_proposal_status(
        cls,
        *,
        message_id: str,
        status: str,
        user_id: str,
        project_id: str | None,
    ) -> dict[str, Any]:
        try:
            updated = update_chat_message_proposal_status(
                message_id=message_id,
                status=status,
                user_id=user_id,
                project_id=project_id,
            )
        except ProposalStatusConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if not updated:
            raise HTTPException(status_code=404, detail="Message not found or update failed")
        return updated

    @classmethod
    def get_configs_with_rubrics(cls, user_id: str, project_id: str | None) -> dict[str, Any]:
        configs = AgentConfigService().get_or_default(user_id, project_id)
        return {**configs, "_rubrics": dict(DEFAULT_RUBRICS)}

    @classmethod
    def save_config(
        cls,
        *,
        user_id: str,
        slot_key: str,
        provider: str,
        model: str,
        project_id: str | None,
    ) -> dict[str, Any]:
        return AgentConfigService().save(
            user_id,
            slot_key,
            provider,
            model,
            project_id=project_id,
        )
