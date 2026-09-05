from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.schemas import (
    GitHubDisconnectResponse,
    GitHubOAuthAuthorizeResponse,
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


# ── OAuth 2.0 ─────────────────────────────────────────────────────────────────


@router.get("/oauth/authorize", response_model=GitHubOAuthAuthorizeResponse)
def get_oauth_authorize(current_user: CurrentUser = Depends(get_current_user)):
    url = service.get_oauth_authorize_url(current_user.id, current_user.access_token)
    return GitHubOAuthAuthorizeResponse(url=url)


@router.get("/oauth/callback", response_class=HTMLResponse)
def oauth_callback(code: str, state: str):
    html_content = service.handle_oauth_callback(code, state)
    return HTMLResponse(content=html_content)


@router.delete("/disconnect", response_model=GitHubDisconnectResponse)
def disconnect_github(current_user: CurrentUser = Depends(get_current_user)):
    service.disconnect(current_user.access_token, current_user.id)
    return GitHubDisconnectResponse(status="disconnected")
