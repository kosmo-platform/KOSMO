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
    evaluate_tasks_structure,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import (
    read_design_document,
    read_overview_document,
    read_phase_document,
    read_requirements_document,
    read_spec_info,
    save_phase_document,
)
from app.modules.agents.common.phase_messages import TasksPhaseMessages
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.tasks_prompts import build_tasks_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING

logger = logging.getLogger(__name__)


def run_tasks_agent(context: PhaseExecutionContext) -> dict:
    chat_model = get_chat_model(context.provider, context.model_name, context.api_key)
    token_tracker = create_phase_token_tracker(context, stage=TasksPhaseMessages.STAGE, agent_role=TasksPhaseMessages.ROLE)

    report_progress(context.status_listener, TasksPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    design_content = read_design_document(context.access_token, context.project_id, context.spec_id)
    design_files = read_phase_document(context.access_token, context.project_id, "design_files", context.spec_id)
    requirements_text = read_requirements_document(context.access_token, context.project_id, context.spec_id) or "" if context.spec_id else ""
    overview_text = read_overview_document(context.access_token, context.project_id, context.spec_id) or "" if context.spec_id else ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING

    if not design_content and not design_files:
        raise ValueError(TasksPhaseMessages.MISSING_DESIGN_ERROR)

    report_progress(context.status_listener, TasksPhaseMessages.drafting(spec_metadata.name))
    prompt_messages = build_tasks_prompt_messages(
        spec_metadata,
        overview_text,
        requirements_text,
        design_files or "",
        design_content or "",
        steering_text,
        context.custom_template,
    )

    try:
        model_response = chat_model.invoke(prompt_messages, config={"callbacks": [token_tracker]})
        raw_tasks_text = extract_response_text(model_response)
    except Exception as error:
        logger.error(TasksPhaseMessages.LLM_INVOCATION_ERROR, error)
        raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

    sanitized_tasks_content = strip_markdown_code_fences(raw_tasks_text)
    validate_minimum_length(sanitized_tasks_content, 50, TasksPhaseMessages.empty_response_error(context.provider, context.model_name))

    report_progress(context.status_listener, TasksPhaseMessages.SAVING_TASKS)
    save_phase_document(context.access_token, context.project_id, "tasks", sanitized_tasks_content, context.spec_id)

    tasks_evaluation = evaluate_tasks_structure(sanitized_tasks_content)
    report_evaluation(context.evaluation_listener, tasks_evaluation)
    report_progress(context.status_listener, TasksPhaseMessages.COMPLETED)

    evaluations = [serialize_evaluation(tasks_evaluation)] if tasks_evaluation else []
    return {
        "content": sanitized_tasks_content,
        "evaluations": evaluations,
    }
