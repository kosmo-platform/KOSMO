from functools import lru_cache

from app.core.config import settings
from app.modules.auth.providers.base import BaseAuthProvider
from app.modules.auth.providers.local import LocalAuthProvider
from app.modules.auth.providers.supabase import SupabaseAuthProvider


@lru_cache
def get_auth_provider() -> BaseAuthProvider:
    """Factory function returning the active BaseAuthProvider strategy."""
    provider_name = (settings.auth_provider or "local").lower().strip()
    if provider_name == "supabase":
        return SupabaseAuthProvider()
    return LocalAuthProvider()
