import logging

from app.modules.agents.common.content_sanitizers import (
    extract_design_payloads,
    extract_response_text,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    evaluate_design_artifacts,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    read_overview_document,
    read_phase_document,
    read_requirements_document,
    read_spec_info,
    save_phase_document,
)
from app.modules.agents.common.phase_messages import DesignPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.design_prompts import build_design_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING, fetch_accumulated_project_context

logger = logging.getLogger(__name__)


def run_design_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=DesignPhaseMessages.STAGE, agent_role=DesignPhaseMessages.ROLE)

    report_progress(context.status_listener, DesignPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    requirements_text = read_requirements_document(context.access_token, context.project_id, context.spec_id) or "" if context.spec_id else ""
    overview_text = read_overview_document(context.access_token, context.project_id, context.spec_id) or "" if context.spec_id else ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING

    if not requirements_text.strip():
        raise ValueError(DesignPhaseMessages.MISSING_REQUIREMENTS_ERROR)

    accumulated_context = ""
    try:
        accumulated_context = fetch_accumulated_project_context(None, context.project_id, current_spec_id=context.spec_id)
    except Exception as error:
        logger.error("[run_design_agent] Pre-fetch context error: %s", error)

    report_progress(context.status_listener, DesignPhaseMessages.drafting(spec_metadata.name))
    prompt_messages = build_design_prompt_messages(
        spec_metadata, overview_text, requirements_text, accumulated_context, steering_text, context.custom_template
    )

    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        raw_design_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(DesignPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

    design_files, design_classes = extract_design_payloads(raw_design_text)
    if not design_classes and not design_files:
        raise RuntimeError(DesignPhaseMessages.INVALID_ARTIFACTS_ERROR)

    report_progress(context.status_listener, DesignPhaseMessages.SAVING_ARTIFACTS)
    if design_files and len(design_files) > 20:
        save_phase_document(context.access_token, context.project_id, "design_files", design_files, context.spec_id)
    if design_classes and len(design_classes) > 50:
        save_phase_document(context.access_token, context.project_id, "design", design_classes, context.spec_id)

    design_evaluation = evaluate_design_artifacts(design_classes, design_files)
    report_evaluation(context.evaluation_listener, design_evaluation)
    report_progress(context.status_listener, DesignPhaseMessages.COMPLETED)

    evaluations = [serialize_evaluation(design_evaluation)] if design_evaluation else []
    return {
        "content": design_classes,
        "design_files": design_files,
        "evaluations": evaluations,
    }
