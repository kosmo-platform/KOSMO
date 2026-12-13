"""Generic LangGraph orchestrator for KOSMO SDD Creator-Reviewer multi-agent loops with truncation prevention and early exit."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from app.core.json_parsing import parse_repaired_json_object
from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    is_model_output_truncated,
    strip_markdown_code_fences,
)
from app.modules.agents.common.document_language import project_document_model
from app.modules.agents.common.execution_context import (
    PhaseExecutionContext,
    create_phase_token_tracker,
)
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.common.notification_helpers import report_evaluation, report_progress
from app.modules.agents.llm_errors import LLMProviderError, normalize_llm_error

logger = logging.getLogger(__name__)


# ── Schemas de Validación Pydantic (Aduana del Revisor) ──────────────────────


class RubricCriterion(BaseModel):
    name: str = Field(description="Nombre o descripción del criterio evaluado")
    passed: bool = Field(description="True si la especificación cumple el criterio, False si incumple")
    gap: str | None = Field(default=None, description="Explicación concisa del problema si no cumplió")


class RubricReviewResult(BaseModel):
    status: Literal["satisfied", "needs_revision"] = Field(
        description="Estado global: 'satisfied' si pasa todos los criterios esenciales, 'needs_revision' si requiere correcciones"
    )
    score: int = Field(default=100, ge=0, le=100, description="Puntaje global asignado de 0 a 100")
    explanation: str = Field(description="Resumen ejecutivo del veredicto para el usuario")
    criteria: list[RubricCriterion] = Field(default_factory=list, description="Lista detallada de criterios evaluados")
    feedback: str = Field(
        default="",
        description="Instrucciones concretas y accionables dirigidas al Creador para subsanar los gaps en la siguiente iteración",
    )


# ── Estado del Grafo (TypedDict para rendimiento en memoria) ──────────────────


class PhaseGraphState(TypedDict):
    stage: str
    base_messages: list[BaseMessage]
    creator_prompt: str
    reviewer_rubric: str
    current_content: str
    iteration: int
    max_iterations: int
    evaluation: dict | None
    evaluations: list[dict]
    feedback: str
    status: str
    error: str | None
    continuation_count: int
    max_continuations: int
    is_truncated: bool


# ── Evaluador de Respaldo por JSON Repair ─────────────────────────────────────


def _parse_reviewer_json(raw_text: str) -> RubricReviewResult | None:
    """Extrae y valida la evaluación estructurada del revisor utilizando json_repair."""
    if not raw_text or not raw_text.strip():
        return None
    try:
        data = parse_repaired_json_object(raw_text)
        if data is not None:
            raw_status = str(data.get("status", "")).lower().strip()
            negative_markers = (
                "unsatisf",
                "not_satisf",
                "not satisf",
                "no_satisf",
                "no satisf",
                "insatisf",
                "need",
                "fail",
                "reject",
                "rechaz",
            )
            is_negative = any(marker in raw_status for marker in negative_markers)
            status: Literal["satisfied", "needs_revision"] = (
                "satisfied"
                if ("satisf" in raw_status and not is_negative)
                or raw_status in {"approved", "aprobado", "ok", "pass", "passed"}
                else "needs_revision"
            )
            default_score = 100 if status == "satisfied" else 60
            raw_score = data.get("score", default_score)
            try:
                if isinstance(raw_score, str) and "/" in raw_score:
                    raw_score = raw_score.split("/", 1)[0].strip()
                score = int(float(raw_score)) if raw_score is not None else default_score
            except (TypeError, ValueError):
                score = default_score
            score = max(0, min(100, score))
            explanation = str(data.get("explanation", "Evaluación completada."))
            feedback = str(data.get("feedback", ""))
            raw_criteria = data.get("criteria", [])
            criteria: list[RubricCriterion] = []
            if isinstance(raw_criteria, list):
                for c in raw_criteria:
                    if isinstance(c, dict):
                        criteria.append(
                            RubricCriterion(
                                name=str(c.get("name", "Criterio")),
                                passed=bool(c.get("passed", status == "satisfied")),
                                gap=str(c.get("gap")) if c.get("gap") else None,
                            )
                        )
            return RubricReviewResult(
                status=status,
                score=score,
                explanation=explanation,
                criteria=criteria,
                feedback=feedback,
            )
    except Exception as exc:
        logger.warning("[PHASE-GRAPH] Falló parseo JSON del revisor: %s", exc)
    return None


# ── Orquestador Principal LangGraph ──────────────────────────────────────────


def execute_phase_creator_reviewer_graph(
    context: PhaseExecutionContext,
    stage: str,
    base_messages: list[BaseMessage],
    creator_prompt: str | None = None,
    reviewer_rubric: str | None = None,
    creator_model: Any = None,
    reviewer_model: Any = None,
    sanitizer_func: Callable[[str], str] | None = None,
    min_content_length: int = 50,
) -> dict:
    """
    Compila y ejecuta un StateGraph cíclico de 3 nodos (Creador <-> Extensor <-> Revisor)
    con prevención determinista de truncamiento y parada temprana (early exit) en LangGraph.
    """
    remaining = (
        max(0.1, context.deadline - time.monotonic())
        if context.deadline is not None
        else 300.0
    )
    if creator_model is None:
        creator_model = get_chat_model(
            context.provider,
            context.model_name,
            context.api_key,
            timeout=remaining,
        )
    rev_provider = context.reviewer_provider or context.provider
    rev_model = context.reviewer_model or context.model_name
    if reviewer_model is None:
        rev_api_key = context.reviewer_api_key or context.api_key
        try:
            reviewer_model = get_chat_model(
                rev_provider,
                rev_model,
                rev_api_key,
                timeout=remaining,
            )
        except Exception:
            reviewer_model = creator_model

    creator_model = project_document_model(creator_model, context.project_id, stage, language=context.content_language)
    reviewer_model = project_document_model(reviewer_model, context.project_id, stage, language=context.content_language)

    from app.modules.agents.config_service import DEFAULT_RUBRICS

    rubric_text = (
        reviewer_rubric
        or context.reviewer_rubric
        or DEFAULT_RUBRICS.get(stage)
        or "Evalúa únicamente que el documento cumpla de forma completa y coherente con la estructura oficial de la fase actual."
    )
    max_iter = max(1, context.max_iterations or 3)

    creator_tracker = create_phase_token_tracker(context, stage=stage, agent_role="Creador")
    reviewer_tracker = create_phase_token_tracker(context, stage=stage, agent_role="Revisor")

    def _check_active() -> None:
        if context.cancelled is not None and context.cancelled.is_set():
            raise TimeoutError("Generación cancelada por el cliente")
        if context.deadline is not None and time.monotonic() >= context.deadline:
            raise TimeoutError("Tiempo máximo de generación superado")

    def generate_draft_node(state: PhaseGraphState) -> dict:
        _check_active()
        iteration = state["iteration"]
        if iteration == 1:
            report_progress(
                context.status_listener,
                f"Agente Creador: Redactando propuesta inicial de {stage}...",
            )
            messages = list(state["base_messages"])
        else:
            report_progress(
                context.status_listener,
                f"Agente Creador (Iteración {iteration}): Subsanando observaciones del Revisor...",
            )
            feedback_prompt = (
                f"## OBSERVACIONES DEL AGENTE REVISOR EN LA ITERACIÓN ANTERIOR\n"
                f"{state['feedback']}\n\n"
                f"Por favor, corrige y genera el documento completo nuevamente en base a tu borrador anterior, "
                f"subsanando estrictamente los puntos señalados y preservando lo que estaba correcto."
            )
            messages = [
                *state["base_messages"],
                AIMessage(content=state["current_content"]),
                HumanMessage(content=feedback_prompt),
            ]

        try:
            model_response = creator_model.invoke(messages, config={"callbacks": [creator_tracker]})
            raw_text = extract_response_text(model_response)
        except Exception as error:
            logger.error("[PHASE-GRAPH] Error en invocación del Creador: %s", error)
            raise LLMProviderError(
                normalize_llm_error(error, provider=context.provider, model_name=context.model_name)
            ) from error

        is_truncated, _ = is_model_output_truncated(model_response)
        return {
            "current_content": raw_text,
            "is_truncated": is_truncated,
            "continuation_count": 0,
        }

    def extend_truncated_draft_node(state: PhaseGraphState) -> dict:
        _check_active()
        continuation_count = state.get("continuation_count", 0) + 1
        report_progress(
            context.status_listener,
            f"Agente Creador: Detectado límite de tokens. Extendiendo borrador (Bloque {continuation_count})...",
        )
        current_text = state.get("current_content", "")
        overlap_anchor = current_text[-500:].strip()

        continuation_prompt = (
            "Tu respuesta anterior alcanzó el límite de tokens de salida y fue interrumpida.\n"
            f"El texto redactado hasta el momento finaliza exactamente aquí:\n"
            f"«««\n{overlap_anchor}\n»»»\n\n"
            "INSTRUCCIÓN DE CONTINUACIÓN:\n"
            "1. Continúa redactando la especificación técnica exactamente desde la última palabra o símbolo interrumpido.\n"
            "2. NO repitas el texto anterior ni vuelvas a saludar o poner títulos ya creados.\n"
            "3. Mantén exactamente el mismo formato Markdown (tablas, encabezados, numeración) y coherencia técnica.\n"
            "4. Si estabas dentro de una tabla o bloque de código, continúa las filas o ciérralo adecuadamente."
        )

        messages = [
            *state["base_messages"],
            AIMessage(content=current_text),
            HumanMessage(content=continuation_prompt),
        ]

        try:
            model_response = creator_model.invoke(messages, config={"callbacks": [creator_tracker]})
            new_chunk = extract_response_text(model_response)
        except Exception as error:
            logger.error("[PHASE-GRAPH] Error en invocación de extensión del Creador: %s", error)
            raise LLMProviderError(
                normalize_llm_error(error, provider=context.provider, model_name=context.model_name)
            ) from error

        is_truncated, _ = is_model_output_truncated(model_response)
        stitched_content = f"{current_text.rstrip()}\n{new_chunk.lstrip()}" if current_text else new_chunk

        return {
            "current_content": stitched_content,
            "is_truncated": is_truncated,
            "continuation_count": continuation_count,
        }

    def audit_quality_node(state: PhaseGraphState) -> dict:
        _check_active()
        iteration = state["iteration"]
        raw_content = state["current_content"]

        cleaned_content = strip_markdown_code_fences(raw_content)
        if sanitizer_func:
            cleaned_content = sanitizer_func(cleaned_content)

        report_progress(
            context.status_listener,
            f"Agente Revisor: Evaluando entrega (Iteración {iteration}) contra la rúbrica oficial...",
        )

        if not cleaned_content or len(cleaned_content.strip()) < min_content_length:
            fallback_eval = {
                "iteration": iteration - 1,
                "result": "needs_revision",
                "explanation": "El contenido generado es demasiado breve o incompleto.",
                "criteria": [{"name": "Longitud mínima", "passed": False, "gap": "Contenido insuficiente"}],
            }
            report_evaluation(context.evaluation_listener, fallback_eval)
            evaluations = list(state.get("evaluations") or [])
            evaluations.append(fallback_eval)
            return {
                "current_content": cleaned_content,
                "evaluation": fallback_eval,
                "evaluations": evaluations,
                "feedback": "El documento no tiene la longitud suficiente ni cumple las secciones obligatorias.",
                "status": "needs_revision",
                "iteration": iteration + 1,
            }

        review_system = (
            "Eres el Agente Revisor de Calidad de KOSMO. Tu rol es auditar la entrega "
            "producida por el Agente Creador aplicando ESTRICTAMENTE la siguiente RÚBRICA OFICIAL.\n\n"
            f"RÚBRICA DE EVALUACIÓN:\n{state['reviewer_rubric']}\n\n"
            "Debes responder ÚNICAMENTE un objeto JSON válido con este esquema:\n"
            "{\n"
            '  "status": "satisfied" o "needs_revision",\n'
            '  "score": número de 0 a 100,\n'
            '  "explanation": "Breve explicación general del veredicto para el usuario",\n'
            '  "criteria": [\n'
            '    {"name": "Nombre del criterio", "passed": true/false, "gap": "Qué faltó si false"}\n'
            "  ],\n"
            '  "feedback": "Instrucciones de corrección claras y directas para el Creador"\n'
            "}\n"
            "REGLAS ESTRICTAS DE EVALUACIÓN:\n"
            "1. Evalúa EXCLUSIVAMENTE contra los criterios de la RÚBRICA OFICIAL de esta fase.\n"
            "2. PROHIBIDO exigir secciones adicionales, requisitos funcionales/no funcionales, historias de usuario, modelo de datos, tablas técnicas o métricas que no figuren en la rúbrica de esta fase.\n"
            "3. Si todos los criterios esenciales de la rúbrica se cumplen razonablemente, asigna status: 'satisfied'."
        )

        review_messages = [
            SystemMessage(content=review_system),
            HumanMessage(content=f"DOCUMENTO A EVALUAR:\n\n{cleaned_content}"),
        ]

        review_result: RubricReviewResult | None = None

        try:
            structured_model = reviewer_model.with_structured_output(RubricReviewResult)
            parsed = structured_model.invoke(review_messages, config={"callbacks": [reviewer_tracker]})
            if isinstance(parsed, RubricReviewResult):
                review_result = parsed
            elif isinstance(parsed, dict):
                review_result = RubricReviewResult(**parsed)
        except Exception as exc:
            logger.debug("[PHASE-GRAPH] with_structured_output no disponible (%s). Probando parseo directo.", exc)

        if not review_result:
            try:
                raw_rev = reviewer_model.invoke(review_messages, config={"callbacks": [reviewer_tracker]})
                review_result = _parse_reviewer_json(extract_response_text(raw_rev))
            except Exception as exc:
                logger.warning("[PHASE-GRAPH] Error en invocación directa del Revisor: %s", exc)
                norm = normalize_llm_error(exc, provider=rev_provider, model_name=rev_model)
                if norm.get("code") == "model_not_found":
                    raise LLMProviderError(norm) from exc

        if not review_result:
            # Never auto-approve when reviewer output is missing or unparseable; force revision/warning.
            logger.warning("[PHASE-GRAPH] Revisor sin veredicto válido en iteración %s; marcando needs_revision.", iteration)
            review_result = RubricReviewResult(
                status="needs_revision",
                score=0,
                explanation="El agente revisor no devolvió una evaluación válida; se requiere verificación o revisión.",
                criteria=[
                    RubricCriterion(
                        name="Verificación del revisor",
                        passed=False,
                        gap="El revisor falló o devolvió un formato no válido.",
                    )
                ],
                feedback=(
                    "Revisa la completitud estructural y todos los criterios de la rúbrica, "
                    "asegurando que cada sección requerida esté completa y sin inconsistencias."
                ),
            )

        eval_dict = {
            "iteration": iteration - 1,
            "result": review_result.status,
            "explanation": review_result.explanation,
            "criteria": [c.model_dump() for c in review_result.criteria],
        }

        report_evaluation(context.evaluation_listener, eval_dict)

        if review_result.status == "satisfied":
            report_progress(
                context.status_listener,
                "Agente Revisor: Rúbrica de calidad 100% satisfecha. Especificación aprobada.",
            )
        else:
            report_progress(
                context.status_listener,
                f"Agente Revisor: Se detectaron observaciones en la Iteración {iteration}. Solicitando corrección al Creador...",
            )

        evaluations = list(state.get("evaluations") or [])
        evaluations.append(eval_dict)

        return {
            "current_content": cleaned_content,
            "evaluation": eval_dict,
            "evaluations": evaluations,
            "feedback": review_result.feedback,
            "status": review_result.status,
            "iteration": iteration + 1,
        }

    def route_draft_completion(state: PhaseGraphState) -> str:
        if state.get("is_truncated") and state.get("continuation_count", 0) < state.get("max_continuations", 4):
            return "extend_draft"
        return "proceed_to_audit"

    def route_quality_verdict(state: PhaseGraphState) -> str:
        status = state.get("status")
        iteration = state.get("iteration", 1)
        max_limit = state.get("max_iterations", 3)

        if status == "satisfied":
            return "finalize_phase"

        if iteration > max_limit:
            report_progress(
                context.status_listener,
                "Límite máximo de iteraciones alcanzado. Finalizando con la mejor propuesta disponible.",
            )
            return "finalize_phase"

        return "revise_draft"

    builder = StateGraph(PhaseGraphState)
    builder.add_node("draft_creator", generate_draft_node)
    builder.add_node("draft_extender", extend_truncated_draft_node)
    builder.add_node("quality_auditor", audit_quality_node)

    builder.set_entry_point("draft_creator")
    builder.add_conditional_edges(
        "draft_creator",
        route_draft_completion,
        {
            "extend_draft": "draft_extender",
            "proceed_to_audit": "quality_auditor",
        },
    )
    builder.add_conditional_edges(
        "draft_extender",
        route_draft_completion,
        {
            "extend_draft": "draft_extender",
            "proceed_to_audit": "quality_auditor",
        },
    )
    builder.add_conditional_edges(
        "quality_auditor",
        route_quality_verdict,
        {
            "revise_draft": "draft_creator",
            "finalize_phase": END,
        },
    )

    graph = builder.compile()

    initial_state: PhaseGraphState = {
        "stage": stage,
        "base_messages": base_messages,
        "creator_prompt": creator_prompt or "",
        "reviewer_rubric": rubric_text,
        "current_content": "",
        "iteration": 1,
        "max_iterations": max_iter,
        "evaluation": None,
        "evaluations": [],
        "feedback": "",
        "status": "in_progress",
        "error": None,
        "continuation_count": 0,
        "max_continuations": 4,
        "is_truncated": False,
    }

    final_state = graph.invoke(initial_state)

    evaluations_list = final_state.get("evaluations") or []
    if not evaluations_list and final_state.get("evaluation"):
        evaluations_list = [final_state["evaluation"]]

    return {
        "content": final_state["current_content"],
        "evaluations": evaluations_list,
        "status": final_state.get("status", "satisfied"),
    }
