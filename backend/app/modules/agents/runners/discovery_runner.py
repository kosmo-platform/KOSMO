import logging

from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    sanitize_brief_text,
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    evaluate_brief_structure,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import read_project_info, save_phase_document
from app.modules.agents.common.phase_messages import DiscoveryPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.discovery_prompts import build_discovery_prompt_messages

logger = logging.getLogger(__name__)


def run_discovery_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=DiscoveryPhaseMessages.STAGE, agent_role=DiscoveryPhaseMessages.ROLE)

    report_progress(context.status_listener, DiscoveryPhaseMessages.LOADING_PROJECT_CONTEXT)
    project_metadata = read_project_info(context.access_token, context.project_id)

    report_progress(context.status_listener, DiscoveryPhaseMessages.drafting(project_metadata.name))
    prompt_messages = build_discovery_prompt_messages(project_metadata, context.custom_template)

    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        raw_brief_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(DiscoveryPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

    sanitized_brief_content = sanitize_brief_text(strip_markdown_code_fences(raw_brief_text)) or ""
    validate_minimum_length(sanitized_brief_content, 50, DiscoveryPhaseMessages.empty_response_error(context.provider, context.model_name))

    report_progress(context.status_listener, DiscoveryPhaseMessages.SAVING_BRIEF)
    save_phase_document(context.access_token, context.project_id, "brief", sanitized_brief_content)

    brief_evaluation = evaluate_brief_structure(sanitized_brief_content)
    report_evaluation(context.evaluation_listener, brief_evaluation)
    report_progress(context.status_listener, DiscoveryPhaseMessages.COMPLETED)

    return {
        "content": sanitized_brief_content,
        "evaluations": [serialize_evaluation(brief_evaluation)],
    }
