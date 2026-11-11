"""Pydantic schemas for the agents module."""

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
    system_prompt: str | None = Field(default=None, max_length=10000)


class PromptUpdateRequest(BaseModel):
    system_prompt: str = Field(default="", max_length=10000)


class AgentConfigsResponse(BaseModel):
    configs: dict[str, dict]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=50000)
    doc_key: str = Field(default="brief")
    spec_id: str | None = Field(default=None)
    provider: str | None = Field(default=None)
    model: str | None = Field(default=None)
    current_content: str | None = Field(default=None, max_length=2_000_000)
