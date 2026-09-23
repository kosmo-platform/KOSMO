from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import ClassVar

import httpx
from sqlalchemy import select

from app.core.crypto import decrypt_keys, encrypt_keys, mask_key
from app.core.errors import http_error
from app.core.provider_catalog import small_model_for
from app.db.session import get_sync_session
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
    config = PROVIDER_TEST_CONFIG.get(provider)
    if config is None:
        return False, f"Proveedor desconocido: {provider}"

    headers = config.get("headers", lambda k: {})(key)
    params = config.get("params", lambda k: {})(key)

    try:
        response = httpx.get(config["url"], headers=headers, params=params, timeout=15.0)
        if response.status_code == 200:
            return True, None
        detail = ""
        try:
            body = response.json()
            detail = body.get("error", {}).get("message", "") or str(body)
        except Exception:
            detail = response.text[:200]
        return False, detail or f"HTTP {response.status_code}"
    except httpx.TimeoutException:
        return False, "Timeout al conectar con el proveedor"
    except Exception as exc:
        return False, str(exc)


class ApiKeysService:
    SLOTS: ClassVar[list[str]] = [
        "clarifier",
        "discovery.creator",
        "discovery.reviewer",
        "roadmap.creator",
        "roadmap.reviewer",
        "specs.creator",
        "specs.reviewer",
        "overview.creator",
        "overview.reviewer",
        "requirements.creator",
        "requirements.reviewer",
        "design.creator",
        "design.reviewer",
        "tasks.creator",
        "tasks.reviewer",
    ]

    def get_keys(self, access_token: str, user_id: str) -> dict[str, str]:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            record = session.get(ApiKey, user_uuid)
            if not record or not record.encrypted_keys:
                return {}
            return decrypt_keys(record.encrypted_keys, user_id=user_id)

    def save_key(self, access_token: str, user_id: str, provider: str, key: str) -> dict[str, str]:
        if provider not in VALID_PROVIDERS:
            raise http_error(f"Proveedor no soportado: {provider}", status_code=400)

        ok, error = _test_provider_key(provider, key)
        if not ok:
            raise http_error(error or "API Key inválida", status_code=400)

        current = self.get_keys(access_token, user_id)
        current[provider] = key
        ciphertext = encrypt_keys(current, user_id=user_id)

        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            record = session.get(ApiKey, user_uuid)
            if record:
                record.encrypted_keys = ciphertext
                record.updated_at = datetime.now(UTC)
            else:
                record = ApiKey(user_id=user_uuid, encrypted_keys=ciphertext)
                session.add(record)
            session.flush()

            # Hook: Auto-complete if it's the first key
            active_providers = [p for p, v in current.items() if v]
            if len(active_providers) == 1:
                model = small_model_for(provider)
                if model:
                    stmt = select(AgentConfig).where(AgentConfig.user_id == user_uuid)
                    existing_configs = {c.slot_key: c for c in session.execute(stmt).scalars().all()}

                    for slot in self.SLOTS:
                        if slot in existing_configs:
                            cfg = existing_configs[slot]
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
        current = self.get_keys(access_token, user_id)
        current[provider] = ""

        ciphertext = encrypt_keys(current, user_id=user_id) if any(current.values()) else ""
        user_uuid = uuid.UUID(user_id)

        with get_sync_session() as session:
            record = session.get(ApiKey, user_uuid)
            if record:
                record.encrypted_keys = ciphertext
                record.updated_at = datetime.now(UTC)
            else:
                record = ApiKey(user_id=user_uuid, encrypted_keys=ciphertext)
                session.add(record)
            session.flush()

            # Hook: Handle deleted key dependencies
            active_providers = [p for p, v in current.items() if v]
            fallback_provider = active_providers[0] if active_providers else None
            fallback_model = small_model_for(fallback_provider) if fallback_provider else ""

            stmt = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.provider == provider,
            )
            affected = list(session.execute(stmt).scalars().all())

            if fallback_provider:
                for cfg in affected:
                    cfg.provider = fallback_provider
                    cfg.model = fallback_model
                    cfg.updated_at = datetime.now(UTC)
            else:
                for cfg in affected:
                    session.delete(cfg)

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
