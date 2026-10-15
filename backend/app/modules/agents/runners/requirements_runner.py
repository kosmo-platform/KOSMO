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
    evaluate_requirements_structure,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    read_overview_document,
    read_phase_document,
    read_spec_info,
    read_upstream_requirements,
    save_phase_document,
)
from app.modules.agents.common.phase_messages import RequirementsPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.requirements_prompts import build_requirements_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING

logger = logging.getLogger(__name__)


def run_requirements_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=RequirementsPhaseMessages.STAGE, agent_role=RequirementsPhaseMessages.ROLE)

    report_progress(context.status_listener, RequirementsPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    overview_text = read_overview_document(context.access_token, context.project_id, context.spec_id) or "" if context.spec_id else ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING
    upstream_requirements = read_upstream_requirements(context.project_id, context.spec_id)

    if not overview_text.strip():
        raise ValueError(RequirementsPhaseMessages.MISSING_OVERVIEW_ERROR)

    report_progress(context.status_listener, RequirementsPhaseMessages.drafting(spec_metadata.name))
    prompt_messages = build_requirements_prompt_messages(
        spec_metadata, overview_text, upstream_requirements, steering_text, context.custom_template
    )

    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        raw_requirements_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(RequirementsPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

    sanitized_requirements_content = strip_markdown_code_fences(raw_requirements_text)
    validate_minimum_length(sanitized_requirements_content, 50, RequirementsPhaseMessages.empty_response_error(context.provider, context.model_name))

    report_progress(context.status_listener, RequirementsPhaseMessages.SAVING_REQUIREMENTS)
    save_phase_document(context.access_token, context.project_id, "requirements", sanitized_requirements_content, context.spec_id)

    requirements_evaluation = evaluate_requirements_structure(sanitized_requirements_content)
    report_evaluation(context.evaluation_listener, requirements_evaluation)
    report_progress(context.status_listener, RequirementsPhaseMessages.COMPLETED)

    evaluations = [serialize_evaluation(requirements_evaluation)] if requirements_evaluation else []
    return {
        "content": sanitized_requirements_content,
        "evaluations": evaluations,
    }
