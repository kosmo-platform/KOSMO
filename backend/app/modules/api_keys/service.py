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
    normalized_provider = (provider or "").strip().lower()
    adapter = get_model_adapter(normalized_provider)

    if adapter:
        adapter_request = adapter.build_request(key)
        url = adapter_request.url
        headers = adapter_request.headers
        params = adapter_request.params
    else:
        provider_config = PROVIDER_TEST_CONFIG.get(normalized_provider)
        if provider_config is None:
            return False, f"Proveedor desconocido: {provider}"
        headers = provider_config.get("headers", lambda _api_key: {})(key)
        params = provider_config.get("params", lambda _api_key: {})(key)
        url = provider_config["url"]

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
                            normalized_provider,
                            discovered,
                            deactivate_missing=False,
                        )
                except Exception as parse_error:
                    import logging
                    logging.getLogger(__name__).warning(
                        "[api_keys] Error parseando modelos para %s: %s",
                        normalized_provider,
                        parse_error,
                    )
            return True, None
        detail = ""
        try:
            body = response.json()
            error_payload = body.get("error") if isinstance(body.get("error"), dict) else body
            if isinstance(error_payload, dict) and error_payload.get("message"):
                detail = str(error_payload.get("message"))
            else:
                from app.modules.agents.llm_errors import normalize_llm_error
                normalized_error = normalize_llm_error(str(body), provider=provider)
                detail = normalized_error.get("technical_detail") or normalized_error.get("description_es") or ""
        except Exception:
            from app.modules.agents.llm_errors import normalize_llm_error
            normalized_error = normalize_llm_error(response.text[:300], provider=provider)
            detail = normalized_error.get("technical_detail") or normalized_error.get("description_es") or ""
        return False, detail or f"HTTP {response.status_code}"
    except httpx.TimeoutException:
        return False, "Timeout al conectar con el proveedor"
    except Exception as exc:
        from app.modules.agents.llm_errors import normalize_llm_error
        normalized_error = normalize_llm_error(exc, provider=provider)
        return False, normalized_error.get("description_es") or str(exc)


