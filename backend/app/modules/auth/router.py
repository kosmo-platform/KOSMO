from fastapi import APIRouter, Body, Depends, Request, Response

from app.core.config import settings
from app.core.limiter import enforce_account_rate_limit, rate_limit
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

REFRESH_COOKIE = "kosmo_refresh"


def _set_refresh_cookie(response: Response, token: str | None) -> None:
    if not token:
        return
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_expire_days * 86400,
        httponly=True,
        secure=settings.app_env.lower() in ("production", "prod"),
        samesite="lax",
        path=f"{settings.api_v1_prefix}/auth",
    )

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthSessionResponse, status_code=201)
@rate_limit("60/minute", authenticated=False)
def register(request: Request, response: Response, payload: RegisterRequest) -> AuthSessionResponse:
    enforce_account_rate_limit("register", payload.email)
    result = AuthService().register(payload)
    _set_refresh_cookie(response, result.refresh_token)
    return result


@router.post("/login", response_model=AuthSessionResponse)
@rate_limit("60/minute", authenticated=False)
def login(request: Request, response: Response, payload: LoginRequest) -> AuthSessionResponse:
    enforce_account_rate_limit("login", payload.email)
    result = AuthService().login(payload)
    _set_refresh_cookie(response, result.refresh_token)
    return result


@router.post("/refresh", response_model=AuthSessionResponse)
@rate_limit("30/minute", authenticated=False)
def refresh_token(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest | None = Body(default=None),
) -> AuthSessionResponse:
    token = (payload.refresh_token if payload else None) or request.cookies.get(REFRESH_COOKIE)
    if not token:
        from app.core.errors import http_error

        raise http_error("No hay refresh token", status_code=401)
    result = AuthService().refresh_token(token)
    _set_refresh_cookie(response, result.refresh_token)
    return result


@router.post("/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(REFRESH_COOKIE, path=f"{settings.api_v1_prefix}/auth")
    return {"status": "logged_out"}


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
