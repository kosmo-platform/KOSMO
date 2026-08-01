import time
from dataclasses import dataclass

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import http_error
from app.db.supabase import get_supabase_client

bearer_scheme = HTTPBearer(auto_error=False)

# In-memory cache for user tokens: token -> (user_id, email, expire_time)
_TOKEN_CACHE: dict[str, tuple[str, str | None, float]] = {}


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

    # Check cache first to prevent hammering Supabase Auth on parallel queries
    cached = _TOKEN_CACHE.get(token)
    if cached and cached[2] > now:
        return CurrentUser(id=cached[0], email=cached[1], access_token=token)

    try:
        response = get_supabase_client().auth.get_user(token)
        user = response.user
        if user is None:
            raise http_error("Invalid or expired token", status_code=401)

        # Cache for 60 seconds
        _TOKEN_CACHE[token] = (user.id, user.email, now + 60)

        # Cleanup stale cache entries if cache grows
        if len(_TOKEN_CACHE) > 500:
            stale = [k for k, v in _TOKEN_CACHE.items() if v[2] <= now]
            for k in stale:
                _TOKEN_CACHE.pop(k, None)

        return CurrentUser(id=user.id, email=user.email, access_token=token)
    except Exception as exc:
        print(f"[get_current_user] Auth validation failed: {exc}", flush=True)
        raise http_error("Invalid or expired token", status_code=401) from exc
