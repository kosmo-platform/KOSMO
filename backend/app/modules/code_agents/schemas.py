"""Pydantic schemas for code generation API."""

from pydantic import BaseModel, Field


class CodeGenerationRequest(BaseModel):
    spec_id: str = Field(..., description="ID of the spec to generate code for")
    spec_name: str | None = Field(None, description="Display name of the spec")
    provider: str | None = Field(None, description="LLM provider")
    model: str | None = Field(None, description="Model name")
    repo_name: str | None = Field(None, description="GitHub repository name to push to")
    target_dir: str | None = Field(
        None, description="Local folder path where code will be generated"
    )


class CodeAcceptRequest(BaseModel):
    spec_id: str
    commit_message: str | None = None


class CodeRepairRequest(BaseModel):
    message: str = Field(
        ..., min_length=3, max_length=6000,
        description="Observed runtime problem, reproduction steps, or pasted browser error",
    )
