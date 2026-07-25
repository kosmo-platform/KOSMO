"""Pydantic schemas for code generation API."""

from pydantic import BaseModel, Field
from typing import Optional


class CodeGenerationRequest(BaseModel):
    spec_id: str = Field(..., description="ID of the spec to generate code for")
    spec_name: Optional[str] = Field(None, description="Display name of the spec")
    provider: Optional[str] = Field(None, description="LLM provider")
    model: Optional[str] = Field(None, description="Model name")
    repo_name: Optional[str] = Field(None, description="GitHub repository name to push to")
    target_dir: Optional[str] = Field(None, description="Local folder path where code will be generated")


class CodeAcceptRequest(BaseModel):
    spec_id: str
    commit_message: Optional[str] = None
