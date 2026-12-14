from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.errors import http_error
from app.db.session import get_sync_session
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import User
from app.modules.auth.providers.factory import get_auth_provider
from app.modules.auth.schemas import (
    AuthSessionResponse,
    LoginRequest,
    ProfileResponse,
    RegisterRequest,
)


class AuthService:
    def __init__(self) -> None:
        self.provider = get_auth_provider()

    def register(self, payload: RegisterRequest) -> AuthSessionResponse:
        return self.provider.register(payload)

    def login(self, payload: LoginRequest) -> AuthSessionResponse:
        return self.provider.login(payload)

    def refresh_token(self, refresh_token: str) -> AuthSessionResponse:
        return self.provider.refresh_token(refresh_token)

    def get_profile(self, current_user: CurrentUser) -> ProfileResponse:
        """Fetch user profile from public.users via SQLAlchemy."""
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            user = session.get(User, user_uuid)
            if user:
                return ProfileResponse(
                    id=str(user.id),
                    email=user.email,
                    display_name=user.display_name or (user.email.split("@")[0] if user.email else "Usuario"),
                    avatar_url=user.avatar_url,
                    role=user.role,
                )

        return self._upsert_profile(
            user_id=current_user.id,
            email=current_user.email,
            display_name=(
                current_user.email.split("@")[0] if current_user.email else "Usuario"
            ),
        )

    def update_profile(self, current_user: CurrentUser, display_name: str) -> ProfileResponse:
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            user = session.get(User, user_uuid)
            if not user:
                raise http_error("profile_not_found", status_code=404)
            user.display_name = display_name.strip()
            user.updated_at = datetime.now(UTC)
            session.flush()
            return ProfileResponse(
                id=str(user.id),
                email=user.email,
                display_name=user.display_name,
                avatar_url=user.avatar_url,
                role=user.role,
            )

    def _upsert_profile(
        self,
        user_id: str,
        email: str | None,
        display_name: str,
    ) -> ProfileResponse:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            user = session.get(User, user_uuid)
            if user:
                user.email = email or user.email
                user.display_name = display_name or user.display_name
                user.updated_at = datetime.now(UTC)
            else:
                user = User(
                    id=user_uuid,
                    email=email or f"{user_uuid}@local.invalid",
                    hashed_password="",
                    display_name=display_name,
                    role="user",
                    is_active=True,
                )
                session.add(user)
            session.flush()

            return ProfileResponse(
                id=str(user.id),
                email=user.email,
                display_name=user.display_name,
                avatar_url=user.avatar_url,
                role=user.role,
            )
