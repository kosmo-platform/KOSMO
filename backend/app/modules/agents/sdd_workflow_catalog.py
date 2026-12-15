"""Catálogo canónico del flujo SDD (fases, visibilidad, documentos y slots de agentes).

Única fuente de verdad en backend para definir:
- qué fases son visibles en la UI (Citizen Developer) frente a artefactos internos/headless,
- alcance (`project_global` vs `per_specification`), Quality Gates y documentos traducibles,
- qué slots de agente existen y cuáles son obligatorios para habilitar el workspace.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

from app.core.errors import http_error

PhaseScope = Literal["project_global", "per_specification"]
PhaseVisibility = Literal["user_facing", "headless_codegen", "internal_legacy"]


@dataclass(frozen=True)
class SddQualityGatesSupport:
    clarify: bool = False
    analyze: bool = False
    checklist: bool = False


@dataclass(frozen=True)
class SddPhaseDefinition:
    phase_id: str
    document_key: str
    scope: PhaseScope
    order: int
    visibility: PhaseVisibility
    supported_quality_gates: SddQualityGatesSupport
    supports_translation: bool
    short_indicator: str = ""


@dataclass(frozen=True)
class AgentSlotDefinition:
    slot_key: str
    phase_id: str
    required_for_workspace_readiness: bool


SDD_PHASE_DEFINITIONS: tuple[SddPhaseDefinition, ...] = (
    SddPhaseDefinition(
        phase_id="discovery",
        document_key="brief",
        scope="project_global",
        order=1,
        visibility="user_facing",
        supported_quality_gates=SddQualityGatesSupport(clarify=True, analyze=False, checklist=False),
        supports_translation=True,
    ),
    SddPhaseDefinition(
        phase_id="roadmap",
        document_key="roadmap",
        scope="project_global",
        order=2,
        visibility="user_facing",
        supported_quality_gates=SddQualityGatesSupport(clarify=True, analyze=True, checklist=False),
        supports_translation=True,
    ),
    SddPhaseDefinition(
        phase_id="specs",
        document_key="specs",
        scope="project_global",
        order=3,
        visibility="user_facing",
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="overview",
        document_key="overview",
        scope="per_specification",
        order=4,
        visibility="user_facing",
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=True, checklist=True),
        supports_translation=True,
        short_indicator="O",
    ),
    SddPhaseDefinition(
        phase_id="requirements",
        document_key="requirements",
        scope="per_specification",
        order=5,
        visibility="user_facing",
        supported_quality_gates=SddQualityGatesSupport(clarify=True, analyze=True, checklist=True),
        supports_translation=True,
        short_indicator="R",
    ),
    SddPhaseDefinition(
        phase_id="design",
        document_key="design",
        scope="per_specification",
        order=6,
        visibility="internal_legacy",
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="tasks",
        document_key="tasks",
        scope="per_specification",
        order=7,
        visibility="headless_codegen",
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="technical_requirements",
        document_key="technical_requirements",
        scope="per_specification",
        order=8,
        visibility="headless_codegen",
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="code",
        document_key="code",
        scope="per_specification",
        order=9,
        visibility="user_facing",
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_translation=False,
        short_indicator="C",
    ),
)

AUXILIARY_TRANSLATABLE_DOCUMENT_KEYS: frozenset[str] = frozenset({"steering"})

AGENT_SLOT_DEFINITIONS: tuple[AgentSlotDefinition, ...] = (
    AgentSlotDefinition(
        slot_key="clarifier",
        phase_id="transversal",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="chat",
        phase_id="transversal",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="translator",
        phase_id="transversal",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="discovery.creator",
        phase_id="discovery",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="discovery.reviewer",
        phase_id="discovery",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="roadmap.creator",
        phase_id="roadmap",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="roadmap.reviewer",
        phase_id="roadmap",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="specs.creator",
        phase_id="specs",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="specs.reviewer",
        phase_id="specs",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="overview.creator",
        phase_id="overview",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="overview.reviewer",
        phase_id="overview",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="requirements.creator",
        phase_id="requirements",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="requirements.reviewer",
        phase_id="requirements",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="design.creator",
        phase_id="design",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="design.reviewer",
        phase_id="design",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="tasks.creator",
        phase_id="tasks",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="tasks.reviewer",
        phase_id="tasks",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="code",
        phase_id="code",
        required_for_workspace_readiness=True,
    ),
)


def get_translatable_markdown_document_keys() -> set[str]:
    """Devuelve las claves de documentos Markdown elegibles para traducción."""
    phase_keys = {phase.document_key for phase in SDD_PHASE_DEFINITIONS if phase.supports_translation}
    return phase_keys | set(AUXILIARY_TRANSLATABLE_DOCUMENT_KEYS)


def get_required_workspace_readiness_slot_keys() -> tuple[str, ...]:
    """Devuelve los slots de agente obligatorios para marcar configurado el workspace."""
    return tuple(
        slot.slot_key
        for slot in AGENT_SLOT_DEFINITIONS
        if slot.required_for_workspace_readiness
    )


def get_phase_by_document_key(doc_key: str) -> SddPhaseDefinition | None:
    """Devuelve la fase SDD asociada a `doc_key` (o `None` si es un artefacto auxiliar)."""
    normalized = "brief" if doc_key == "discovery" else doc_key
    for phase in SDD_PHASE_DEFINITIONS:
        if phase.document_key == normalized or phase.phase_id == doc_key:
            return phase
    return None


def validate_phase_scope(doc_key: str, spec_id: str | None) -> None:
    """Garantiza coherencia entre `scope` del catálogo y presencia de `spec_id`."""
    phase = get_phase_by_document_key(doc_key)
    if phase is None:
        return
    normalized_spec_id = str(spec_id).strip() if spec_id else ""
    if phase.scope == "project_global" and normalized_spec_id:
        raise http_error("invalid_phase_scope", status_code=400)
    if phase.scope == "per_specification" and not normalized_spec_id:
        raise http_error("invalid_phase_scope", status_code=400)


def get_sdd_workflow_catalog_payload() -> dict[str, Any]:
    """Serializa el catálogo completo de fases SDD y slots de agentes para clientes."""
    return {
        "phases": [asdict(phase) for phase in SDD_PHASE_DEFINITIONS],
        "agent_slots": [asdict(slot) for slot in AGENT_SLOT_DEFINITIONS],
        "translatable_document_keys": sorted(get_translatable_markdown_document_keys()),
    }
