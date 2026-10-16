import logging

from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    sanitize_roadmap_text,
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    evaluate_roadmap_structure,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    read_brief_document,
    read_project_info,
    save_phase_document,
)
from app.modules.agents.common.phase_messages import RoadmapPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.roadmap_prompts import build_roadmap_prompt_messages

logger = logging.getLogger(__name__)


def run_roadmap_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=RoadmapPhaseMessages.STAGE, agent_role=RoadmapPhaseMessages.ROLE)

    report_progress(context.status_listener, RoadmapPhaseMessages.LOADING_BRIEF)
    brief_content = read_brief_document(context.access_token, context.project_id) or ""

    if not brief_content.strip():
        raise ValueError(RoadmapPhaseMessages.MISSING_BRIEF_ERROR)

    project_metadata = read_project_info(context.access_token, context.project_id)
    report_progress(context.status_listener, RoadmapPhaseMessages.DRAFTING_ROADMAP)
    prompt_messages = build_roadmap_prompt_messages(project_metadata, brief_content, context.custom_template)


    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        raw_roadmap_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(RoadmapPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

    sanitized_roadmap_content = sanitize_roadmap_text(strip_markdown_code_fences(raw_roadmap_text)) or ""
    validate_minimum_length(sanitized_roadmap_content, 50, RoadmapPhaseMessages.empty_response_error(context.provider, context.model_name))

    report_progress(context.status_listener, RoadmapPhaseMessages.SAVING_ROADMAP)
    save_phase_document(context.access_token, context.project_id, "roadmap", sanitized_roadmap_content)

    roadmap_evaluation = evaluate_roadmap_structure(sanitized_roadmap_content)
    report_evaluation(context.evaluation_listener, roadmap_evaluation)
    report_progress(context.status_listener, RoadmapPhaseMessages.COMPLETED)

    return {
        "content": sanitized_roadmap_content,
        "evaluations": [serialize_evaluation(roadmap_evaluation)],
    }
