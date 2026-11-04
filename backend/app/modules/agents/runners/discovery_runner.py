import logging

from app.modules.agents.common.content_sanitizers import (
    sanitize_brief_text,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_progress
from app.modules.agents.common.persistence_helpers import read_project_info, save_phase_document
from app.modules.agents.common.phase_graph import execute_phase_creator_reviewer_graph
from app.modules.agents.common.phase_messages import DiscoveryPhaseMessages
from app.modules.agents.prompts.discovery_prompts import build_discovery_prompt_messages

logger = logging.getLogger(__name__)


def run_discovery_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)

    report_progress(context.status_listener, DiscoveryPhaseMessages.LOADING_PROJECT_CONTEXT)
    project_metadata = read_project_info(context.access_token, context.project_id)

    prompt_messages = build_discovery_prompt_messages(project_metadata, context.custom_template, content_language=context.content_language)

    graph_result = execute_phase_creator_reviewer_graph(
        context=context,
        stage="discovery",
        base_messages=prompt_messages,
        creator_prompt=context.custom_template,
        reviewer_rubric=context.reviewer_rubric,
        creator_model=chat_model,
        sanitizer_func=sanitize_brief_text,
        min_content_length=50,
    )

    sanitized_brief_content = graph_result["content"]
    validate_minimum_length(
        sanitized_brief_content,
        50,
        DiscoveryPhaseMessages.empty_response_error(context.provider, context.model_name),
    )

    report_progress(context.status_listener, DiscoveryPhaseMessages.SAVING_BRIEF)
    save_phase_document(context.access_token, context.project_id, "brief", sanitized_brief_content)

    report_progress(context.status_listener, DiscoveryPhaseMessages.COMPLETED)

    return {
        "content": sanitized_brief_content,
        "evaluations": graph_result.get("evaluations", []),
    }
