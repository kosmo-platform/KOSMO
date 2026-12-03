from __future__ import annotations

import contextlib
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.catalog import ProviderCatalogService, get_model_adapter
from app.core.crypto import decrypt_keys, encrypt_keys, mask_key
from app.core.errors import http_error
from app.core.provider_catalog import (
    LLM_PROVIDERS,
    default_model_for,
    opencode_default_model_for,
)
from app.db.session import get_sync_session
from app.modules.agents.config_service import DEFAULT_CONFIGS
from app.modules.agents.models import AgentConfig
from app.modules.api_keys.models import ApiKey

PROVIDER_TEST_CONFIG: dict[str, dict] = {
    "openai": {
        "url": "https://api.openai.com/v1/models",
        "headers": lambda key: {"Authorization": f"Bearer {key}"},
    },
    "google": {
        "url": "https://generativelanguage.googleapis.com/v1beta/models",
        "params": lambda key: {"key": key, "pageSize": 1},
    },
    "anthropic": {
        "url": "https://api.anthropic.com/v1/models",
        "headers": lambda key: {
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        },
        "params": lambda key: {"limit": 1},
    },
    "deepseek": {
        "url": "https://api.deepseek.com/v1/models",
        "headers": lambda key: {"Authorization": f"Bearer {key}"},
    },
    "github": {
        "url": "https://api.github.com/user",
        "headers": lambda key: {
            "Authorization": f"Bearer {key}",
            "Accept": "application/vnd.github.v3+json",
        },
    },
}

VALID_PROVIDERS = frozenset(PROVIDER_TEST_CONFIG.keys())
_STALE_MODEL_SYNC_LOCK = threading.Lock()
_STALE_MODEL_SYNC_INFLIGHT: set[str] = set()


