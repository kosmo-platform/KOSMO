import logging

from app.modules.agents.common.content_sanitizers import (
    compact_design_classes_for_prompt,
    strip_markdown_code_fences,
    validate_minimum_length,
)
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.notification_helpers import report_progress
from app.modules.agents.common.persistence_helpers import (
    read_design_document,
    read_overview_document,
    read_phase_document,
    read_requirements_document,
    read_spec_info,
    save_phase_document,
)
from app.modules.agents.common.phase_graph import execute_phase_creator_reviewer_graph
from app.modules.agents.common.phase_messages import TasksPhaseMessages
from app.modules.agents.prompts.tasks_prompts import build_tasks_prompt_messages
from app.modules.agents.tools import DEFAULT_STEERING

logger = logging.getLogger(__name__)


def run_tasks_agent(context: PhaseExecutionContext) -> dict:
    report_progress(context.status_listener, TasksPhaseMessages.PREFETCH_CONTEXT)
    spec_metadata = read_spec_info(context.access_token, context.project_id, context.spec_id)
    design_content = read_design_document(context.access_token, context.project_id, context.spec_id)
    design_files = read_phase_document(context.access_token, context.project_id, "design_files", context.spec_id)
    requirements_text = read_requirements_document(context.access_token, context.project_id, context.spec_id) or ""
    overview_text = read_overview_document(context.access_token, context.project_id, context.spec_id) or ""
    steering_text = read_phase_document(context.access_token, context.project_id, "steering") or DEFAULT_STEERING

    if not requirements_text.strip():
        raise ValueError("No se encontraron los requisitos aprobados (formato EARS) necesarios para derivar el plan de tareas técnicas.")

    prompt_messages = build_tasks_prompt_messages(
        spec_info=spec_metadata,
        overview_text=overview_text,
        requirements_text=requirements_text,
        design_files=design_files or "",
        design_classes=compact_design_classes_for_prompt(design_content or ""),
        steering_text=steering_text,
        custom_template=context.custom_template,
    )

    graph_result = execute_phase_creator_reviewer_graph(
        context=context,
        stage="tasks",
        base_messages=prompt_messages,
        creator_prompt=context.custom_template,
        reviewer_rubric=context.reviewer_rubric,
        sanitizer_func=strip_markdown_code_fences,
        min_content_length=50,
    )

    sanitized_tasks_content = graph_result["content"]
    validate_minimum_length(
        sanitized_tasks_content,
        50,
        TasksPhaseMessages.empty_response_error(context.provider, context.model_name),
    )

    report_progress(context.status_listener, TasksPhaseMessages.SAVING_TASKS)
    save_phase_document(context.access_token, context.project_id, "tasks", sanitized_tasks_content, context.spec_id)

    report_progress(context.status_listener, TasksPhaseMessages.COMPLETED)

    return {
        "content": sanitized_tasks_content,
        "evaluations": graph_result.get("evaluations", []),
    }
