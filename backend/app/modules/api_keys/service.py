from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.catalog import ProviderCatalogService, get_model_adapter
from app.core.crypto import decrypt_keys, encrypt_keys, mask_key
from app.core.errors import http_error
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for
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


def _test_provider_key(provider: str, key: str) -> tuple[bool, str | None]:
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
            if adapter:
                try:
                    payload = response.json()
                    discovered = adapter.parse_models(payload)
                    if discovered:
                        ProviderCatalogService.sync_provider_models(p, discovered)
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
    # Translation is opt-in, even when credentials initialize the other agents.
    SLOTS = tuple(slot for slot in DEFAULT_CONFIGS if slot != "translator")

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

            from app.core.catalog.models import ProviderModel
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
                        if slot in existing_configs:
                            cfg = existing_configs[slot]
                            if cfg.provider and cfg.model:
                                continue
                            cfg.provider = provider
                            cfg.model = model
                            cfg.updated_at = datetime.now(UTC)
                        else:
                            cfg = AgentConfig(
                                user_id=user_uuid,
                                slot_key=slot,
                                provider=provider,
                                model=model,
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
                    explicit_translator = cfg.slot_key.rsplit(".", 1)[-1] == "translator"
                    cfg.provider = "" if explicit_translator else fallback_provider
                    cfg.model = "" if explicit_translator else fallback_model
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
        return _test_provider_key(provider, key)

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
