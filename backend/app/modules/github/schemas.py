from pydantic import BaseModel, Field


class GitRepoCreateRequest(BaseModel):
    name: str = Field(..., description="Name of the repository to create")
    description: str = Field(default="", description="Repository description")
    private: bool = Field(default=True, description="Whether the repository is private")


class GitFile(BaseModel):
    path: str
    content: str


class GitPushRequest(BaseModel):
    repo_name: str
    branch: str = "main"
    message: str
    files: list[GitFile]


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
