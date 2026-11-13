from typing import Literal

from pydantic import BaseModel, Field


class GitRepoCreateRequest(BaseModel):
    name: str = Field(..., description="Name of the repository to create")
    description: str = Field(default="", description="Repository description")
    private: bool = Field(default=True, description="Whether the repository is private")


class GitFile(BaseModel):
    path: str = Field(max_length=500)
    content: str = Field(max_length=1_000_000)


class GitPushRequest(BaseModel):
    repo_name: str
    branch: str = "main"
    message: str
    files: list[GitFile] = Field(default_factory=list, max_length=500)
    deleted_paths: list[str] = Field(default_factory=list, max_length=500)


class GitPullRequest(BaseModel):
    repo_name: str
    branch: str = "main"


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
    error: str | None = None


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
