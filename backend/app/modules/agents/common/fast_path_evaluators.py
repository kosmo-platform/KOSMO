"""Constructores explícitos de tarjetas resumen SSE post-persistencia para fases 1-Turn."""
from __future__ import annotations

from typing import Any


def build_phase_verification_summary(
    explanation: str,
    criteria_titles: tuple[str, ...],
) -> dict[str, Any]:
    """Construye el resumen `rubric_evaluation` tras completar la validación y persistencia real."""
    return {
        "iteration": 0,
        "result": "satisfied",
        "explanation": explanation,
        "criteria": [{"name": title, "passed": True, "gap": None} for title in criteria_titles],
    }


def build_specs_verification_summary() -> dict[str, Any]:
    """Resumen SSE emitido después de parsear y persistir el catálogo de especificaciones."""
    return build_phase_verification_summary(
        explanation="Especificaciones globales verificadas correctamente (1-Turn).",
        criteria_titles=(
            "Módulos extraídos del Roadmap",
            "Grafo de dependencias persistido",
            "Catálogo de specs válido registrado",
        ),
    )


def build_design_verification_summary() -> dict[str, Any]:
    """Resumen SSE emitido después de validar y persistir `design_files` y `design`."""
    return build_phase_verification_summary(
        explanation="Diseño de Software (Diagrama de Clases y Árbol de Directorios) validado y guardado correctamente.",
        criteria_titles=(
            "Árbol de Directorios completo y coherente",
            "Diagrama de Clases de Software con sintaxis Python",
            "Entidades, Servicios y Responsabilidades Técnicas definidas",
        ),
    )


def serialize_evaluation(evaluation: dict) -> dict:
    if not isinstance(evaluation, dict):
        return {
            "iteration": 0,
            "result": "satisfied",
            "explanation": "Validación de fase completada.",
            "criteria": [],
        }
    return {
        "iteration": evaluation.get("iteration", 0),
        "result": evaluation.get("result", "satisfied"),
        "explanation": evaluation.get("explanation", ""),
        "criteria": evaluation.get("criteria", []),
    }
