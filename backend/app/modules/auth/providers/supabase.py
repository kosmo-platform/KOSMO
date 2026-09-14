from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import text

from app.core.errors import http_error
from app.db.session import get_sync_session
from app.db.supabase import get_supabase_client
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import Profile
from app.modules.auth.providers.base import BaseAuthProvider
from app.modules.auth.schemas import (
    AuthSessionResponse,
    LoginRequest,
    ProfileResponse,
    RegisterRequest,
)


class SupabaseAuthProvider(BaseAuthProvider):
    """
    Supabase GoTrue cloud authentication provider.
    Delegates user registration, password verification and token issuing to Supabase Auth.
    """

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

        profile = self._upsert_profile(
            access_token=getattr(response.session, "access_token", ""),
            user_id=response.user.id,
            email=response.user.email,
            display_name=response.user.email.split("@")[0] if response.user.email else "Usuario",
        )
        return self._session_response(response.session, profile)

    def get_user_from_token(self, token: str) -> CurrentUser:
        try:
            response = self.auth_client.auth.get_user(token)
            user = response.user
            if user is None:
                raise http_error("Invalid or expired token", status_code=401)
            return CurrentUser(id=user.id, email=user.email, access_token=token)
        except Exception as exc:
            raise http_error("Invalid or expired token", status_code=401) from exc

    def refresh_token(self, refresh_token: str) -> AuthSessionResponse:
        try:
            response = self.auth_client.auth.refresh_session(refresh_token)
            if not response.user or not response.session:
                raise http_error("Could not refresh session", status_code=401)

            profile = self._upsert_profile(
                access_token=response.session.access_token,
                user_id=response.user.id,
                email=response.user.email,
                display_name=response.user.email.split("@")[0] if response.user.email else "Usuario",
            )
            return self._session_response(response.session, profile)
        except Exception as exc:
            raise http_error(f"Failed to refresh session: {exc}", status_code=401) from exc

    def _upsert_profile(
        self,
        access_token: str,
        user_id: str,
        email: str | None,
        display_name: str,
    ) -> ProfileResponse:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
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
