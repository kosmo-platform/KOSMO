import logging

from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    evaluate_overview_structure,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    read_phase_document,
    read_roadmap_document,
    read_spec_info,
    read_upstream_requirements,
    save_phase_document,
)
from app.modules.agents.common.phase_messages import OverviewPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.overview_prompts import build_overview_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING

logger = logging.getLogger(__name__)


def run_overview_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=OverviewPhaseMessages.STAGE, agent_role=OverviewPhaseMessages.ROLE)

    report_progress(context.status_listener, OverviewPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    roadmap_text = read_roadmap_document(context.access_token, context.project_id) or ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING
    upstream_requirements = read_upstream_requirements(context.project_id, context.spec_id)

    if not roadmap_text.strip():
        raise ValueError(OverviewPhaseMessages.MISSING_ROADMAP_ERROR)

    report_progress(context.status_listener, OverviewPhaseMessages.drafting(spec_metadata.name))
    prompt_messages = build_overview_prompt_messages(
        spec_metadata, roadmap_text, upstream_requirements, steering_text, context.custom_template
    )

    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        raw_overview_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(OverviewPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

    sanitized_overview_content = strip_markdown_code_fences(raw_overview_text)
    validate_minimum_length(sanitized_overview_content, 50, OverviewPhaseMessages.empty_response_error(context.provider, context.model_name))

    report_progress(context.status_listener, OverviewPhaseMessages.SAVING_OVERVIEW)
    save_phase_document(context.access_token, context.project_id, "overview", sanitized_overview_content, context.spec_id)

    overview_evaluation = evaluate_overview_structure(sanitized_overview_content)
    report_evaluation(context.evaluation_listener, overview_evaluation)
    report_progress(context.status_listener, OverviewPhaseMessages.COMPLETED)

    return {
        "content": sanitized_overview_content,
        "evaluations": [serialize_evaluation(overview_evaluation)],
    }
