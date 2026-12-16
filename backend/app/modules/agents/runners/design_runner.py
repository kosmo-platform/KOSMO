import asyncio
import logging
import threading
import time

from app.modules.agents.common.content_sanitizers import (
    _extract_design_artifacts,
    extract_response_text,
)
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.fast_path_evaluators import (
    build_design_verification_summary,
    serialize_evaluation,
)
from app.modules.agents.common.model_factory import get_chat_model as _resolve_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.common.persistence_helpers import read_spec_info as _read_spec_info_from_db
from app.modules.agents.common.phase_messages import DesignPhaseMessages
from app.modules.agents.design_generation import (
    DESIGN_TIMEOUT_SECONDS,
    check_generation_active,
    save_design_artifacts,
    stream_design_output,
    validate_design_artifacts,
)
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error
from app.modules.agents.prompts.design_prompts import build_design_prompt_messages
from app.modules.agents.tools import (
    DEFAULT_STEERING,
    _read_document,
    fetch_accumulated_project_context,
)

logger = logging.getLogger(__name__)


def run_design_agent(context: PhaseExecutionContext) -> dict:
    cancelled = context.cancelled or threading.Event()
    deadline = context.deadline or (time.monotonic() + DESIGN_TIMEOUT_SECONDS)

    resolved_model = _resolve_model(context.provider, context.model_name, context.api_key, timeout=60, max_retries=2)
    token_tracker = create_phase_token_tracker(context, stage=DesignPhaseMessages.STAGE, agent_role=DesignPhaseMessages.ROLE)

    report_progress(context.status_listener, "Paso 1: Pre-cargando contexto de arquitectura, Steering y spec...")
    spec_info: dict = {}
    reqs_text = ""
    overview_text = ""
    steering_text = DEFAULT_STEERING
    accumulated_context = ""

    try:
        if context.spec_id:
            spec_info = _read_spec_info_from_db(context.project_id, context.spec_id) or {}
            reqs_text = _read_document(context.project_id, "requirements", context.spec_id) or ""
            overview_text = _read_document(context.project_id, "overview", context.spec_id) or ""

        st_val = _read_document(context.project_id, "steering", None)
        if st_val:
            steering_text = st_val

        accumulated_context = fetch_accumulated_project_context(
            context.project_id, current_spec_id=context.spec_id
        )
    except Exception as e:
        logger.error("[run_design_agent] Pre-fetch context error: %s", e)

    spec_name = spec_info.get("name", "") if isinstance(spec_info, dict) else getattr(spec_info, "name", "")
    report_progress(context.status_listener, f"Paso 2: Diseñando Árbol de Directorios y Diagrama de Clases para '{spec_name or 'Módulo'}'...")

    prompt_messages = build_design_prompt_messages(
        spec_info if isinstance(spec_info, dict) else {"name": spec_name},
        overview_text,
        reqs_text,
        accumulated_context,
        steering_text,
        context.custom_template,
    )

    try:
        check_generation_active(cancelled, deadline)
        status_fn = (lambda msg: report_progress(context.status_listener, msg)) if context.status_listener else None
        model_response = asyncio.run(stream_design_output(
            resolved_model, prompt_messages, [token_tracker], cancelled, deadline, status_fn,
        ))
        check_generation_active(cancelled, deadline)
        raw_content = extract_response_text(model_response)
    except (TimeoutError, RuntimeError):
        raise
    except Exception as e:
        logger.error(DesignPhaseMessages.LLM_INVOCATION_ERROR, e)
        raise LLMProviderError(
            normalize_llm_error(e, provider=context.provider, model_name=context.model_name)
        ) from e

    metadata = getattr(model_response, "response_metadata", {})
    if metadata.get("finish_reason") in ("length", "max_tokens") or metadata.get("stop_reason") == "max_tokens":
        raise ValueError("El modelo agotó el límite de salida y devolvió un diseño incompleto. Se conserva el diseño anterior.")

    design_files, design_classes = _extract_design_artifacts(raw_content)
    validate_design_artifacts(design_files, design_classes)
    check_generation_active(cancelled, deadline)

    report_progress(context.status_listener, "Paso 3: Persistiendo artefactos de diseño (Árbol de Directorios y Diagrama de Clases)...")
    save_design_artifacts(context.project_id, context.spec_id, design_files, design_classes)

    design_evaluation = build_design_verification_summary()
    report_evaluation(context.evaluation_listener, design_evaluation)
    report_progress(context.status_listener, "Paso 4: Árbol y diagrama validados y guardados. Diseño de módulo listo.")

    evaluations = [serialize_evaluation(design_evaluation)] if design_evaluation else []
    return {
        "content": design_classes,
        "design_files": design_files,
        "evaluations": evaluations,
    }
