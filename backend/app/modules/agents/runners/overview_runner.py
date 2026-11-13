import logging

from app.modules.agents.common.content_sanitizers import (
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.notification_helpers import report_progress
from app.modules.agents.common.persistence_helpers import (
    read_phase_document,
    read_roadmap_document,
    read_spec_info,
    read_upstream_requirements,
    save_phase_document,
)
from app.modules.agents.common.phase_graph import execute_phase_creator_reviewer_graph
from app.modules.agents.common.phase_messages import OverviewPhaseMessages
from app.modules.agents.prompts.overview_prompts import build_overview_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING

logger = logging.getLogger(__name__)


def run_overview_agent(context: PhaseExecutionContext) -> dict:
    report_progress(context.status_listener, OverviewPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    roadmap_text = read_roadmap_document(context.access_token, context.project_id) or ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING
    upstream_requirements = read_upstream_requirements(context.project_id, context.spec_id)

    if not roadmap_text.strip():
        raise ValueError(OverviewPhaseMessages.MISSING_ROADMAP_ERROR)

    prompt_messages = build_overview_prompt_messages(
        spec_metadata, roadmap_text, upstream_requirements, steering_text, context.custom_template, content_language=context.content_language
    )

    graph_result = execute_phase_creator_reviewer_graph(
        context=context,
        stage="overview",
        base_messages=prompt_messages,
        creator_prompt=context.custom_template,
        reviewer_rubric=context.reviewer_rubric,
        sanitizer_func=strip_markdown_code_fences,
        min_content_length=50,
    )

    sanitized_overview_content = graph_result["content"]
    validate_minimum_length(
        sanitized_overview_content,
        50,
        OverviewPhaseMessages.empty_response_error(context.provider, context.model_name),
    )

    report_progress(context.status_listener, OverviewPhaseMessages.SAVING_OVERVIEW)
    save_phase_document(context.access_token, context.project_id, "overview", sanitized_overview_content, context.spec_id)

    report_progress(context.status_listener, OverviewPhaseMessages.COMPLETED)

    return {
        "content": sanitized_overview_content,
        "evaluations": graph_result.get("evaluations", []),
    }
