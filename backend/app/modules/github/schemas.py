from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_REPO_PATTERN = r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$"
_BRANCH_PATTERN = r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$"


def validate_safe_branch(value: str | None) -> str | None:
    """Rejects git option-like names and traversal/lock-file sequences."""
    if value is None:
        return None
    if value.startswith("-") or ".." in value or "//" in value or value.endswith("/") or value.endswith(".lock"):
        raise ValueError("Invalid branch name")
    return value


_REPO_NAME_PATTERN = r"^[A-Za-z0-9._-]+$"


class GitRepoCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        pattern=_REPO_NAME_PATTERN,
        description="Name of the repository to create",
    )
    description: str = Field(default="", max_length=350, description="Repository description")
    private: Literal[False] = Field(default=False, description="KOSMO creates public repositories only")


class GitFile(BaseModel):
    path: str = Field(max_length=500)
    content: str = Field(max_length=1_000_000)


class GitPushRequest(BaseModel):
    repo_name: str = Field(..., pattern=_REPO_PATTERN, max_length=200)
    branch: str = Field(default="main", pattern=_BRANCH_PATTERN, max_length=120)
    message: str
    files: list[GitFile] = Field(default_factory=list, max_length=500)
    deleted_paths: list[str] = Field(default_factory=list, max_length=500)

    _check_branch = field_validator("branch")(validate_safe_branch)


class GitPullRequest(BaseModel):
    repo_name: str = Field(..., pattern=_REPO_PATTERN, max_length=200)
    branch: str = Field(default="main", pattern=_BRANCH_PATTERN, max_length=120)

    _check_branch = field_validator("branch")(validate_safe_branch)


class GitRepoInfo(BaseModel):
    id: int
    name: str
    full_name: str
    private: bool
    html_url: str
    updated_at: str | None = None


class GitHubStatusResponse(BaseModel):
    connected: bool
    username: str | None = None
    avatar_url: str | None = None
    error: Literal["not_configured", "network_error", "unknown"] | None = None


class ProjectSpecsPushRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    selected_paths: list[str] | None = Field(default=None, max_length=500)


class ProjectSpecsPushResponse(BaseModel):
    success: bool
    commit_sha: str
    commit_url: str
    files_count: int


class UpdatedSpecificationDocument(BaseModel):
    document_key: str
    specification_id: str | None = None


class ProjectSpecsPullResponse(BaseModel):
    downloaded_files_count: int
    updated_documents: list[UpdatedSpecificationDocument] = Field(default_factory=list)


class GitHubDeviceStartResponse(BaseModel):
    authorization_id: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


class GitHubDevicePollRequest(BaseModel):
    authorization_id: str = Field(min_length=20, max_length=128)


class GitHubDevicePollResponse(BaseModel):
    status: Literal["pending", "authorized", "denied", "expired"]
    interval: int = 5


class GitHubDisconnectResponse(BaseModel):
    status: str
