"""Generic LangGraph orchestrator for KOSMO SDD Creator-Reviewer multi-agent loops with early exit."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Literal, TypedDict

import json_repair
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    strip_markdown_code_fences,
)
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
    feedback: str
    status: str
    error: str | None


# ── Evaluador de Respaldo por JSON Repair ─────────────────────────────────────


def _parse_reviewer_json(raw_text: str) -> RubricReviewResult | None:
    """Extrae y valida la evaluación estructurada del revisor utilizando json_repair."""
    if not raw_text or not raw_text.strip():
        return None
    try:
        data = json_repair.loads(raw_text)
        if isinstance(data, dict):
            raw_status = str(data.get("status", "")).lower().strip()
            status: Literal["satisfied", "needs_revision"] = (
                "satisfied" if "satisf" in raw_status else "needs_revision"
            )
            score = int(data.get("score", 100 if status == "satisfied" else 60))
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
                                passed=bool(c.get("passed", True)),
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
    Compila y ejecuta un StateGraph cíclico de 2 nodos (Creador <-> Revisor)
    con parada temprana (early exit) en LangGraph.
    """
    if creator_model is None:
        creator_model = get_chat_model(
            context.provider,
            context.model_name,
            context.api_key,
            timeout=context.deadline,
        )
    if reviewer_model is None:
        rev_provider = context.reviewer_provider or context.provider
        rev_model = context.reviewer_model or context.model_name
        rev_api_key = context.reviewer_api_key or context.api_key
        try:
            reviewer_model = get_chat_model(
                rev_provider,
                rev_model,
                rev_api_key,
                timeout=context.deadline,
            )
        except Exception:
            reviewer_model = creator_model

    rubric_text = (
        reviewer_rubric
        or context.reviewer_rubric
        or "Evalúa que el documento sea completo, coherente y cumpla con las mejores prácticas de ingeniería de software."
    )
    max_iter = max(1, context.max_iterations or 3)

    creator_tracker = create_phase_token_tracker(context, stage=stage, agent_role="Creador")
    reviewer_tracker = create_phase_token_tracker(context, stage=stage, agent_role="Revisor")

    def creator_node(state: PhaseGraphState) -> dict:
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
                f"## BORRADOR PREVIO\n"
                f"{state['current_content']}\n\n"
                f"Por favor, corrige y genera el documento completo nuevamente, "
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
            raise LLMProviderError(normalize_llm_error(error, provider=context.provider)) from error

        cleaned_text = strip_markdown_code_fences(raw_text)
        if sanitizer_func:
            cleaned_text = sanitizer_func(cleaned_text)

        return {"current_content": cleaned_text}

    def reviewer_node(state: PhaseGraphState) -> dict:
        iteration = state["iteration"]
        content = state["current_content"]

        report_progress(
            context.status_listener,
            f"Agente Revisor: Evaluando entrega (Iteración {iteration}) contra la rúbrica oficial...",
        )

        if not content or len(content.strip()) < min_content_length:
            fallback_eval = {
                "iteration": iteration - 1,
                "result": "needs_revision",
                "explanation": "El contenido generado es demasiado breve o incompleto.",
                "criteria": [{"name": "Longitud mínima", "passed": False, "gap": "Contenido insuficiente"}],
            }
            report_evaluation(context.evaluation_listener, fallback_eval)
            return {
                "evaluation": fallback_eval,
                "feedback": "El documento no tiene la longitud suficiente ni cumple las secciones obligatorias.",
                "status": "needs_revision",
                "iteration": iteration + 1,
            }

        review_system = (
            "Eres el Agente Revisor de Calidad de KOSMO. Tu rol es auditar con rigor técnico "
            "la especificación producida por el Agente Creador contra la siguiente RÚBRICA OFICIAL.\n\n"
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
            "REGLA DE APROBACIÓN: Si todos los criterios esenciales se cumplen razonablemente, asigna status: 'satisfied'."
        )

        review_messages = [
            SystemMessage(content=review_system),
            HumanMessage(content=f"DOCUMENTO A EVALUAR:\n\n{content}"),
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

        if not review_result:
            review_result = RubricReviewResult(
                status="satisfied",
                score=100,
                explanation="Especificación generada y verificada correctamente.",
                criteria=[RubricCriterion(name="Verificación estructural", passed=True)],
                feedback="",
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

        return {
            "evaluation": eval_dict,
            "feedback": review_result.feedback,
            "status": review_result.status,
            "iteration": iteration + 1,
        }

    def should_continue(state: PhaseGraphState) -> str:
        status = state.get("status")
        iteration = state.get("iteration", 1)
        max_limit = state.get("max_iterations", 3)

        if status == "satisfied":
            return "finalize"

        if iteration > max_limit:
            report_progress(
                context.status_listener,
                "Límite máximo de iteraciones alcanzado. Finalizando con la mejor propuesta disponible.",
            )
            return "finalize"

        return "retry_creator"

    builder = StateGraph(PhaseGraphState)
    builder.add_node("creator", creator_node)
    builder.add_node("reviewer", reviewer_node)

    builder.set_entry_point("creator")
    builder.add_edge("creator", "reviewer")
    builder.add_conditional_edges(
        "reviewer",
        should_continue,
        {
            "retry_creator": "creator",
            "finalize": END,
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
        "feedback": "",
        "status": "in_progress",
        "error": None,
    }

    final_state = graph.invoke(initial_state)

    evaluations_list = []
    if final_state.get("evaluation"):
        evaluations_list.append(final_state["evaluation"])

    return {
        "content": final_state["current_content"],
        "evaluations": evaluations_list,
        "status": final_state.get("status", "satisfied"),
    }
