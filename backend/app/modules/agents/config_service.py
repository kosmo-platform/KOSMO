"""CRUD operations for agent_configs table using SQLAlchemy."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.core.provider_catalog import (
    LLM_PROVIDERS,
    default_model_for,
    is_opencode_model_supported,
    models_for,
    opencode_default_model_for,
    opencode_models_for,
)
from app.db.session import get_sync_session
from app.modules.agents.models import AgentConfig
from app.modules.agents.prompts.templates import (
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
    TASKS_CREATOR_TEMPLATE,
    TASKS_RUBRIC,
)

DEFAULT_CONFIGS: dict[str, dict] = {
    "translator": {"provider": "", "model": "", "system_prompt": "", "source": "none"},
    "chat": {"provider": "", "model": "", "system_prompt": ""},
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
        "system_prompt": DISCOVERY_RUBRIC,
    },
    "roadmap.creator": {
        "provider": "",
        "model": "",
        "system_prompt": ROADMAP_CREATOR_TEMPLATE,
    },
    "roadmap.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": ROADMAP_RUBRIC,
    },
    "specs.creator": {
        "provider": "",
        "model": "",
        "system_prompt": SPECS_CREATOR_TEMPLATE,
    },
    "specs.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": SPECS_RUBRIC,
    },
    "requirements.creator": {
        "provider": "",
        "model": "",
        "system_prompt": REQUIREMENTS_CREATOR_TEMPLATE,
    },
    "requirements.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": REQUIREMENTS_RUBRIC,
    },
    "overview.creator": {
        "provider": "",
        "model": "",
        "system_prompt": OVERVIEW_CREATOR_TEMPLATE,
    },
    "overview.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": OVERVIEW_RUBRIC,
    },
    "design.creator": {
        "provider": "",
        "model": "",
        "system_prompt": DESIGN_CREATOR_TEMPLATE,
    },
    "design.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": DESIGN_RUBRIC,
    },
    "tasks.creator": {
        "provider": "",
        "model": "",
        "system_prompt": TASKS_CREATOR_TEMPLATE,
    },
    "tasks.reviewer": {
        "provider": "",
        "model": "",
        "system_prompt": TASKS_RUBRIC,
    },
}

DEFAULT_RUBRICS: dict[str, str] = {
    "discovery": DISCOVERY_RUBRIC,
    "roadmap": ROADMAP_RUBRIC,
    "specs": SPECS_RUBRIC,
    "overview": OVERVIEW_RUBRIC,
    "requirements": REQUIREMENTS_RUBRIC,
    "design": DESIGN_RUBRIC,
    "tasks": TASKS_RUBRIC,
}


class AgentConfigService:
    @classmethod
    def initialize_unassigned_agent_slots(
        cls,
        session,
        user_uuid: uuid.UUID,
        provider: str,
    ) -> None:
        """Completes missing or unassigned global agent slots when a validated LLM key is saved."""
        default_model_id = default_model_for(provider)
        if not default_model_id:
            return
        user_configs_query = select(AgentConfig).where(
            AgentConfig.user_id == user_uuid,
            AgentConfig.project_id.is_(None),
        )
        existing_agent_configs = {
            config_entry.slot_key: config_entry
            for config_entry in session.execute(user_configs_query).scalars().all()
        }
        code_default_model = opencode_default_model_for(provider) or default_model_id
        for slot_key in DEFAULT_CONFIGS:
            target_model_id = code_default_model if slot_key == "code" else default_model_id
            if slot_key in existing_agent_configs:
                agent_config = existing_agent_configs[slot_key]
                if agent_config.provider and agent_config.model:
                    continue
                agent_config.provider = provider
                agent_config.model = target_model_id
                agent_config.updated_at = datetime.now(UTC)
            else:
                session.add(
                    AgentConfig(
                        user_id=user_uuid,
                        slot_key=slot_key,
                        provider=provider,
                        model=target_model_id,
                        system_prompt="",
                    )
                )

    @classmethod
    def reassign_agent_slots_after_key_removal(
        cls,
        session,
        user_uuid: uuid.UUID,
        removed_provider: str,
        active_llm_providers: list[str],
    ) -> None:
        """Reassigns or clears agent slots that depended on a removed provider credential."""
        replacement_provider = active_llm_providers[0] if active_llm_providers else None
        replacement_model_id = (
            default_model_for(replacement_provider) if replacement_provider else ""
        )
        configs_using_removed_provider_query = select(AgentConfig).where(
            AgentConfig.user_id == user_uuid,
            AgentConfig.provider == removed_provider,
        )
        configs_using_removed_provider = list(
            session.execute(configs_using_removed_provider_query).scalars().all()
        )
        for agent_config in configs_using_removed_provider:
            if replacement_provider:
                slot_name = agent_config.slot_key.rsplit(".", 1)[-1]
                agent_config.provider = replacement_provider
                agent_config.model = (
                    opencode_default_model_for(replacement_provider) or replacement_model_id
                    if slot_name == "code"
                    else replacement_model_id
                )
            else:
                agent_config.provider = ""
                agent_config.model = ""
            agent_config.updated_at = datetime.now(UTC)

    @classmethod
    def _build_global_defaults(cls, rows: list[AgentConfig], keys: dict[str, str]) -> dict:
        merged = {slot_name: dict(slot_defaults) for slot_name, slot_defaults in DEFAULT_CONFIGS.items()}
        provider = next(
            (provider_name for provider_name, key in keys.items() if key and provider_name in LLM_PROVIDERS),
            "",
        )
        if provider:
            for slot, cfg in merged.items():
                cfg["provider"] = provider
                cfg["model"] = (
                    opencode_default_model_for(provider) or default_model_for(provider)
                    if slot == "code"
                    else default_model_for(provider)
                )
                if slot == "translator":
                    cfg["source"] = "global"

        for row in rows:
            slot_key = row.slot_key
            if getattr(row, "project_id", None) is not None or slot_key not in merged:
                continue
            if row.provider and row.provider in LLM_PROVIDERS:
                merged[slot_key]["provider"] = row.provider
                default_slot_model = (
                    opencode_default_model_for(row.provider) or default_model_for(row.provider)
                    if slot_key == "code"
                    else default_model_for(row.provider)
                )
                merged[slot_key]["model"] = (
                    row.model if slot_key == "translator" else row.model or default_slot_model
                )
                if slot_key == "translator":
                    merged[slot_key]["source"] = "global"
        return merged

    @classmethod
    def snapshot_project_configs_in_session(
        cls, session, user_uuid: uuid.UUID, project_id: str, rows: list[AgentConfig] | None = None
    ) -> list[AgentConfig]:
        """Materialize a per-project snapshot of global agent slots so later global edits do not mutate existing projects."""
        from app.modules.api_keys.service import ApiKeysService

        inspector = inspect(session.connection())
        if not inspector.has_table(AgentConfig.__tablename__) or not ApiKeysService.has_storage_table(
            session
        ):
            return []
        project_uuid = uuid.UUID(str(project_id))
        if rows is None:
            stmt = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                (AgentConfig.project_id.is_(None)) | (AgentConfig.project_id == project_uuid),
            )
            rows = list(session.execute(stmt).scalars().all())
        existing_project_slots = {
            row.slot_key for row in rows if row.project_id == project_uuid
        }
        keys = ApiKeysService.read_user_keys_in_session(session, str(user_uuid))
        global_cfg = cls._build_global_defaults(rows, keys)
        pending_entries = [
            (slot, cfg)
            for slot, cfg in global_cfg.items()
            if slot != "translator" and slot not in existing_project_slots and cfg.get("provider")
        ]
        if not pending_entries:
            return []

        created: list[AgentConfig] = []
        try:
            # Add and flush inside a savepoint so concurrent GET requests don't fail or taint the session.
            with session.begin_nested():
                for slot_key, cfg in pending_entries:
                    new_cfg = AgentConfig(
                        user_id=user_uuid,
                        project_id=project_uuid,
                        slot_key=slot_key,
                        provider=cfg["provider"],
                        model=cfg.get("model") or "",
                        system_prompt="",
                    )
                    session.add(new_cfg)
                    created.append(new_cfg)
                session.flush()
            return created
        except IntegrityError:
            refreshed = list(
                session.execute(
                    select(AgentConfig).where(
                        AgentConfig.user_id == user_uuid,
                        AgentConfig.project_id == project_uuid,
                    )
                ).scalars().all()
            )
            return refreshed

    def get_or_default(self, user_id: str, project_id: str | None = None) -> dict:
        from app.modules.api_keys.service import ApiKeysService

        user_uuid = uuid.UUID(user_id)
        project_uuid: uuid.UUID | None = None
        if project_id:
            try:
                project_uuid = uuid.UUID(project_id)
            except ValueError:
                project_uuid = None

        local_overrides: list[AgentConfig] = []
        with get_sync_session() as session:
            if project_uuid is not None:
                stmt = select(AgentConfig).where(
                    AgentConfig.user_id == user_uuid,
                    (AgentConfig.project_id.is_(None)) | (AgentConfig.project_id == project_uuid),
                )
            else:
                stmt = select(AgentConfig).where(
                    AgentConfig.user_id == user_uuid,
                    AgentConfig.project_id.is_(None),
                )
            rows = list(session.execute(stmt).scalars().all())
            keys = ApiKeysService.read_user_keys_in_session(session, user_id)
            merged = self._build_global_defaults(rows, keys)
            if project_uuid is not None:
                local_overrides = [row for row in rows if row.project_id == project_uuid]
                existing_non_translator_slots = {
                    row.slot_key for row in local_overrides if row.slot_key != "translator"
                }
                has_missing_snapshot = any(
                    slot_name != "translator"
                    and slot_defaults.get("provider")
                    and slot_name not in existing_non_translator_slots
                    for slot_name, slot_defaults in merged.items()
                )
                if has_missing_snapshot and inspect(session.connection()).has_table("projects"):
                    from app.modules.projects.models import Project

                    exists = (
                        session.query(Project.id)
                        .filter(
                            Project.id == project_uuid,
                            Project.owner_id == user_uuid,
                        )
                        .first()
                        is not None
                    )
                    if exists:
                        snap_rows = self.snapshot_project_configs_in_session(
                            session, user_uuid, project_id, rows
                        )
                        by_slot = {row.slot_key: row for row in local_overrides}
                        for snap_row in snap_rows:
                            by_slot[snap_row.slot_key] = snap_row
                        local_overrides = list(by_slot.values())

        if project_id:
            for row in local_overrides:
                base_slot_key = row.slot_key
                if base_slot_key in merged and row.provider and row.provider in LLM_PROVIDERS:
                    merged[base_slot_key]["provider"] = row.provider
                    default_slot_model = (
                        opencode_default_model_for(row.provider) or default_model_for(row.provider)
                        if base_slot_key == "code"
                        else default_model_for(row.provider)
                    )
                    merged[base_slot_key]["model"] = (
                        row.model if base_slot_key == "translator" else row.model or default_slot_model
                    )
                    if base_slot_key == "translator":
                        merged[base_slot_key]["source"] = "project"

        return merged

    def save(
        self,
        user_id: str,
        slot_key: str,
        provider: str,
        model: str,
        project_id: str | None = None,
    ) -> dict:
        user_uuid = uuid.UUID(user_id)
        project_uuid: uuid.UUID | None = None
        clean_slot_key = slot_key
        if slot_key.startswith("project_") and "." in slot_key:
            raw_project_id, clean_slot_key = slot_key[len("project_"):].split(".", 1)
            try:
                project_uuid = uuid.UUID(raw_project_id)
            except ValueError as exc:
                raise HTTPException(404, detail="project_not_found") from exc
        elif project_id:
            try:
                project_uuid = uuid.UUID(project_id)
            except ValueError as exc:
                raise HTTPException(404, detail="project_not_found") from exc

        base_slot = clean_slot_key.rsplit(".", 1)[-1]
        provider = (provider or "").strip()
        model = (model or "").strip()

        if provider and provider not in LLM_PROVIDERS:
            if base_slot == "translator":
                raise HTTPException(400, detail="translation_invalid_provider")
            raise HTTPException(400, detail="invalid_provider")

        if provider and model:
            if base_slot == "code":
                available_opencode = opencode_models_for(provider)
                if available_opencode and not is_opencode_model_supported(provider, model):
                    raise HTTPException(400, detail="opencode_unsupported_model")
            else:
                catalog_models = models_for(provider)
                if catalog_models and model not in catalog_models:
                    raise HTTPException(400, detail="invalid_model")

        with get_sync_session() as session:
            stmt = select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.project_id == project_uuid if project_uuid is not None else AgentConfig.project_id.is_(None),
                AgentConfig.slot_key == clean_slot_key,
            )
            cfg = session.execute(stmt).scalar_one_or_none()
            if cfg:
                cfg.provider = provider
                cfg.model = model
                cfg.updated_at = datetime.now(UTC)
            else:
                cfg = AgentConfig(
                    user_id=user_uuid,
                    project_id=project_uuid,
                    slot_key=clean_slot_key,
                    provider=provider,
                    model=model,
                    system_prompt="",
                )
                session.add(cfg)

        return {"slot_key": slot_key, "status": "saved"}
