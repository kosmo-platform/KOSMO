"""Pydantic schemas for the agents module."""

from typing import Literal

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    doc_key: str = Field(
        default="brief", description="Phase to generate: brief, specs, requirements, design, tasks"
    )
    provider: str | None = Field(default=None, description="Override provider from agent config")
    model: str | None = Field(default=None, description="Override model from agent config")
    spec_id: str | None = Field(
        default=None, description="Spec ID when generating a spec-level document"
    )


class AgentConfigRequest(BaseModel):
    provider: str = Field(min_length=0, max_length=50)
    model: str = Field(min_length=0, max_length=100)


class AgentConfigsResponse(BaseModel):
    configs: dict[str, dict]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=50000)
    doc_key: str = Field(default="brief")
    spec_id: str | None = Field(default=None)
    provider: str | None = Field(default=None)
    model: str | None = Field(default=None)
    current_content: str | None = Field(default=None, max_length=2_000_000)


class SddQualityGatesSupportSchema(BaseModel):
    clarify: bool = False
    analyze: bool = False
    checklist: bool = False


class SddPhaseDefinitionSchema(BaseModel):
    phase_id: str
    document_key: str
    scope: Literal["project_global", "per_specification"]
    order: int
    visibility: Literal["user_facing", "headless_codegen", "internal_legacy"]
    depends_on_phase_ids: list[str]
    supported_quality_gates: SddQualityGatesSupportSchema
    supports_chat: bool
    supports_ai_generation: bool
    supports_translation: bool
    short_indicator: str = ""


class AgentSlotDefinitionSchema(BaseModel):
    slot_key: str
    phase_id: str
    slot_role: Literal["creator", "reviewer", "assistant", "translator", "code_generator"]
    visibility: Literal["user_facing", "headless_codegen", "internal_legacy"]
    required_for_workspace_readiness: bool
    uses_opencode_catalog: bool = False


class SddWorkflowCatalogResponse(BaseModel):
    phases: list[SddPhaseDefinitionSchema]
    agent_slots: list[AgentSlotDefinitionSchema]
    translatable_document_keys: list[str]
