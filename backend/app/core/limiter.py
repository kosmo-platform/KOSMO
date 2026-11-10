"""Centralized Rate Limiting for KOSMO API.

Provides sliding-window rate limiting per IP (for unauthenticated routes)
and per User ID / Token (for authenticated routes).
Returns HTTP 429 Too Many Requests with Retry-After header when exceeded.
Zero external runtime dependencies required, with thread-safe sliding-window tracking.
"""
from __future__ import annotations

import functools
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, status


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key -> list of timestamps (seconds)
        self._history: dict[str, list[float]] = defaultdict(list)

    def is_allowed(self, key: str, max_requests: int, window_seconds: float) -> tuple[bool, int]:
        now = time.time()
        cutoff = now - window_seconds
        with self._lock:
            timestamps = self._history[key]
            # Prune expired timestamps
            valid = [t for t in timestamps if t > cutoff]
            self._history[key] = valid

            if len(self._history) > 500:
                self._prune_inactive_keys_locked(now)

            if len(valid) >= max_requests:
                earliest = valid[0]
                retry_after = max(1, int(earliest + window_seconds - now))
                return False, retry_after

            valid.append(now)
            return True, 0

    def _prune_inactive_keys_locked(self, now: float) -> None:
        keys_to_delete = [
            k for k, ts_list in self._history.items()
            if not any(t > now - 3600 for t in ts_list)
        ]
        for k in keys_to_delete:
            self._history.pop(k, None)

    def cleanup_old_keys(self) -> None:
        now = time.time()
        with self._lock:
            keys_to_delete = []
            for k, ts_list in self._history.items():
                active = [t for t in ts_list if t > now - 3600]
                if not active:
                    keys_to_delete.append(k)
                else:
                    self._history[k] = active
            for k in keys_to_delete:
                self._history.pop(k, None)


limiter_storage = SlidingWindowLimiter()


def _parse_rate_limit(rate_str: str) -> tuple[int, float]:
    """Parses expressions like '10/minute', '5/minute', '120/minute', '3/hour'."""
    parts = rate_str.strip().lower().split("/")
    count = int(parts[0])
    unit = parts[1] if len(parts) > 1 else "minute"

    if unit.startswith("sec"):
        window = 1.0
    elif unit.startswith("min"):
        window = 60.0
    elif unit.startswith("hour"):
        window = 3600.0
    elif unit.startswith("day"):
        window = 86400.0
    else:
        window = 60.0
    return count, window


def get_client_identifier(request: Request) -> str:
    """Extracts client identity: Bearer token prefix for logged-in users, otherwise client IP."""
    auth = request.headers.get("Authorization")
    if auth and auth.lower().startswith("bearer "):
        # Use first 32 chars of token as unique user identifier
        return f"user:{auth[7:39]}"
    # Check X-Forwarded-For if behind a reverse proxy (e.g. Nginx)
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
        return f"ip:{ip}"
    client = request.client
    return f"ip:{client.host}" if client else "ip:unknown"


def rate_limit(rate: str):
    """Decorator for FastAPI endpoint functions.

    Usage:
        @router.post("/login")
        @rate_limit("10/minute")
        def login(payload: LoginRequest):
            ...
    """
    max_req, window_sec = _parse_rate_limit(rate)

    def decorator(func: Callable[..., Any]):
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            # Locate Request object in kwargs or args
            request = kwargs.get("request")
            if request is None:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break
            if request:
                ident = get_client_identifier(request)
                key = f"{func.__name__}:{ident}"
                allowed, retry_after = limiter_storage.is_allowed(key, max_req, window_sec)
                if not allowed:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"Demasiadas peticiones. Por favor, espera {retry_after} segundos antes de reintentar.",
                        headers={"Retry-After": str(retry_after)},
                    )
            return await func(*args, **kwargs)

        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            request = kwargs.get("request")
            if request is None:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break
            if request:
                ident = get_client_identifier(request)
                key = f"{func.__name__}:{ident}"
                allowed, retry_after = limiter_storage.is_allowed(key, max_req, window_sec)
                if not allowed:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"Demasiadas peticiones. Por favor, espera {retry_after} segundos antes de reintentar.",
                        headers={"Retry-After": str(retry_after)},
                    )
            return func(*args, **kwargs)

        import inspect
        import typing

        # Resolve type hints in func's module context so FastAPI dependency injection never breaks
        try:
            resolved_hints = typing.get_type_hints(func)
            async_wrapper.__annotations__ = resolved_hints
            sync_wrapper.__annotations__ = resolved_hints
        except Exception:
            pass

        if inspect.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper

    return decorator
