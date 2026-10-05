"""CRUD operations for agent_configs table using SQLAlchemy."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.crypto import decrypt_keys
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for
from app.db.session import get_sync_session
from app.modules.agents.models import AgentConfig
from app.modules.agents.prompts import (
    DESIGN_CREATOR_TEMPLATE,
    DESIGN_RUBRIC,
    DISCOVERY_CREATOR_TEMPLATE,
    DISCOVERY_RUBRIC,
    OVERVIEW_CREATOR_TEMPLATE,
    OVERVIEW_RUBRIC,
    REQUIREMENTS_CREATOR_TEMPLATE,
    REQUIREMENTS_RUBRIC,
    ROADMAP_CREATOR_TEMPLATE,
    ROADMAP_RUBRIC,
    SPECS_CREATOR_TEMPLATE,
    SPECS_RUBRIC,
)
from app.modules.api_keys.models import ApiKey

DEFAULT_CONFIGS: dict[str, dict] = {
    "code": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "clarifier": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "discovery.creator": {
        "provider": "",
        "model": "",
        "system_prompt": DISCOVERY_CREATOR_TEMPLATE,
    },
    "discovery.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "roadmap.creator": {
        "provider": "",
        "model": "",
        "system_prompt": ROADMAP_CREATOR_TEMPLATE,
    },
    "roadmap.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "specs.creator": {
        "provider": "",
        "model": "",
        "system_prompt": SPECS_CREATOR_TEMPLATE,
    },
    "specs.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "requirements.creator": {
        "provider": "",
        "model": "",
        "system_prompt": REQUIREMENTS_CREATOR_TEMPLATE,
    },
    "requirements.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "overview.creator": {
        "provider": "",
        "model": "",
        "system_prompt": OVERVIEW_CREATOR_TEMPLATE,
    },
    "overview.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "design.creator": {
        "provider": "",
        "model": "",
        "system_prompt": DESIGN_CREATOR_TEMPLATE,
    },
    "design.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "tasks.creator": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
    "tasks.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": "",
    },
}

DEFAULT_RUBRICS: dict[str, str] = {
    "discovery": DISCOVERY_RUBRIC,
    "roadmap": ROADMAP_RUBRIC,
    "specs": SPECS_RUBRIC,
    "overview": OVERVIEW_RUBRIC,
    "requirements": REQUIREMENTS_RUBRIC,
    "design": DESIGN_RUBRIC,
}


class AgentConfigService:
    def get_or_default(
        self, access_token: str, user_id: str, project_id: str | None = None
    ) -> dict:
        user_uuid = uuid.UUID(user_id)
        with get_sync_session() as session:
            stmt = select(AgentConfig).where(AgentConfig.user_id == user_uuid)
            rows = list(session.execute(stmt).scalars().all())
            record = session.get(ApiKey, user_uuid)
            keys = decrypt_keys(record.encrypted_keys, user_id=user_id) if record and record.encrypted_keys else {}

        merged = {k: dict(v) for k, v in DEFAULT_CONFIGS.items()}
        # Repair legacy/missing slots without overwriting saved global/project choices.
        provider = next((p for p, key in keys.items() if key and p in LLM_PROVIDERS), "")
        if provider:
            for cfg in merged.values():
                cfg["provider"] = provider
                cfg["model"] = default_model_for(provider)
        local_overrides = []

        for row in rows:
            sk = row.slot_key
            if sk.startswith("project_"):
                if project_id and sk.startswith(f"project_{project_id}."):
                    local_overrides.append(row)
                continue

            if sk in merged:
                if row.provider and row.provider in LLM_PROVIDERS:
                    merged[sk]["provider"] = row.provider
                    merged[sk]["model"] = row.model or default_model_for(row.provider)
                merged[sk]["system_prompt"] = row.system_prompt or DEFAULT_CONFIGS.get(
                    sk, {}
                ).get("system_prompt", "")

        if project_id:
            prefix = f"project_{project_id}."
            for row in local_overrides:
                base_sk = row.slot_key.replace(prefix, "")
                if base_sk in merged:
                    if row.provider and row.provider in LLM_PROVIDERS:
                        merged[base_sk]["provider"] = row.provider
                        merged[base_sk]["model"] = row.model or default_model_for(row.provider)
                    # A prompt-only/unconfigured project slot inherits global LLM settings.
                    if row.system_prompt:
                        merged[base_sk]["system_prompt"] = row.system_prompt

        return merged

    def save(
        self,
        access_token: str,
        user_id: str,
        slot_key: str,
        provider: str,
        model: str,
        system_prompt: str | None,
    ) -> dict:
        user_uuid = uuid.UUID(user_id)
        clean_prompt = system_prompt.strip() if system_prompt is not None else None

        from app.core.provider_catalog import LLM_PROVIDERS, default_model_for
        if provider and provider not in LLM_PROVIDERS:
            provider = "deepseek"
            model = default_model_for(provider)

        with get_sync_session() as session:
            stmt = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.slot_key == slot_key,
            )
            cfg = session.execute(stmt).scalar_one_or_none()
            if cfg:
                cfg.provider = provider
                cfg.model = model
                if clean_prompt is not None:
                    cfg.system_prompt = clean_prompt
                cfg.updated_at = datetime.now(UTC)
            else:
                cfg = AgentConfig(
                    user_id=user_uuid,
                    slot_key=slot_key,
                    provider=provider,
                    model=model,
                    system_prompt=clean_prompt or "",
                )
                session.add(cfg)

        return {"slot_key": slot_key, "status": "saved"}

    def update_prompt(
        self,
        access_token: str,
        user_id: str,
        slot_key: str,
        system_prompt: str,
    ) -> dict:
        """Update only the system_prompt for a slot. Reads existing config first to preserve provider/model."""
        project_id = None
        base_sk = slot_key
        if slot_key.startswith("project_"):
            parts = slot_key.split(".", 1)
            project_id = parts[0].replace("project_", "")
            base_sk = parts[1] if len(parts) > 1 else slot_key

        current = self.get_or_default(access_token, user_id, project_id)
        existing = current.get(base_sk, {})
        return self.save(
            access_token,
            user_id,
            slot_key,
            existing.get("provider", "openai"),
            existing.get("model", "gpt-4o"),
            system_prompt,
        )
