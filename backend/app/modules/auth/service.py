from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.errors import http_error
from app.db.session import get_sync_session
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import Profile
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
        """Fetch profile from DB via SQLAlchemy. Falls back to upsert if row is missing."""
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            profile = session.get(Profile, user_uuid)
            if profile:
                return ProfileResponse(
                    id=str(profile.id),
                    email=profile.email,
                    display_name=profile.display_name,
                    avatar_url=profile.avatar_url,
                    role=profile.role,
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
            profile = session.get(Profile, user_uuid)
            if not profile:
                raise http_error("profile_not_found", status_code=404)
            profile.display_name = display_name.strip()
            profile.updated_at = datetime.now(UTC)
            session.flush()
            return ProfileResponse(
                id=str(profile.id),
                email=profile.email,
                display_name=profile.display_name,
                avatar_url=profile.avatar_url,
                role=profile.role,
            )

    def _upsert_profile(
        self,
        user_id: str,
        email: str | None,
        display_name: str,
    ) -> ProfileResponse:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            profile = session.get(Profile, user_uuid)
            if profile:
                profile.email = email or profile.email
                profile.display_name = display_name or profile.display_name
                profile.updated_at = datetime.now(UTC)
            else:
                profile = Profile(
                    id=user_uuid,
                    email=email,
                    display_name=display_name,
                    role="user",
                )
                session.add(profile)
            session.flush()

            return ProfileResponse(
                id=str(profile.id),
                email=profile.email,
                display_name=profile.display_name,
                avatar_url=profile.avatar_url,
                role=profile.role,
            )