def _refresh_provider_models_async(provider: str, key: str) -> None:
    """Refresca en segundo plano modelos deprecados/nuevos cuando supera el TTL."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    with _STALE_MODEL_SYNC_LOCK:
        if provider in _STALE_MODEL_SYNC_INFLIGHT:
            return
        _STALE_MODEL_SYNC_INFLIGHT.add(provider)

    def _worker() -> None:
        try:
            _test_provider_key(provider, key)
        except Exception:
            pass
        finally:
            with _STALE_MODEL_SYNC_LOCK:
                _STALE_MODEL_SYNC_INFLIGHT.discard(provider)

    threading.Thread(
        target=_worker,
        name=f"kosmo-sync-models-{provider}",
        daemon=True,
    ).start()


def _test_provider_key(
    provider: str,
    key: str,
    *,
    sync_catalog: bool = True,
) -> tuple[bool, str | None]:
    p = (provider or "").strip().lower()
    adapter = get_model_adapter(p)

    if adapter:
        req_cfg = adapter.build_request(key)
        url = req_cfg.url
        headers = req_cfg.headers
        params = req_cfg.params
    else:
        config = PROVIDER_TEST_CONFIG.get(p)
        if config is None:
            return False, f"Proveedor desconocido: {provider}"
        headers = config.get("headers", lambda k: {})(key)
        params = config.get("params", lambda k: {})(key)
        url = config["url"]

    try:
        response = httpx.get(url, headers=headers, params=params, timeout=15.0)
        if response.status_code == 200:
            if adapter and sync_catalog:
                try:
                    payload = response.json()
                    discovered = adapter.parse_models(payload)
                    if discovered:
                        # Nunca desactivar modelos globalmente en un entorno multi-tenant desde una única API key.
                        ProviderCatalogService.sync_provider_models(
                            p,
                            discovered,
                            deactivate_missing=False,
                        )
                except Exception as parse_exc:
                    import logging
                    logging.getLogger(__name__).warning("[api_keys] Error parseando modelos para %s: %s", p, parse_exc)
            return True, None
        detail = ""
        try:
            body = response.json()
            err_dict = body.get("error") if isinstance(body.get("error"), dict) else body
            if isinstance(err_dict, dict) and err_dict.get("message"):
                detail = str(err_dict.get("message"))
            else:
                from app.modules.agents.llm_errors import normalize_llm_error
                norm = normalize_llm_error(str(body), provider=provider)
                detail = norm.get("technical_detail") or norm.get("description_es") or ""
        except Exception:
            from app.modules.agents.llm_errors import normalize_llm_error
            norm = normalize_llm_error(response.text[:300], provider=provider)
            detail = norm.get("technical_detail") or norm.get("description_es") or ""
        return False, detail or f"HTTP {response.status_code}"
    except httpx.TimeoutException:
        return False, "Timeout al conectar con el proveedor"
    except Exception as exc:
        from app.modules.agents.llm_errors import normalize_llm_error
        norm = normalize_llm_error(exc, provider=provider)
        return False, norm.get("description_es") or str(exc)


class ApiKeysService:
    SLOTS = tuple(DEFAULT_CONFIGS)

    @staticmethod
    def _locked_record(session, user_uuid: uuid.UUID) -> ApiKey:
        # Serialize first-key creation as well as subsequent updates per tenant.
        insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
        session.execute(insert(ApiKey).values(user_id=user_uuid, encrypted_keys="").on_conflict_do_nothing(index_elements=["user_id"]))
        return session.get(ApiKey, user_uuid, with_for_update=True)

    def get_keys(self, access_token: str, user_id: str) -> dict[str, str]:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            record = session.get(ApiKey, user_uuid)
            if not record or not record.encrypted_keys:
                return {}
            keys = decrypt_keys(record.encrypted_keys, user_id=user_id)

            from sqlalchemy import func

            from app.core.catalog.models import ProviderModel
            from app.core.config import settings

            ttl = max(300, int(settings.pricing_cache_ttl_seconds))
            stale_cutoff = datetime.now(UTC) - timedelta(seconds=ttl)
            for p, k in keys.items():
                if p in LLM_PROVIDERS and k and k.strip():
                    count = (
                        session.query(ProviderModel)
                        .filter(
                            ProviderModel.provider == p,
                            ProviderModel.is_active.is_(True),
                        )
                        .count()
                    )
                    if count == 0:
                        with contextlib.suppress(Exception):
                            _test_provider_key(p, k)
                    else:
                        latest_sync = (
                            session.query(func.max(ProviderModel.last_synced_at))
                            .filter(
                                ProviderModel.provider == p,
                                ProviderModel.is_active.is_(True),
                            )
                            .scalar()
                        )
                        if isinstance(latest_sync, datetime):
                            sync_utc = (
                                latest_sync
                                if latest_sync.tzinfo is not None
                                else latest_sync.replace(tzinfo=UTC)
                            )
                            if sync_utc < stale_cutoff:
                                _refresh_provider_models_async(p, k)
            return keys

    def save_key(self, access_token: str, user_id: str, provider: str, key: str) -> dict[str, str]:
        if provider not in VALID_PROVIDERS:
            raise http_error(f"Proveedor no soportado: {provider}", status_code=400)

        ok, error = _test_provider_key(provider, key)
        if not ok:
            raise http_error(error or "API Key inválida", status_code=400)

        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            record = self._locked_record(session, user_uuid)
            current = decrypt_keys(record.encrypted_keys, user_id=user_id) if record and record.encrypted_keys else {}
            current[provider] = key
            ciphertext = encrypt_keys(current, user_id=user_id)
            if record:
                record.encrypted_keys = ciphertext
                record.updated_at = datetime.now(UTC)
            else:
                record = ApiKey(user_id=user_uuid, encrypted_keys=ciphertext)
                session.add(record)
            session.flush()

            # Only validated LLM credentials initialize missing global slots.
            # GitHub is an integration, and existing choices/prompts are preserved.
            if provider in LLM_PROVIDERS:
                model = default_model_for(provider)
                if model:
                    stmt = select(AgentConfig).where(AgentConfig.user_id == user_uuid)
                    existing_configs = {c.slot_key: c for c in session.execute(stmt).scalars().all()}

                    for slot in self.SLOTS:
                        slot_model = (
                            opencode_default_model_for(provider) or model
                            if slot == "code"
                            else model
                        )
                        if slot in existing_configs:
                            cfg = existing_configs[slot]
                            if cfg.provider and cfg.model:
                                continue
                            cfg.provider = provider
                            cfg.model = slot_model
                            cfg.updated_at = datetime.now(UTC)
                        else:
                            cfg = AgentConfig(
                                user_id=user_uuid,
                                slot_key=slot,
                                provider=provider,
                                model=slot_model,
                                system_prompt="",
                            )
                            session.add(cfg)

        return {p: mask_key(v) for p, v in current.items()}

    def delete_key(self, access_token: str, user_id: str, provider: str) -> dict[str, str]:
        if provider not in VALID_PROVIDERS:
            raise http_error("Proveedor no soportado", status_code=400)
        user_uuid = uuid.UUID(user_id)

        with get_sync_session() as session:
            record = self._locked_record(session, user_uuid)
            current = decrypt_keys(record.encrypted_keys, user_id=user_id) if record and record.encrypted_keys else {}
            current[provider] = ""
            ciphertext = encrypt_keys(current, user_id=user_id) if any(current.values()) else ""
            if record:
                record.encrypted_keys = ciphertext
                record.updated_at = datetime.now(UTC)
            else:
                record = ApiKey(user_id=user_uuid, encrypted_keys=ciphertext)
                session.add(record)
            session.flush()

            # Hook: Handle deleted key dependencies
            active_providers = [p for p, v in current.items() if v and p in LLM_PROVIDERS]
            fallback_provider = active_providers[0] if active_providers else None
            fallback_model = default_model_for(fallback_provider) if fallback_provider else ""

            stmt = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.provider == provider,
            )
            affected = list(session.execute(stmt).scalars().all())

            if fallback_provider:
                for cfg in affected:
                    base_slot = cfg.slot_key.rsplit(".", 1)[-1]
                    cfg.provider = fallback_provider
                    cfg.model = (
                        opencode_default_model_for(fallback_provider) or fallback_model
                        if base_slot == "code"
                        else fallback_model
                    )
                    cfg.updated_at = datetime.now(UTC)
            else:
                for cfg in affected:
                    cfg.provider = ""
                    cfg.model = ""
                    cfg.updated_at = datetime.now(UTC)

        return {p: mask_key(v) for p, v in current.items()}

    def test_key(self, provider: str, key: str) -> tuple[bool, str | None]:
        if provider not in VALID_PROVIDERS:
            return False, f"Proveedor no soportado: {provider}"
        return _test_provider_key(provider, key, sync_catalog=False)

    def test_saved_key(
        self, access_token: str, user_id: str, provider: str
    ) -> tuple[bool, str | None]:
        current = self.get_keys(access_token, user_id)
        key = current.get(provider, "")
        if not key:
            return False, "No hay API Key guardada para este proveedor"
        return _test_provider_key(provider, key)

    def reveal_key(self, access_token: str, user_id: str, provider: str) -> str:
        current = self.get_keys(access_token, user_id)
        key = current.get(provider, "")
        if not key:
            raise http_error("No hay API Key guardada para este proveedor", status_code=404)
        return key

    @staticmethod
    def warm_provider_catalog_from_saved_keys() -> int:
        """Sincroniza `provider_models` al arrancar usando claves ya guardadas en cuentas existentes."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return 0
        from sqlalchemy import func

        from app.core.catalog.models import ProviderModel
        from app.core.config import settings

        ttl = max(300, int(settings.pricing_cache_ttl_seconds))
        stale_cutoff = datetime.now(UTC) - timedelta(seconds=ttl)
        needed: set[str] = set()
        account_rows: list[tuple[str, str]] = []
        with get_sync_session() as session:
            for p in LLM_PROVIDERS:
                latest_sync = (
                    session.query(func.max(ProviderModel.last_synced_at))
                    .filter(
                        ProviderModel.provider == p,
                        ProviderModel.is_active.is_(True),
                    )
                    .scalar()
                )
                if latest_sync is None:
                    needed.add(p)
                else:
                    sync_utc = (
                        latest_sync
                        if latest_sync.tzinfo is not None
                        else latest_sync.replace(tzinfo=UTC)
                    )
                    if sync_utc < stale_cutoff:
                        needed.add(p)
            if needed:
                for row in session.scalars(select(ApiKey)).all():
                    if row.encrypted_keys:
                        account_rows.append((str(row.user_id), row.encrypted_keys))

        synced = 0
        for uid, ciphertext in account_rows:
            if not needed:
                break
            with contextlib.suppress(Exception):
                user_keys = decrypt_keys(ciphertext, user_id=uid)
                for p in list(needed):
                    key = (user_keys.get(p) or "").strip()
                    if not key:
                        continue
                    ok, _ = _test_provider_key(p, key, sync_catalog=True)
                    if ok:
                        needed.discard(p)
                        synced += 1
        return synced
