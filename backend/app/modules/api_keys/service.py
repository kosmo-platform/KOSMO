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

PROVIDER_VALIDATION_ENDPOINTS: dict[str, dict] = {
    "openai": {
        "url": "https://api.openai.com/v1/models",
        "headers": lambda api_key: {"Authorization": f"Bearer {api_key}"},
    },
    "google": {
        "url": "https://generativelanguage.googleapis.com/v1beta/models",
        "params": lambda api_key: {"key": api_key, "pageSize": 1},
    },
    "anthropic": {
        "url": "https://api.anthropic.com/v1/models",
        "headers": lambda api_key: {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        "params": lambda _api_key: {"limit": 1},
    },
    "deepseek": {
        "url": "https://api.deepseek.com/v1/models",
        "headers": lambda api_key: {"Authorization": f"Bearer {api_key}"},
    },
    "github": {
        "url": "https://api.github.com/user",
        "headers": lambda api_key: {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/vnd.github.v3+json",
        },
    },
}

VALID_PROVIDERS = frozenset(PROVIDER_VALIDATION_ENDPOINTS.keys())
_EXPIRED_MODEL_SYNC_LOCK = threading.Lock()
_ACTIVE_MODEL_SYNC_PROVIDERS: set[str] = set()


def _refresh_provider_models_async(provider: str, api_key: str) -> None:
    """Refresca en segundo plano modelos deprecados/nuevos cuando supera el TTL."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    with _EXPIRED_MODEL_SYNC_LOCK:
        if provider in _ACTIVE_MODEL_SYNC_PROVIDERS:
            return
        _ACTIVE_MODEL_SYNC_PROVIDERS.add(provider)

    def _run_background_model_sync() -> None:
        try:
            _validate_provider_api_key(provider, api_key)
        except Exception:
            pass
        finally:
            with _EXPIRED_MODEL_SYNC_LOCK:
                _ACTIVE_MODEL_SYNC_PROVIDERS.discard(provider)

    threading.Thread(
        target=_run_background_model_sync,
        name=f"kosmo-sync-models-{provider}",
        daemon=True,
    ).start()


def _validate_provider_api_key(
    provider: str,
    api_key: str,
    *,
    sync_catalog: bool = True,
) -> tuple[bool, str | None]:
    normalized_provider = (provider or "").strip().lower()
    adapter = get_model_adapter(normalized_provider)

    if adapter:
        adapter_request = adapter.build_request(api_key)
        url = adapter_request.url
        headers = adapter_request.headers
        params = adapter_request.params
    else:
        provider_config = PROVIDER_VALIDATION_ENDPOINTS.get(normalized_provider)
        if provider_config is None:
            return False, f"Proveedor desconocido: {provider}"
        headers = provider_config.get("headers", lambda _api_key: {})(api_key)
        params = provider_config.get("params", lambda _api_key: {})(api_key)
        url = provider_config["url"]

    try:
        response = httpx.get(url, headers=headers, params=params, timeout=15.0)
        if response.status_code == 200:
            if adapter and sync_catalog:
                try:
                    payload = response.json()
                    discovered_models = adapter.parse_models(payload)
                    if discovered_models:
                        # Nunca desactivar modelos globalmente en un entorno multi-tenant desde una única API key.
                        ProviderCatalogService.sync_provider_models(
                            normalized_provider,
                            discovered_models,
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
        error_detail = ""
        try:
            response_body = response.json()
            error_payload = (
                response_body.get("error")
                if isinstance(response_body.get("error"), dict)
                else response_body
            )
            if isinstance(error_payload, dict) and error_payload.get("message"):
                error_detail = str(error_payload.get("message"))
            else:
                from app.modules.agents.llm_errors import normalize_llm_error
                normalized_error = normalize_llm_error(str(response_body), provider=provider)
                error_detail = normalized_error.get("technical_detail") or normalized_error.get("description_es") or ""
        except Exception:
            from app.modules.agents.llm_errors import normalize_llm_error
            normalized_error = normalize_llm_error(response.text[:300], provider=provider)
            error_detail = normalized_error.get("technical_detail") or normalized_error.get("description_es") or ""
        return False, error_detail or f"HTTP {response.status_code}"
    except httpx.TimeoutException:
        return False, "Timeout al conectar con el proveedor"
    except Exception as request_error:
        from app.modules.agents.llm_errors import normalize_llm_error
        normalized_error = normalize_llm_error(request_error, provider=provider)
        return False, normalized_error.get("description_es") or str(request_error)


class ApiKeysService:
    AGENT_CONFIG_SLOTS = tuple(DEFAULT_CONFIGS)

    @staticmethod
    def _lock_or_create_api_key_row(session, user_uuid: uuid.UUID) -> ApiKey:
        # Serialize first-key creation as well as subsequent updates per tenant.
        insert_statement = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
        session.execute(
            insert_statement(ApiKey)
            .values(user_id=user_uuid, encrypted_keys="")
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
        return session.get(ApiKey, user_uuid, with_for_update=True)

    @staticmethod
    def _save_or_update_api_key_row(
        session,
        api_key_row: ApiKey | None,
        user_uuid: uuid.UUID,
        encrypted_keys_payload: str,
    ) -> None:
        if api_key_row:
            api_key_row.encrypted_keys = encrypted_keys_payload
            api_key_row.updated_at = datetime.now(UTC)
        else:
            session.add(ApiKey(user_id=user_uuid, encrypted_keys=encrypted_keys_payload))
        session.flush()

    def get_keys(self, access_token: str, user_id: str) -> dict[str, str]:
        del access_token
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            api_key_row = session.get(ApiKey, user_uuid)
            if not api_key_row or not api_key_row.encrypted_keys:
                return {}
            decrypted_keys = decrypt_keys(api_key_row.encrypted_keys, user_id=user_id)

            from sqlalchemy import func

            from app.core.catalog.models import ProviderModel
            from app.core.config import settings

            cache_ttl_seconds = max(300, int(settings.pricing_cache_ttl_seconds))
            sync_expiration_cutoff = datetime.now(UTC) - timedelta(seconds=cache_ttl_seconds)
            for provider_name, provider_api_key in decrypted_keys.items():
                if provider_name in LLM_PROVIDERS and provider_api_key and provider_api_key.strip():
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
                            _validate_provider_api_key(provider_name, provider_api_key)
                    else:
                        latest_synced_at = (
                            session.query(func.max(ProviderModel.last_synced_at))
                            .filter(
                                ProviderModel.provider == provider_name,
                                ProviderModel.is_active.is_(True),
                            )
                            .scalar()
                        )
                        if isinstance(latest_synced_at, datetime):
                            last_synced_utc = (
                                latest_synced_at
                                if latest_synced_at.tzinfo is not None
                                else latest_synced_at.replace(tzinfo=UTC)
                            )
                            if last_synced_utc < sync_expiration_cutoff:
                                _refresh_provider_models_async(provider_name, provider_api_key)
            return decrypted_keys

    def save_key(self, access_token: str, user_id: str, provider: str, api_key: str) -> dict[str, str]:
        del access_token
        if provider not in VALID_PROVIDERS:
            raise http_error(f"Proveedor no soportado: {provider}", status_code=400)

        is_valid, validation_error = _validate_provider_api_key(provider, api_key)
        if not is_valid:
            raise http_error(validation_error or "API Key inválida", status_code=400)

        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            api_key_row = self._lock_or_create_api_key_row(session, user_uuid)
            decrypted_keys = (
                decrypt_keys(api_key_row.encrypted_keys, user_id=user_id)
                if api_key_row and api_key_row.encrypted_keys
                else {}
            )
            decrypted_keys[provider] = api_key
            encrypted_keys_payload = encrypt_keys(decrypted_keys, user_id=user_id)
            self._save_or_update_api_key_row(session, api_key_row, user_uuid, encrypted_keys_payload)

            # Only validated LLM credentials initialize missing global slots.
            # GitHub is an integration, and existing choices/prompts are preserved.
            if provider in LLM_PROVIDERS:
                default_model_id = default_model_for(provider)
                if default_model_id:
                    user_configs_query = select(AgentConfig).where(AgentConfig.user_id == user_uuid)
                    existing_configs = {
                        config_entry.slot_key: config_entry
                        for config_entry in session.execute(user_configs_query).scalars().all()
                    }

                    for slot_key in self.AGENT_CONFIG_SLOTS:
                        target_model_id = (
                            opencode_default_model_for(provider) or default_model_id
                            if slot_key == "code"
                            else default_model_id
                        )
                        if slot_key in existing_configs:
                            agent_config = existing_configs[slot_key]
                            if agent_config.provider and agent_config.model:
                                continue
                            agent_config.provider = provider
                            agent_config.model = target_model_id
                            agent_config.updated_at = datetime.now(UTC)
                        else:
                            agent_config = AgentConfig(
                                user_id=user_uuid,
                                slot_key=slot_key,
                                provider=provider,
                                model=target_model_id,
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
            api_key_row = self._lock_or_create_api_key_row(session, user_uuid)
            decrypted_keys = (
                decrypt_keys(api_key_row.encrypted_keys, user_id=user_id)
                if api_key_row and api_key_row.encrypted_keys
                else {}
            )
            decrypted_keys[provider] = ""
            encrypted_keys_payload = (
                encrypt_keys(decrypted_keys, user_id=user_id)
                if any(decrypted_keys.values())
                else ""
            )
            self._save_or_update_api_key_row(session, api_key_row, user_uuid, encrypted_keys_payload)

            # Hook: Handle deleted key dependencies
            active_providers = [
                provider_name
                for provider_name, secret_value in decrypted_keys.items()
                if secret_value and provider_name in LLM_PROVIDERS
            ]
            fallback_provider = active_providers[0] if active_providers else None
            fallback_model = default_model_for(fallback_provider) if fallback_provider else ""

            affected_configs_query = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.provider == provider,
            )
            affected_configs = list(session.execute(affected_configs_query).scalars().all())

            if fallback_provider:
                for agent_config in affected_configs:
                    slot_name = agent_config.slot_key.rsplit(".", 1)[-1]
                    agent_config.provider = fallback_provider
                    agent_config.model = (
                        opencode_default_model_for(fallback_provider) or fallback_model
                        if slot_name == "code"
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

    def test_key(self, provider: str, api_key: str) -> tuple[bool, str | None]:
        if provider not in VALID_PROVIDERS:
            return False, f"Proveedor no soportado: {provider}"
        return _validate_provider_api_key(provider, api_key, sync_catalog=False)

    def test_saved_key(
        self, access_token: str, user_id: str, provider: str
    ) -> tuple[bool, str | None]:
        decrypted_keys = self.get_keys(access_token, user_id)
        saved_api_key = decrypted_keys.get(provider, "")
        if not saved_api_key:
            return False, "No hay API Key guardada para este proveedor"
        return _validate_provider_api_key(provider, saved_api_key)

    def reveal_key(self, access_token: str, user_id: str, provider: str) -> str:
        decrypted_keys = self.get_keys(access_token, user_id)
        saved_api_key = decrypted_keys.get(provider, "")
        if not saved_api_key:
            raise http_error("No hay API Key guardada para este proveedor", status_code=404)
        return saved_api_key

    @staticmethod
    def warm_provider_catalog_from_saved_keys() -> int:
        """Sincroniza `provider_models` al arrancar usando claves ya guardadas en cuentas existentes."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return 0
        from sqlalchemy import func

        from app.core.catalog.models import ProviderModel
        from app.core.config import settings

        cache_ttl_seconds = max(300, int(settings.pricing_cache_ttl_seconds))
        sync_expiration_cutoff = datetime.now(UTC) - timedelta(seconds=cache_ttl_seconds)
        providers_needing_sync: set[str] = set()
        account_rows: list[tuple[str, str]] = []
        with get_sync_session() as session:
            for provider_name in LLM_PROVIDERS:
                latest_synced_at = (
                    session.query(func.max(ProviderModel.last_synced_at))
                    .filter(
                        ProviderModel.provider == provider_name,
                        ProviderModel.is_active.is_(True),
                    )
                    .scalar()
                )
                if latest_synced_at is None:
                    providers_needing_sync.add(provider_name)
                else:
                    last_synced_utc = (
                        latest_synced_at
                        if latest_synced_at.tzinfo is not None
                        else latest_synced_at.replace(tzinfo=UTC)
                    )
                    if last_synced_utc < sync_expiration_cutoff:
                        providers_needing_sync.add(provider_name)
            if providers_needing_sync:
                for api_key_row in session.scalars(select(ApiKey)).all():
                    if api_key_row.encrypted_keys:
                        account_rows.append((str(api_key_row.user_id), api_key_row.encrypted_keys))

        synced_providers_count = 0
        for account_user_id, encrypted_keys_payload in account_rows:
            if not providers_needing_sync:
                break
            with contextlib.suppress(Exception):
                decrypted_user_keys = decrypt_keys(encrypted_keys_payload, user_id=account_user_id)
                for provider_name in list(providers_needing_sync):
                    provider_api_key = (decrypted_user_keys.get(provider_name) or "").strip()
                    if not provider_api_key:
                        continue
                    is_valid, _ = _validate_provider_api_key(provider_name, provider_api_key, sync_catalog=True)
                    if is_valid:
                        providers_needing_sync.discard(provider_name)
                        synced_providers_count += 1
        return synced_providers_count
