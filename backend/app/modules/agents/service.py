from collections.abc import Callable
from typing import Any

from app.modules.agents.chat.chat_helpers import (
    _get_conversation_history_messages,
    _load_design_chat_system,
    _load_discovery_chat_system,
    _load_overview_chat_system,
    _load_requirements_chat_system,
    _load_roadmap_chat_system,
    _load_specs_chat_system,
    _log_chat_token_usage,
    parse_llm_json,
)
from app.modules.agents.chat.chat_persistence import (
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
from app.modules.agents.common.content_sanitizers import (
    _clean_markdown_fences,
    _extract_design_artifacts,
    extract_design_payloads,
    sanitize_brief_content,
    sanitize_brief_text,
    sanitize_roadmap_content,
    sanitize_roadmap_text,
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    _eval_brief_mechanically,
    _eval_design_mechanically,
    _eval_overview_mechanically,
    _eval_requirements_mechanically,
    _eval_roadmap_mechanically,
    _eval_specs_mechanically,
    _eval_tasks_mechanically,
    _serialize_evaluation,
    evaluate_brief_structure,
    evaluate_design_artifacts,
    evaluate_overview_structure,
    evaluate_requirements_structure,
    evaluate_roadmap_structure,
    evaluate_specs_structure,
    evaluate_tasks_structure,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import _resolve_model, get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    ProjectMetadata,
    SpecMetadata,
    _bg_save_brief,
    _bg_save_document,
    _bg_save_roadmap,
    _read_brief_from_db,
    _read_design_from_db,
    _read_overview_from_db,
    _read_project_info_from_db,
    _read_requirements_from_db,
    _read_roadmap_from_db,
    _read_spec_info_from_db,
    _read_specs_from_db,
    _read_upstream_requirements_from_db,
    _sync_specs_to_db,
    parse_specs_json,
    read_brief_document,
    read_design_document,
    read_overview_document,
    read_phase_document,
    read_project_info,
    read_requirements_document,
    read_roadmap_document,
    read_spec_info,
    read_specs_list,
    read_upstream_requirements,
    save_phase_document,
    sync_specs_to_db,
)
from app.modules.agents.common.phase_messages import (
    DesignPhaseMessages,
    DiscoveryPhaseMessages,
    OverviewPhaseMessages,
    RequirementsPhaseMessages,
    RoadmapPhaseMessages,
    SpecsPhaseMessages,
    TasksPhaseMessages,
)
from app.modules.agents.design_generation import (
    DESIGN_TIMEOUT_SECONDS,
    check_generation_active,
    save_design_artifacts,
    stream_design_output,
    validate_design_artifacts,
)
from app.modules.agents.runners.design_runner import run_design_agent as _raw_run_design_agent
from app.modules.agents.runners.discovery_runner import (
    run_discovery_agent as _raw_run_discovery_agent,
)
from app.modules.agents.runners.overview_runner import run_overview_agent as _raw_run_overview_agent
from app.modules.agents.runners.requirements_runner import (
    run_requirements_agent as _raw_run_requirements_agent,
)
from app.modules.agents.runners.roadmap_runner import run_roadmap_agent as _raw_run_roadmap_agent
from app.modules.agents.runners.specs_runner import run_specs_agent as _raw_run_specs_agent
from app.modules.agents.runners.tasks_runner import run_tasks_agent as _raw_run_tasks_agent
from app.modules.agents.tools import (
    DEFAULT_STEERING,
    _read_document,
    _save_document,
    fetch_accumulated_project_context,
)


def _create_compatible_runner(raw_runner: Callable[[PhaseExecutionContext], dict]) -> Callable[..., dict]:
    def compatible_runner(context_or_project_id: Any = None, *args, **kwargs) -> dict:
        if isinstance(context_or_project_id, PhaseExecutionContext):
            return raw_runner(context_or_project_id)
        if context_or_project_id is not None:
            context = PhaseExecutionContext.create_or_resolve(context_or_project_id, *args, **kwargs)
        else:
            context = PhaseExecutionContext.create_or_resolve(*args, **kwargs)
        return raw_runner(context)

    compatible_runner.__name__ = raw_runner.__name__
    compatible_runner.__doc__ = raw_runner.__doc__
    return compatible_runner


run_discovery_agent = _create_compatible_runner(_raw_run_discovery_agent)
run_roadmap_agent = _create_compatible_runner(_raw_run_roadmap_agent)
run_specs_agent = _create_compatible_runner(_raw_run_specs_agent)
run_overview_agent = _create_compatible_runner(_raw_run_overview_agent)
run_requirements_agent = _create_compatible_runner(_raw_run_requirements_agent)
run_design_agent = _create_compatible_runner(_raw_run_design_agent)
run_tasks_agent = _create_compatible_runner(_raw_run_tasks_agent)

__all__ = [
    "DEFAULT_STEERING",
    "DESIGN_TIMEOUT_SECONDS",
    "DesignPhaseMessages",
    "DiscoveryPhaseMessages",
    "OverviewPhaseMessages",
    "PhaseExecutionContext",
    "ProjectMetadata",
    "RequirementsPhaseMessages",
    "RoadmapPhaseMessages",
    "SpecMetadata",
    "SpecsPhaseMessages",
    "TasksPhaseMessages",
    "_bg_save_brief",
    "_bg_save_document",
    "_bg_save_roadmap",
    "_clean_markdown_fences",
    "_eval_brief_mechanically",
    "_eval_design_mechanically",
    "_eval_overview_mechanically",
    "_eval_requirements_mechanically",
    "_eval_roadmap_mechanically",
    "_eval_specs_mechanically",
    "_eval_tasks_mechanically",
    "_extract_design_artifacts",
    "_get_conversation_history_messages",
    "_load_design_chat_system",
    "_load_discovery_chat_system",
    "_load_overview_chat_system",
    "_load_requirements_chat_system",
    "_load_roadmap_chat_system",
    "_load_specs_chat_system",
    "_log_chat_token_usage",
    "_read_brief_from_db",
    "_read_design_from_db",
    "_read_document",
    "_read_overview_from_db",
    "_read_project_info_from_db",
    "_read_requirements_from_db",
    "_read_roadmap_from_db",
    "_read_spec_info_from_db",
    "_read_specs_from_db",
    "_read_upstream_requirements_from_db",
    "_resolve_model",
    "_save_document",
    "_serialize_evaluation",
    "_sync_specs_to_db",
    "check_generation_active",
    "create_phase_token_tracker",
    "evaluate_brief_structure",
    "evaluate_design_artifacts",
    "evaluate_overview_structure",
    "evaluate_requirements_structure",
    "evaluate_roadmap_structure",
    "evaluate_specs_structure",
    "evaluate_tasks_structure",
    "extract_design_payloads",
    "fetch_accumulated_project_context",
    "get_chat_history_from_db",
    "get_chat_model",
    "parse_llm_json",
    "parse_specs_json",
    "read_brief_document",
    "read_design_document",
    "read_overview_document",
    "read_phase_document",
    "read_project_info",
    "read_requirements_document",
    "read_roadmap_document",
    "read_spec_info",
    "read_specs_list",
    "read_upstream_requirements",
    "report_evaluation",
    "report_progress",
    "run_design_agent",
    "run_design_chat_agent",
    "run_discovery_agent",
    "run_discovery_chat_agent",
    "run_overview_agent",
    "run_overview_chat_agent",
    "run_requirements_agent",
    "run_requirements_chat_agent",
    "run_roadmap_agent",
    "run_roadmap_chat_agent",
    "run_specs_agent",
    "run_specs_chat_agent",
    "run_tasks_agent",
    "sanitize_brief_content",
    "sanitize_brief_text",
    "sanitize_roadmap_content",
    "sanitize_roadmap_text",
    "save_chat_message_to_db",
    "save_design_artifacts",
    "save_phase_document",
    "serialize_evaluation",
    "stream_chat_agent",
    "stream_design_output",
    "strip_markdown_code_fences",
    "sync_specs_to_db",
    "update_chat_message_proposal_status",
    "validate_design_artifacts",
    "validate_minimum_length",
]
