import base64
import json
import time
from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import http_error

bearer_scheme = HTTPBearer(auto_error=False)

# In-memory cache for user tokens: token -> (user_id, email, expire_time)
_TOKEN_CACHE: dict[str, tuple[str, str | None, float]] = {}


def _jwt_exp_timestamp(token: str) -> float | None:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return None
        payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
        exp = payload.get("exp")
        return float(exp) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


@dataclass(frozen=True)
class CurrentUser:
    id: str
    email: str | None
    access_token: str


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise http_error("Missing bearer token", status_code=401)

    token = credentials.credentials
    now = time.time()

    # Check cache first to prevent repeated token verification on parallel queries
    cached = _TOKEN_CACHE.get(token)
    if cached and cached[2] > now:
        return CurrentUser(id=cached[0], email=cached[1], access_token=token)

    try:
        from app.modules.auth.providers.factory import get_auth_provider

        user = get_auth_provider().get_user_from_token(token)

        # Cache for 60 seconds, bounded by JWT exp claim when present
        token_exp = _jwt_exp_timestamp(token)
        cache_until = min(now + 60, token_exp) if token_exp is not None else now + 60
        if cache_until > now:
            _TOKEN_CACHE[token] = (user.id, user.email, cache_until)

        # Cleanup stale cache entries if cache grows
        if len(_TOKEN_CACHE) > 500:
            stale = [k for k, v in list(_TOKEN_CACHE.items()) if v[2] <= now]
            for k in stale:
                _TOKEN_CACHE.pop(k, None)
            if len(_TOKEN_CACHE) > 1000:
                for k in list(_TOKEN_CACHE.keys())[:200]:
                    _TOKEN_CACHE.pop(k, None)

        return user
    except Exception as exc:
        print(f"[get_current_user] Auth validation failed: {exc}", flush=True)
        raise http_error("Invalid or expired token", status_code=401) from exc
