from fastapi import APIRouter, Depends, Request

from app.core.limiter import rate_limit
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.auth.schemas import (
    AuthSessionResponse,
    LoginRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    RefreshTokenRequest,
    RegisterRequest,
)
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthSessionResponse, status_code=201)
@rate_limit("10/minute")
def register(request: Request, payload: RegisterRequest) -> AuthSessionResponse:
    return AuthService().register(payload)


@router.post("/login", response_model=AuthSessionResponse)
@rate_limit("10/minute")
def login(request: Request, payload: LoginRequest) -> AuthSessionResponse:
    return AuthService().login(payload)


@router.post("/refresh", response_model=AuthSessionResponse)
@rate_limit("30/minute")
def refresh_token(request: Request, payload: RefreshTokenRequest) -> AuthSessionResponse:
    return AuthService().refresh_token(payload.refresh_token)


@router.get("/me", response_model=ProfileResponse)
@rate_limit("60/minute")
def me(request: Request, current_user: CurrentUser = Depends(get_current_user)) -> ProfileResponse:
    return AuthService().get_profile(current_user)


@router.patch("/me", response_model=ProfileResponse)
@rate_limit("30/minute")
def update_me(
    request: Request,
    payload: ProfileUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ProfileResponse:
    return AuthService().update_profile(current_user, payload.display_name)
