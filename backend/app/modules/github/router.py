from fastapi import APIRouter, Depends, Request, Response

from app.core.limiter import rate_limit
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.schemas import (
    GitHubDevicePollRequest,
    GitHubDevicePollResponse,
    GitHubDeviceStartResponse,
    GitHubDisconnectResponse,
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
@rate_limit("60/minute")
def get_github_status(request: Request, current_user: CurrentUser = Depends(get_current_user)):
    return service.get_status(current_user.access_token, current_user.id)


@router.get("/repos", response_model=list[GitRepoInfo])
@rate_limit("30/minute")
def list_github_repos(request: Request, current_user: CurrentUser = Depends(get_current_user)):
    return service.list_repos(current_user.access_token, current_user.id)


@router.post("/repos", response_model=GitRepoInfo)
@rate_limit("10/minute")
def create_github_repo(
    request: Request,
    payload: GitRepoCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Create a public repository for the connected GitHub account."""
    return service.create_repo(
        current_user.access_token,
        current_user.id,
        payload.name,
        payload.description,
    )


@router.post("/push")
@rate_limit("10/minute")
def push_to_github(
    request: Request,
    payload: GitPushRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    return service.push_files(current_user.access_token, current_user.id, payload)


@router.get("/commits")
@rate_limit("30/minute")
def list_commits(
    request: Request,
    repo_name: str,
    branch: str = "main",
    current_user: CurrentUser = Depends(get_current_user),
):
    return service.list_commits(current_user.access_token, current_user.id, repo_name, branch)


@router.post("/pull")
@rate_limit("10/minute")
def pull_from_github(
    request: Request,
    payload: GitPullRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    return service.pull_files(
        current_user.access_token, current_user.id, payload.repo_name, payload.branch
    )


# OAuth Device Flow: no client secret, callback or browser token exchange.
@router.post("/oauth/device/start", response_model=GitHubDeviceStartResponse)
@rate_limit("5/minute")
def start_device_flow(request: Request, current_user: CurrentUser = Depends(get_current_user)):
    return service.device_flow.start(current_user.id)


@router.post("/oauth/device/poll", response_model=GitHubDevicePollResponse)
@rate_limit("60/minute")
def poll_device_flow(
    request: Request,
    payload: GitHubDevicePollRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    return service.device_flow.poll(
        current_user.access_token, current_user.id, payload.authorization_id
    )


@router.post("/oauth/device/cancel", status_code=204)
@rate_limit("15/minute")
def cancel_device_flow(
    request: Request,
    payload: GitHubDevicePollRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    service.device_flow.cancel(current_user.id, payload.authorization_id)
    return Response(status_code=204)


@router.delete("/disconnect", response_model=GitHubDisconnectResponse)
@rate_limit("15/minute")
def disconnect_github(request: Request, current_user: CurrentUser = Depends(get_current_user)):
    service.disconnect(current_user.access_token, current_user.id)
    return GitHubDisconnectResponse(status="disconnected")
