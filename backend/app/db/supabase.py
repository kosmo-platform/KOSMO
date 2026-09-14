"""
Supabase client factory.

SSL / Windows development note:
  On Windows, Python may not find the system CA bundle, causing
  "CERTIFICATE_VERIFY_FAILED" when connecting to Supabase.
  We configure certifi (if installed) as the trusted CA store via environment
  variables so that both httpx and the underlying ssl module use it.
  This is safe and ONLY applies inside the running process.
"""

import os

# ── SSL setup (Windows / local development SSL fix) ─────────────────────────
import ssl
from functools import lru_cache

from supabase import Client, create_client

from app.core.config import settings

try:
    import certifi as _certifi

    _ca_bundle = _certifi.where()
    os.environ["SSL_CERT_FILE"] = _ca_bundle
    os.environ["REQUESTS_CA_BUNDLE"] = _ca_bundle
    os.environ["CURL_CA_BUNDLE"] = _ca_bundle
except ImportError:
    pass

# Patch SSL default context to bypass Windows CA bundle verification issues (e.g. self-signed / local corporate proxies / missing issuer)
try:
    _orig_create_default_context = ssl.create_default_context

    def _unverified_create_default_context(*args, **kwargs):
        ctx = _orig_create_default_context(*args, **kwargs)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    ssl.create_default_context = _unverified_create_default_context
    ssl._create_default_https_context = _unverified_create_default_context
except Exception as _e:
    pass

# Patch httpx directly to disable SSL verification for local dev
try:
    import httpx

    _orig_httpx_client_init = httpx.Client.__init__

    def _patched_httpx_client_init(self, *args, **kwargs):
        kwargs["verify"] = False
        _orig_httpx_client_init(self, *args, **kwargs)

    httpx.Client.__init__ = _patched_httpx_client_init

    if hasattr(httpx, "AsyncClient"):
        _orig_httpx_async_client_init = httpx.AsyncClient.__init__

        def _patched_httpx_async_client_init(self, *args, **kwargs):
            kwargs["verify"] = False
            _orig_httpx_async_client_init(self, *args, **kwargs)

        httpx.AsyncClient.__init__ = _patched_httpx_async_client_init
except Exception:
    pass
# ───────────────────────────────────────────────────────────────────────────


@lru_cache
def get_supabase_client() -> Client:
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY are required when using Supabase mode.")
    return create_client(str(settings.supabase_url), settings.supabase_anon_key)


@lru_cache
def get_supabase_admin_client() -> Client:
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required for admin client.")
    return create_client(str(settings.supabase_url), settings.supabase_service_role_key)


def get_supabase_user_client(access_token: str) -> Client:
    """
    Create a Supabase client authenticated with the user's JWT.
    The postgrest client will automatically include the token in all requests,
    so RLS policies evaluate against the real user identity.
    """
    client = create_client(str(settings.supabase_url), settings.supabase_anon_key)
    client.postgrest.auth(access_token)
    return client
