from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class DownstreamImpact(BaseModel):
    """Impact analysis result for a single downstream artifact."""

    doc_key: str
    spec_id: str | None = None
    spec_name: str | None = None
    name: str                              # "Roadmap Maestro" | "Especificaciones de Módulos" | "Overview: Módulo X"
    impact_level: Literal["sin_cambio", "cambio_menor", "cambio_mayor"]
    reasoning: str                         # Explicación breve del impacto
    proposed_summary: str                  # Resumen del cambio propuesto (o "Sin cambios necesarios")
    changes: list[dict] = []               # [{action, section, detail}] — vacío si sin_cambio
    original_content: str                  # Contenido actual en DB (para el diff izquierdo)
    proposed_content: str                  # Contenido propuesto actualizado (para el diff derecho)
