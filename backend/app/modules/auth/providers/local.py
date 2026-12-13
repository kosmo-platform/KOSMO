from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from sqlalchemy import select

from app.core.config import settings
from app.core.errors import http_error
from app.db.session import get_sync_session
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.models import Profile, User
from app.modules.auth.providers.base import BaseAuthProvider
from app.modules.auth.schemas import (
    AuthSessionResponse,
    LoginRequest,
    ProfileResponse,
    RegisterRequest,
)

logger = logging.getLogger(__name__)


class LocalAuthProvider(BaseAuthProvider):
    """
    Self-contained, database-backed authentication provider.
    Uses bcrypt for secure password hashing and signed HS256 JWTs for sessions.
    Zero external cloud dependencies — 100% autonomous and privacy-preserving.
    """

    def register(self, payload: RegisterRequest) -> AuthSessionResponse:
        email = payload.email.lower().strip()
        try:
            with get_sync_session() as session:
                existing_user = session.execute(
                    select(User).where(User.email == email)
                ).scalar_one_or_none()

                if existing_user:
                    raise http_error(
                        "Este correo electrónico ya se encuentra registrado. Por favor, inicia sesión.",
                        status_code=400,
                    )

                existing_profile = session.execute(
                    select(Profile).where(Profile.email == email)
                ).scalar_one_or_none()

                hashed_password = bcrypt.hashpw(
                    payload.password.encode("utf-8"), bcrypt.gensalt()
                ).decode("utf-8")

                if existing_profile:
                    # User profile exists from previous sessions: adopt ID to preserve their projects
                    user_id = existing_profile.id
                    user = User(
                        id=user_id,
                        email=email,
                        hashed_password=hashed_password,
                        role=existing_profile.role or "user",
                        is_active=True,
                    )
                    session.add(user)
                    if payload.display_name.strip():
                        existing_profile.display_name = payload.display_name.strip()
                    profile = existing_profile
                else:
                    user_id = uuid.uuid4()
                    user = User(
                        id=user_id,
                        email=email,
                        hashed_password=hashed_password,
                        role="user",
                        is_active=True,
                    )
                    session.add(user)

                    profile = Profile(
                        id=user_id,
                        email=email,
                        display_name=payload.display_name.strip() or email.split("@")[0],
                        role="user",
                    )
                    session.add(profile)

                session.flush()

                access_token, expires_in = self._generate_access_token(user_id, email, user.role, user.token_version)
                refresh_token = self._generate_refresh_token(user_id, email, user.token_version)

                return AuthSessionResponse(
                    access_token=access_token,
                    refresh_token=refresh_token,
                    expires_in=expires_in,
                    user=ProfileResponse(
                        id=str(profile.id),
                        email=profile.email,
                        display_name=profile.display_name,
                        avatar_url=profile.avatar_url,
                        role=profile.role,
                    ),
                )
        except Exception as exc:
            if hasattr(exc, "status_code"):
                raise
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise http_error(
                    "Este correo electrónico ya se encuentra registrado. Por favor, inicia sesión.",
                    status_code=400,
                ) from exc
            logger.error("[LocalAuthProvider.register] Error al registrar cuenta: %s", exc)
            raise http_error("Error al registrar cuenta. Verifica los datos ingresados.", status_code=400) from exc

    def login(self, payload: LoginRequest) -> AuthSessionResponse:
        email = payload.email.lower().strip()
        with get_sync_session() as session:
            user = session.execute(
                select(User).where(User.email == email)
            ).scalar_one_or_none()

            if not user or not user.hashed_password:
                raise http_error("invalid_credentials", status_code=401)

            if not bcrypt.checkpw(payload.password.encode("utf-8"), user.hashed_password.encode("utf-8")):
                raise http_error("invalid_credentials", status_code=401)

            if not user.is_active:
                raise http_error("account_deactivated", status_code=403)

            profile = session.get(Profile, user.id)
            if not profile:
                profile = Profile(
                    id=user.id,
                    email=user.email,
                    display_name=user.email.split("@")[0],
                    role=user.role,
                )
                session.add(profile)
                session.flush()

            access_token, expires_in = self._generate_access_token(user.id, user.email, user.role, user.token_version)
            refresh_token = self._generate_refresh_token(user.id, user.email, user.token_version)

            return AuthSessionResponse(
                access_token=access_token,
                refresh_token=refresh_token,
                expires_in=expires_in,
                user=ProfileResponse(
                    id=str(profile.id),
                    email=profile.email,
                    display_name=profile.display_name,
                    avatar_url=profile.avatar_url,
                    role=profile.role,
                ),
            )

    def get_user_from_token(self, token: str) -> CurrentUser:
        try:
            payload = jwt.decode(
                token,
                settings.jwt_secret_key,
                algorithms=[settings.jwt_algorithm],
            )
            if payload.get("type") != "access":
                raise http_error("Tipo de token inválido para autorización.", status_code=401)

            user_id = payload.get("sub")
            if not user_id:
                raise http_error("Token sin identificador de usuario válido.", status_code=401)

            with get_sync_session() as session:
                user = session.get(User, uuid.UUID(str(user_id)))
                if (
                    not user
                    or not user.is_active
                    or int(payload.get("ver", 0)) != int(user.token_version or 0)
                ):
                    raise http_error("Usuario no encontrado o sesión revocada.", status_code=401)

            return CurrentUser(
                id=str(user_id),
                email=payload.get("email"),
                access_token=token,
            )
        except jwt.ExpiredSignatureError as exc:
            raise http_error("session_expired", status_code=401) from exc
        except jwt.InvalidTokenError as exc:
            raise http_error("unauthorized_token", status_code=401) from exc

    def refresh_token(self, refresh_token: str) -> AuthSessionResponse:
        try:
            payload = jwt.decode(
                refresh_token,
                settings.jwt_secret_key,
                algorithms=[settings.jwt_algorithm],
            )
            if payload.get("type") != "refresh":
                raise http_error("Tipo de token no válido para renovación de sesión.", status_code=401)

            user_uuid = uuid.UUID(payload["sub"])
            with get_sync_session() as session:
                user = session.get(User, user_uuid)
                if not user or not user.is_active:
                    raise http_error("Usuario no encontrado o cuenta desactivada.", status_code=401)
                if int(payload.get("ver", 0)) != int(user.token_version or 0):
                    raise http_error("Refresh token revocado.", status_code=401)

                profile = session.get(Profile, user_uuid)
                if not profile:
                    profile = Profile(
                        id=user.id,
                        email=user.email,
                        display_name=user.email.split("@")[0],
                        role=user.role,
                    )
                    session.add(profile)
                    session.flush()

                user.token_version += 1
                session.flush()
                new_access_token, expires_in = self._generate_access_token(
                    user.id, user.email, user.role, user.token_version
                )
                new_refresh_token = self._generate_refresh_token(
                    user.id, user.email, user.token_version
                )

                return AuthSessionResponse(
                    access_token=new_access_token,
                    refresh_token=new_refresh_token,
                    expires_in=expires_in,
                    user=ProfileResponse(
                        id=str(profile.id),
                        email=profile.email,
                        display_name=profile.display_name,
                        avatar_url=profile.avatar_url,
                        role=profile.role,
                    ),
                )
        except jwt.PyJWTError as exc:
            raise http_error("Token de actualización inválido o expirado.", status_code=401) from exc

    @staticmethod
    def _generate_access_token(
        user_id: uuid.UUID, email: str, role: str, token_version: int = 0
    ) -> tuple[str, int]:
        expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
        exp = datetime.now(UTC) + expires_delta
        payload = {
            "sub": str(user_id),
            "email": email,
            "role": role,
            "type": "access",
            "ver": int(token_version or 0),
            "exp": exp,
            "iat": datetime.now(UTC),
        }
        token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
        return token, int(expires_delta.total_seconds())

    @staticmethod
    def _generate_refresh_token(user_id: uuid.UUID, email: str, token_version: int = 0) -> str:
        expires_delta = timedelta(days=settings.refresh_token_expire_days)
        payload = {
            "sub": str(user_id),
            "email": email,
            "type": "refresh",
            "ver": int(token_version or 0),
            "exp": datetime.now(UTC) + expires_delta,
            "iat": datetime.now(UTC),
        }
        return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
