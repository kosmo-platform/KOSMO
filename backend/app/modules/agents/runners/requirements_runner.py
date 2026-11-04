import logging

from app.modules.agents.common.content_sanitizers import (
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.notification_helpers import report_progress
from app.modules.agents.common.persistence_helpers import (
    read_overview_document,
    read_phase_document,
    read_spec_info,
    read_upstream_requirements,
    save_phase_document,
)
from app.modules.agents.common.phase_graph import execute_phase_creator_reviewer_graph
from app.modules.agents.common.phase_messages import RequirementsPhaseMessages
from app.modules.agents.prompts.requirements_prompts import build_requirements_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING

logger = logging.getLogger(__name__)


def run_requirements_agent(context: PhaseExecutionContext) -> dict:
    report_progress(context.status_listener, RequirementsPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    overview_text = read_overview_document(context.access_token, context.project_id, context.spec_id) or "" if context.spec_id else ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING
    upstream_requirements = read_upstream_requirements(context.project_id, context.spec_id)

    if not overview_text.strip():
        raise ValueError(RequirementsPhaseMessages.MISSING_OVERVIEW_ERROR)

    prompt_messages = build_requirements_prompt_messages(
        spec_metadata, overview_text, upstream_requirements, steering_text, context.custom_template, content_language=context.content_language
    )

    graph_result = execute_phase_creator_reviewer_graph(
        context=context,
        stage="requirements",
        base_messages=prompt_messages,
        creator_prompt=context.custom_template,
        reviewer_rubric=context.reviewer_rubric,
        sanitizer_func=strip_markdown_code_fences,
        min_content_length=50,
    )

    sanitized_requirements_content = graph_result["content"]
    validate_minimum_length(
        sanitized_requirements_content,
        50,
        RequirementsPhaseMessages.empty_response_error(context.provider, context.model_name),
    )

    report_progress(context.status_listener, RequirementsPhaseMessages.SAVING_REQUIREMENTS)
    save_phase_document(context.access_token, context.project_id, "requirements", sanitized_requirements_content, context.spec_id)

    report_progress(context.status_listener, RequirementsPhaseMessages.COMPLETED)

    return {
        "content": sanitized_requirements_content,
        "evaluations": graph_result.get("evaluations", []),
    }
