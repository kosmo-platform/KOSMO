from fastapi import APIRouter, Depends

from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.schemas import (
    GitHubStatusResponse,
    GitPullRequest,
    GitPushRequest,
    GitRepoCreateRequest,
    GitRepoInfo,
)
from app.modules.github.service import GitHubService

router = APIRouter(prefix="/github", tags=["github"])
service = GitHubService()


@router.get("/status", response_model=GitHubStatusResponse)
def get_github_status(current_user: CurrentUser = Depends(get_current_user)):
    return service.get_status(current_user.access_token, current_user.id)


@router.get("/repos", response_model=list[GitRepoInfo])
def list_github_repos(current_user: CurrentUser = Depends(get_current_user)):
    return service.list_repos(current_user.access_token, current_user.id)


@router.post("/repos", response_model=GitRepoInfo)
def create_github_repo(
    payload: GitRepoCreateRequest, current_user: CurrentUser = Depends(get_current_user)
):
    return service.create_repo(
        current_user.access_token,
        current_user.id,
        payload.name,
        payload.private,
        payload.description,
    )


@router.post("/push")
def push_to_github(payload: GitPushRequest, current_user: CurrentUser = Depends(get_current_user)):
    return service.push_files(current_user.access_token, current_user.id, payload)


@router.get("/commits")
def list_commits(
    repo_name: str, branch: str = "main", current_user: CurrentUser = Depends(get_current_user)
):
    return service.list_commits(current_user.access_token, current_user.id, repo_name, branch)


@router.post("/pull")
def pull_from_github(
    payload: GitPullRequest, current_user: CurrentUser = Depends(get_current_user)
):
    return service.pull_files(
        current_user.access_token, current_user.id, payload.repo_name, payload.branch
    )
