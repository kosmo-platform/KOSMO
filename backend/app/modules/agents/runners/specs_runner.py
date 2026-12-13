import logging

from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    is_model_output_truncated,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    build_specs_verification_summary,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    parse_specs_json,
    read_roadmap_document,
    read_specs_list,
    sync_specs_to_db,
)
from app.modules.agents.common.phase_messages import SpecsPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.specs_prompts import build_specs_prompt_messages

logger = logging.getLogger(__name__)


def run_specs_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=SpecsPhaseMessages.STAGE, agent_role=SpecsPhaseMessages.ROLE)

    report_progress(context.status_listener, SpecsPhaseMessages.LOADING_ROADMAP)
    roadmap_content = read_roadmap_document(context.access_token, context.project_id) or ""

    if not roadmap_content.strip():
        raise ValueError(SpecsPhaseMessages.MISSING_ROADMAP_ERROR)

    report_progress(context.status_listener, SpecsPhaseMessages.DECOMPOSING_SPECS)
    prompt_messages = build_specs_prompt_messages(roadmap_content, context.custom_template, content_language=context.content_language)

    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        truncated, _ = is_model_output_truncated(model_response)
        if truncated:
            raise RuntimeError("La respuesta del modelo se truncó; no se modificaron las specs existentes.")
        raw_specs_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(SpecsPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(
            normalize_llm_error(error, provider=context.provider, model_name=context.model_name)
        ) from error

    parsed_specs = parse_specs_json(raw_specs_text)
    if not parsed_specs:
        raise RuntimeError(SpecsPhaseMessages.EMPTY_SPECS_ERROR)

    report_progress(context.status_listener, SpecsPhaseMessages.PERSISTING_SPECS)
    sync_specs_to_db(context.project_id, parsed_specs)

    persisted_specs = read_specs_list(context.access_token, context.project_id)
    specs_evaluation = build_specs_verification_summary()
    report_evaluation(context.evaluation_listener, specs_evaluation)
    report_progress(context.status_listener, SpecsPhaseMessages.COMPLETED)

    evaluations = [serialize_evaluation(specs_evaluation)] if specs_evaluation else []
    return {
        "content": persisted_specs,
        "specs": persisted_specs,
        "evaluations": evaluations,
    }
