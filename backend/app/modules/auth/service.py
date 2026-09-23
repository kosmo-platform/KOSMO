from __future__ import annotations

import contextlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import text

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
            prof = session.get(Profile, user_uuid)
            if prof:
                return ProfileResponse(
                    id=str(prof.id),
                    email=prof.email,
                    display_name=prof.display_name,
                    avatar_url=prof.avatar_url,
                    role=prof.role,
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
            prof = session.get(Profile, user_uuid)
            if not prof:
                raise http_error("Profile not found", status_code=404)
            prof.display_name = display_name.strip()
            prof.updated_at = datetime.now(UTC)
            session.flush()
            return ProfileResponse(
                id=str(prof.id),
                email=prof.email,
                display_name=prof.display_name,
                avatar_url=prof.avatar_url,
                role=prof.role,
            )

    def _upsert_profile(
        self,
        user_id: str,
        email: str | None,
        display_name: str,
    ) -> ProfileResponse:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            # Sync shadow user in auth.users if auth schema exists (compat with Supabase/Docker legacy)
            with contextlib.suppress(Exception):
                session.execute(
                    text(
                        """
                        INSERT INTO auth.users (id, email, raw_user_meta_data)
                        VALUES (:id, :email, CAST(:meta AS jsonb))
                        ON CONFLICT (id) DO NOTHING
                        """
                    ),
                    {
                        "id": user_uuid,
                        "email": email or f"{user_id}@kosmo.local",
                        "meta": json.dumps({"name": display_name or ""}),
                    },
                )

            prof = session.get(Profile, user_uuid)
            if prof:
                prof.email = email or prof.email
                prof.display_name = display_name or prof.display_name
                prof.updated_at = datetime.now(UTC)
            else:
                prof = Profile(
                    id=user_uuid,
                    email=email,
                    display_name=display_name,
                    role="user",
                )
                session.add(prof)
            session.flush()

            return ProfileResponse(
                id=str(prof.id),
                email=prof.email,
                display_name=prof.display_name,
                avatar_url=prof.avatar_url,
                role=prof.role,
            )
