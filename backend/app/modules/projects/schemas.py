from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.modules.github.schemas import _BRANCH_PATTERN, _REPO_PATTERN, validate_safe_branch


class ProjectCreateRequest(BaseModel):
    content_language: Literal["es", "en"] = "es"
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)
    tags: list[str] = Field(default_factory=list, max_length=12)


class ProjectUpdateRequest(BaseModel):
    content_language: Literal["es", "en"] | None = None
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=12)


class ProjectResponse(BaseModel):
    content_language: Literal["es", "en"] = "es"
    id: str
    owner_id: str
    name: str
    description: str
    status: str
    tags: list[str]
    cost: Decimal = Decimal("0")
    tokens: int = 0
    specs_count: int = 0
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    items: list[ProjectResponse]


class DocumentUpdateRequest(BaseModel):
    content: str = Field(max_length=2_000_000)
    spec_id: str | None = None


class ProjectGithubConfigResponse(BaseModel):
    repo_name: str | None = None
    branch: str = "main"
    linked: bool = False


class ProjectGithubConfigUpdateRequest(BaseModel):
    repo_name: str | None = Field(default=None, pattern=_REPO_PATTERN, max_length=200)
    branch: str | None = Field(default=None, pattern=_BRANCH_PATTERN, max_length=120)

    _check_branch = field_validator("branch")(validate_safe_branch)
