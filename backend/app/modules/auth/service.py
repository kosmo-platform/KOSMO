from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import text

from app.core.errors import http_error
from app.db.session import get_sync_session
from app.db.supabase import get_supabase_client
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import Profile
from app.modules.auth.schemas import (
    AuthSessionResponse,
    LoginRequest,
    ProfileResponse,
    RegisterRequest,
)


class AuthService:
    def __init__(self) -> None:
        self.auth_client = get_supabase_client()

    def register(self, payload: RegisterRequest) -> AuthSessionResponse:
        try:
            response = self.auth_client.auth.sign_up(
                {
                    "email": payload.email,
                    "password": payload.password,
                    "options": {"data": {"display_name": payload.display_name}},
                }
            )
        except Exception as exc:
            raise http_error(f"Could not register user: {exc}", status_code=400) from exc

        if response.user is None:
            raise http_error("Registration did not return a user", status_code=400)

        profile = self._upsert_profile(
            access_token=getattr(response.session, "access_token", ""),
            user_id=response.user.id,
            email=response.user.email,
            display_name=payload.display_name,
        )
        return self._session_response(response.session, profile)

    def login(self, payload: LoginRequest) -> AuthSessionResponse:
        try:
            response = self.auth_client.auth.sign_in_with_password(
                {"email": payload.email, "password": payload.password}
            )
        except Exception as exc:
            raise http_error("Invalid credentials", status_code=401) from exc

        if response.user is None:
            raise http_error("Invalid credentials", status_code=401)

        profile = self.get_profile(
            CurrentUser(
                id=response.user.id,
                email=response.user.email,
                access_token=getattr(response.session, "access_token", ""),
            )
        )
        return self._session_response(response.session, profile)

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
            access_token=current_user.access_token,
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
        access_token: str,
        user_id: str,
        email: str | None,
        display_name: str,
    ) -> ProfileResponse:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            # Sincronizar usuario en auth.users para satisfacer la llave foránea en profiles (PostgreSQL local / Docker)
            try:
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
                        "meta": f'{{"name": "{display_name or ""}"}}',
                    },
                )
            except Exception:
                pass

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

    @staticmethod
    def _session_response(session: object | None, profile: ProfileResponse) -> AuthSessionResponse:
        return AuthSessionResponse(
            access_token=getattr(session, "access_token", None),
            refresh_token=getattr(session, "refresh_token", None),
            expires_in=getattr(session, "expires_in", None),
            user=profile,
        )