class ApiKeysService:
    SLOTS = tuple(DEFAULT_CONFIGS)

    @staticmethod
    def _locked_record(session, user_uuid: uuid.UUID) -> ApiKey:
        # Serialize first-key creation as well as subsequent updates per tenant.
        insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
        session.execute(insert(ApiKey).values(user_id=user_uuid, encrypted_keys="").on_conflict_do_nothing(index_elements=["user_id"]))
        return session.get(ApiKey, user_uuid, with_for_update=True)

    @staticmethod
    def _upsert_encrypted_keys_record(
        session,
        record: ApiKey | None,
        user_uuid: uuid.UUID,
        ciphertext: str,
    ) -> None:
        if record:
            record.encrypted_keys = ciphertext
            record.updated_at = datetime.now(UTC)
        else:
            session.add(ApiKey(user_id=user_uuid, encrypted_keys=ciphertext))
        session.flush()

    def get_keys(self, access_token: str, user_id: str) -> dict[str, str]:
        del access_token
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            record = session.get(ApiKey, user_uuid)
            if not record or not record.encrypted_keys:
                return {}
            keys = decrypt_keys(record.encrypted_keys, user_id=user_id)

            from sqlalchemy import func

            from app.core.catalog.models import ProviderModel
            from app.core.config import settings

            cache_ttl_seconds = max(300, int(settings.pricing_cache_ttl_seconds))
            stale_cutoff = datetime.now(UTC) - timedelta(seconds=cache_ttl_seconds)
            for provider_name, provider_key in keys.items():
                if provider_name in LLM_PROVIDERS and provider_key and provider_key.strip():
                    active_model_count = (
                        session.query(ProviderModel)
                        .filter(
                            ProviderModel.provider == provider_name,
                            ProviderModel.is_active.is_(True),
                        )
                        .count()
                    )
                    if active_model_count == 0:
                        with contextlib.suppress(Exception):
                            _test_provider_key(provider_name, provider_key)
                    else:
                        latest_sync = (
                            session.query(func.max(ProviderModel.last_synced_at))
                            .filter(
                                ProviderModel.provider == provider_name,
                                ProviderModel.is_active.is_(True),
                            )
                            .scalar()
                        )
                        if isinstance(latest_sync, datetime):
                            last_synced_utc = (
                                latest_sync
                                if latest_sync.tzinfo is not None
                                else latest_sync.replace(tzinfo=UTC)
                            )
                            if last_synced_utc < stale_cutoff:
                                _refresh_provider_models_async(provider_name, provider_key)
            return keys

    def save_key(self, access_token: str, user_id: str, provider: str, key: str) -> dict[str, str]:
        del access_token
        if provider not in VALID_PROVIDERS:
            raise http_error(f"Proveedor no soportado: {provider}", status_code=400)

        ok, error = _test_provider_key(provider, key)
        if not ok:
            raise http_error(error or "API Key inválida", status_code=400)

        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            record = self._locked_record(session, user_uuid)
            decrypted_keys = decrypt_keys(record.encrypted_keys, user_id=user_id) if record and record.encrypted_keys else {}
            decrypted_keys[provider] = key
            ciphertext = encrypt_keys(decrypted_keys, user_id=user_id)
            self._upsert_encrypted_keys_record(session, record, user_uuid, ciphertext)

            # Only validated LLM credentials initialize missing global slots.
            # GitHub is an integration, and existing choices/prompts are preserved.
            if provider in LLM_PROVIDERS:
                model = default_model_for(provider)
                if model:
                    stmt = select(AgentConfig).where(AgentConfig.user_id == user_uuid)
                    existing_configs = {config_entry.slot_key: config_entry for config_entry in session.execute(stmt).scalars().all()}

                    for slot in self.SLOTS:
                        slot_model = (
                            opencode_default_model_for(provider) or model
                            if slot == "code"
                            else model
                        )
                        if slot in existing_configs:
                            agent_config = existing_configs[slot]
                            if agent_config.provider and agent_config.model:
                                continue
                            agent_config.provider = provider
                            agent_config.model = slot_model
                            agent_config.updated_at = datetime.now(UTC)
                        else:
                            agent_config = AgentConfig(
                                user_id=user_uuid,
                                slot_key=slot,
                                provider=provider,
                                model=slot_model,
                                system_prompt="",
                            )
                            session.add(agent_config)

        return {
            provider_name: mask_key(secret_value)
            for provider_name, secret_value in decrypted_keys.items()
        }

    def delete_key(self, access_token: str, user_id: str, provider: str) -> dict[str, str]:
        del access_token
        if provider not in VALID_PROVIDERS:
            raise http_error("Proveedor no soportado", status_code=400)
        user_uuid = uuid.UUID(user_id)

        with get_sync_session() as session:
            record = self._locked_record(session, user_uuid)
            decrypted_keys = decrypt_keys(record.encrypted_keys, user_id=user_id) if record and record.encrypted_keys else {}
            decrypted_keys[provider] = ""
            ciphertext = encrypt_keys(decrypted_keys, user_id=user_id) if any(decrypted_keys.values()) else ""
            self._upsert_encrypted_keys_record(session, record, user_uuid, ciphertext)

            # Hook: Handle deleted key dependencies
            active_providers = [
                provider_name
                for provider_name, secret_value in decrypted_keys.items()
                if secret_value and provider_name in LLM_PROVIDERS
            ]
            fallback_provider = active_providers[0] if active_providers else None
            fallback_model = default_model_for(fallback_provider) if fallback_provider else ""

            stmt = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.provider == provider,
            )
            affected_configs = list(session.execute(stmt).scalars().all())

            if fallback_provider:
                for agent_config in affected_configs:
                    base_slot = agent_config.slot_key.rsplit(".", 1)[-1]
                    agent_config.provider = fallback_provider
                    agent_config.model = (
                        opencode_default_model_for(fallback_provider) or fallback_model
                        if base_slot == "code"
                        else fallback_model
                    )
                    agent_config.updated_at = datetime.now(UTC)
            else:
                for agent_config in affected_configs:
                    agent_config.provider = ""
                    agent_config.model = ""
                    agent_config.updated_at = datetime.now(UTC)

        return {
            provider_name: mask_key(secret_value)
            for provider_name, secret_value in decrypted_keys.items()
        }

    def test_key(self, provider: str, key: str) -> tuple[bool, str | None]:
        if provider not in VALID_PROVIDERS:
            return False, f"Proveedor no soportado: {provider}"
        return _test_provider_key(provider, key, sync_catalog=False)

    def test_saved_key(
        self, access_token: str, user_id: str, provider: str
    ) -> tuple[bool, str | None]:
        decrypted_keys = self.get_keys(access_token, user_id)
        key = decrypted_keys.get(provider, "")
        if not key:
            return False, "No hay API Key guardada para este proveedor"
        return _test_provider_key(provider, key)

    def reveal_key(self, access_token: str, user_id: str, provider: str) -> str:
        decrypted_keys = self.get_keys(access_token, user_id)
        key = decrypted_keys.get(provider, "")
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

        cache_ttl_seconds = max(300, int(settings.pricing_cache_ttl_seconds))
        stale_cutoff = datetime.now(UTC) - timedelta(seconds=cache_ttl_seconds)
        providers_needing_sync: set[str] = set()
        account_rows: list[tuple[str, str]] = []
        with get_sync_session() as session:
            for provider_name in LLM_PROVIDERS:
                latest_sync = (
                    session.query(func.max(ProviderModel.last_synced_at))
                    .filter(
                        ProviderModel.provider == provider_name,
                        ProviderModel.is_active.is_(True),
                    )
                    .scalar()
                )
                if latest_sync is None:
                    providers_needing_sync.add(provider_name)
                else:
                    last_synced_utc = (
                        latest_sync
                        if latest_sync.tzinfo is not None
                        else latest_sync.replace(tzinfo=UTC)
                    )
                    if last_synced_utc < stale_cutoff:
                        providers_needing_sync.add(provider_name)
            if providers_needing_sync:
                for row in session.scalars(select(ApiKey)).all():
                    if row.encrypted_keys:
                        account_rows.append((str(row.user_id), row.encrypted_keys))

        synced = 0
        for account_user_id, ciphertext in account_rows:
            if not providers_needing_sync:
                break
            with contextlib.suppress(Exception):
                user_keys = decrypt_keys(ciphertext, user_id=account_user_id)
                for provider_name in list(providers_needing_sync):
                    key = (user_keys.get(provider_name) or "").strip()
                    if not key:
                        continue
                    ok, _ = _test_provider_key(provider_name, key, sync_catalog=True)
                    if ok:
                        providers_needing_sync.discard(provider_name)
                        synced += 1
        return synced
