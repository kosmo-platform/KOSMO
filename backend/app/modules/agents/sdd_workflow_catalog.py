"""Catálogo canónico del flujo SDD (fases, visibilidad, documentos y slots de agentes).

Única fuente de verdad en backend para definir:
- qué fases son visibles en la UI (Citizen Developer) frente a artefactos internos/headless,
- prerrequisitos entre fases, soporte de Quality Gates y documentos traducibles,
- qué slots de agente existen y cuáles son obligatorios para habilitar el workspace.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

PhaseScope = Literal["project_global", "per_specification"]
PhaseVisibility = Literal["user_facing", "headless_codegen", "internal_legacy"]
AgentSlotRole = Literal["creator", "reviewer", "assistant", "translator", "code_generator"]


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
    depends_on_phase_ids: tuple[str, ...]
    supported_quality_gates: SddQualityGatesSupport
    supports_chat: bool
    supports_ai_generation: bool
    supports_translation: bool
    short_indicator: str = ""


@dataclass(frozen=True)
class AgentSlotDefinition:
    slot_key: str
    phase_id: str
    slot_role: AgentSlotRole
    visibility: PhaseVisibility
    required_for_workspace_readiness: bool
    uses_opencode_catalog: bool = False


SDD_PHASE_DEFINITIONS: tuple[SddPhaseDefinition, ...] = (
    SddPhaseDefinition(
        phase_id="discovery",
        document_key="brief",
        scope="project_global",
        order=1,
        visibility="user_facing",
        depends_on_phase_ids=(),
        supported_quality_gates=SddQualityGatesSupport(clarify=True, analyze=False, checklist=False),
        supports_chat=True,
        supports_ai_generation=True,
        supports_translation=True,
    ),
    SddPhaseDefinition(
        phase_id="roadmap",
        document_key="roadmap",
        scope="project_global",
        order=2,
        visibility="user_facing",
        depends_on_phase_ids=("discovery",),
        supported_quality_gates=SddQualityGatesSupport(clarify=True, analyze=True, checklist=False),
        supports_chat=True,
        supports_ai_generation=True,
        supports_translation=True,
    ),
    SddPhaseDefinition(
        phase_id="specs",
        document_key="specs",
        scope="project_global",
        order=3,
        visibility="user_facing",
        depends_on_phase_ids=("roadmap",),
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_chat=False,
        supports_ai_generation=True,
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="overview",
        document_key="overview",
        scope="per_specification",
        order=4,
        visibility="user_facing",
        depends_on_phase_ids=("roadmap", "specs"),
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=True, checklist=True),
        supports_chat=True,
        supports_ai_generation=True,
        supports_translation=True,
        short_indicator="O",
    ),
    SddPhaseDefinition(
        phase_id="requirements",
        document_key="requirements",
        scope="per_specification",
        order=5,
        visibility="user_facing",
        depends_on_phase_ids=("overview",),
        supported_quality_gates=SddQualityGatesSupport(clarify=True, analyze=True, checklist=True),
        supports_chat=True,
        supports_ai_generation=True,
        supports_translation=True,
        short_indicator="R",
    ),
    SddPhaseDefinition(
        phase_id="design",
        document_key="design",
        scope="per_specification",
        order=6,
        visibility="internal_legacy",
        depends_on_phase_ids=("requirements",),
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_chat=True,
        supports_ai_generation=True,
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="tasks",
        document_key="tasks",
        scope="per_specification",
        order=7,
        visibility="headless_codegen",
        depends_on_phase_ids=("requirements",),
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_chat=False,
        supports_ai_generation=True,
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="technical_requirements",
        document_key="technical_requirements",
        scope="per_specification",
        order=8,
        visibility="headless_codegen",
        depends_on_phase_ids=("requirements",),
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_chat=False,
        supports_ai_generation=False,
        supports_translation=False,
    ),
    SddPhaseDefinition(
        phase_id="code",
        document_key="code",
        scope="per_specification",
        order=9,
        visibility="user_facing",
        depends_on_phase_ids=("requirements",),
        supported_quality_gates=SddQualityGatesSupport(clarify=False, analyze=False, checklist=False),
        supports_chat=False,
        supports_ai_generation=False,
        supports_translation=False,
        short_indicator="C",
    ),
)

AUXILIARY_TRANSLATABLE_DOCUMENT_KEYS: frozenset[str] = frozenset({"steering"})

AGENT_SLOT_DEFINITIONS: tuple[AgentSlotDefinition, ...] = (
    AgentSlotDefinition(
        slot_key="clarifier",
        phase_id="transversal",
        slot_role="assistant",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="chat",
        phase_id="transversal",
        slot_role="assistant",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="translator",
        phase_id="transversal",
        slot_role="translator",
        visibility="user_facing",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="discovery.creator",
        phase_id="discovery",
        slot_role="creator",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="discovery.reviewer",
        phase_id="discovery",
        slot_role="reviewer",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="roadmap.creator",
        phase_id="roadmap",
        slot_role="creator",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="roadmap.reviewer",
        phase_id="roadmap",
        slot_role="reviewer",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="specs.creator",
        phase_id="specs",
        slot_role="creator",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="specs.reviewer",
        phase_id="specs",
        slot_role="reviewer",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="overview.creator",
        phase_id="overview",
        slot_role="creator",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="overview.reviewer",
        phase_id="overview",
        slot_role="reviewer",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="requirements.creator",
        phase_id="requirements",
        slot_role="creator",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="requirements.reviewer",
        phase_id="requirements",
        slot_role="reviewer",
        visibility="user_facing",
        required_for_workspace_readiness=True,
    ),
    AgentSlotDefinition(
        slot_key="design.creator",
        phase_id="design",
        slot_role="creator",
        visibility="internal_legacy",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="design.reviewer",
        phase_id="design",
        slot_role="reviewer",
        visibility="internal_legacy",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="tasks.creator",
        phase_id="tasks",
        slot_role="creator",
        visibility="headless_codegen",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="tasks.reviewer",
        phase_id="tasks",
        slot_role="reviewer",
        visibility="headless_codegen",
        required_for_workspace_readiness=False,
    ),
    AgentSlotDefinition(
        slot_key="code",
        phase_id="code",
        slot_role="code_generator",
        visibility="user_facing",
        required_for_workspace_readiness=True,
        uses_opencode_catalog=True,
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


def get_sdd_workflow_catalog_payload() -> dict[str, Any]:
    """Serializa el catálogo completo de fases SDD y slots de agentes para clientes."""
    return {
        "phases": [asdict(phase) for phase in SDD_PHASE_DEFINITIONS],
        "agent_slots": [asdict(slot) for slot in AGENT_SLOT_DEFINITIONS],
        "translatable_document_keys": sorted(get_translatable_markdown_document_keys()),
    }
