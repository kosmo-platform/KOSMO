from functools import lru_cache

from app.modules.auth.providers.base import BaseAuthProvider
from app.modules.auth.providers.local import LocalAuthProvider


@lru_cache
def get_auth_provider() -> BaseAuthProvider:
    """Factory function returning the active BaseAuthProvider strategy (PostgreSQL Local Auth)."""
    return LocalAuthProvider()
