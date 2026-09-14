from __future__ import annotations

from abc import ABC, abstractmethod

from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.schemas import (
    AuthSessionResponse,
    LoginRequest,
    RegisterRequest,
)


class BaseAuthProvider(ABC):
    """Abstract interface defining required authentication provider capabilities."""

    @abstractmethod
    def register(self, payload: RegisterRequest) -> AuthSessionResponse:
        """Register a new user account and return session tokens + profile."""
        pass

    @abstractmethod
    def login(self, payload: LoginRequest) -> AuthSessionResponse:
        """Authenticate an existing user with credentials and return session tokens + profile."""
        pass

    @abstractmethod
    def get_user_from_token(self, token: str) -> CurrentUser:
        """Validate and decode a bearer token into a CurrentUser domain object."""
        pass

    @abstractmethod
    def refresh_token(self, refresh_token: str) -> AuthSessionResponse:
        """Exchange a valid refresh token for a fresh access token."""
        pass
