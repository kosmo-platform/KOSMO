from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.catalog.models import ProviderModel
from app.core.catalog.schemas import DiscoveredModel
from app.core.config import settings
from app.core.pricing import PricingCatalogService
from app.db.session import get_sync_session

logger = logging.getLogger(__name__)

CATALOG_PATH = Path(__file__).resolve().parent / "default_catalog.json"
_DEFAULT_CATALOG_CACHE: dict[str, dict[str, Any]] | None = None


def _load_default_catalog() -> dict[str, dict[str, Any]]:
    global _DEFAULT_CATALOG_CACHE
    if _DEFAULT_CATALOG_CACHE is not None:
        return _DEFAULT_CATALOG_CACHE
    try:
        if CATALOG_PATH.exists():
            _DEFAULT_CATALOG_CACHE = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
            return _DEFAULT_CATALOG_CACHE
    except Exception as exc:
        logger.error("[catalog] Error loading default_catalog.json: %s", exc)
    return {}


class ProviderCatalogService:
    """Single Source of Truth for provider and model metadata in KOSMO."""

    @classmethod
    def get_default_catalog(cls) -> dict[str, dict[str, Any]]:
        return _load_default_catalog()

    @classmethod
    def get_llm_providers(cls) -> tuple[str, ...]:
        """Returns canonical LLM provider keys derived from default_catalog.json."""
        providers = tuple(
            provider
            for provider, entry in _load_default_catalog().items()
            if bool(entry.get("is_llm", provider != "github"))
        )
        return providers or ("openai", "google", "anthropic", "deepseek")

    @classmethod
    def get_catalog(cls) -> dict[str, dict[str, Any]]:
        """Returns the public catalog payload, merging the default base with discovered models from DB."""
        if (
            not PricingCatalogService._dynamic_rates
            and settings.pricing_sync_enabled
            and "pytest" not in sys.modules
            and not os.environ.get("PYTEST_CURRENT_TEST")
        ):
            PricingCatalogService.refresh_if_needed(force=False)
        base_catalog = json.loads(json.dumps(_load_default_catalog()))

        # Query active models from database
        db_models_by_provider: dict[str, list[DiscoveredModel]] = {}
        try:
            with get_sync_session() as session:
                stmt = (
                    select(ProviderModel)
                    .where(ProviderModel.is_active.is_(True))
                    .order_by(ProviderModel.model_id)
                )
                rows = session.scalars(stmt).all()
                for row in rows:
                    provider_key = row.provider.lower()
                    if provider_key not in db_models_by_provider:
                        db_models_by_provider[provider_key] = []
                    db_models_by_provider[provider_key].append(
                        DiscoveredModel(
                            id=row.model_id,
                            display_name=row.display_name or row.model_id,
                            context_window=row.context_window,
                            is_reasoning=row.is_reasoning,
                        )
                    )
        except Exception as exc:
            # Table might not exist yet or DB connection issue; fallback to default
            logger.debug("[catalog] Using default catalog due to DB lookup exception: %s", exc)

        for provider, entry in base_catalog.items():
            discovered = db_models_by_provider.get(provider, [])
            if discovered:
                seen: set[str] = set()
                merged_models: list[str] = []
                for discovered_model in discovered:
                    if discovered_model.id not in seen:
                        seen.add(discovered_model.id)
                        merged_models.append(discovered_model.id)
                entry["models"] = merged_models
            else:
                entry["models"] = []

            # Dynamic default and small model selection from discovered models
            models = entry.get("models", [])
            if models:
                preferred_models_by_provider = {
                    "openai": ["gpt-4o", "gpt-4.1", "gpt-5"],
                    "anthropic": [
                        "claude-sonnet-4-5",
                        "claude-sonnet-4-0",
                    ],
                    "google": ["gemini-2.5-flash", "gemini-2.0-flash"],
                    "deepseek": ["deepseek-flash", "deepseek-chat", "deepseek-v4-pro", "deepseek-reasoner"],
                }
                candidates = preferred_models_by_provider.get(provider, [])
                entry["default_model"] = next((candidate for candidate in candidates if candidate in models), models[0])
                small_candidates = [
                    model_name
                    for model_name in models
                    if any(keyword in model_name.lower() for keyword in ("mini", "flash", "haiku", "lite"))
                ]
                entry["small_model"] = small_candidates[0] if small_candidates else entry["default_model"]
            else:
                entry["default_model"] = ""
                entry["small_model"] = ""

            # Enriquecer metadata de cada modelo descubierto con tarifas L1/L2 (sin latencia HTTP)
            details: dict[str, dict[str, Any]] = {}
            discovered_by_id = {discovered_model.id: discovered_model for discovered_model in discovered}
            opencode_models: list[str] = []
            for model_id in entry.get("models", []):
                discovered_entry = discovered_by_id.get(model_id)
                is_reasoning = (
                    discovered_entry.is_reasoning
                    if discovered_entry is not None
                    else any(keyword in model_id.lower() for keyword in ("o1", "o3", "reasoner", "opus"))
                )
                opencode_supported = (
                    PricingCatalogService.is_opencode_supported(provider, model_id)
                    if provider != "github"
                    else False
                )
                model_detail: dict[str, Any] = {
                    "is_reasoning": is_reasoning,
                    "display_name": (
                        discovered_entry.display_name
                        if discovered_entry and discovered_entry.display_name
                        else model_id
                    ),
                    "opencode_supported": opencode_supported,
                    "code_limited": PricingCatalogService.is_code_limited(provider, model_id),
                }
                rate = PricingCatalogService.get_rate(provider, model_id, allow_miss_refresh=False)
                if rate is not None:
                    model_detail.update(rate.to_model_details())
                details[model_id] = model_detail
                if opencode_supported:
                    opencode_models.append(model_id)
            entry["model_details"] = details
            entry["is_llm"] = bool(entry.get("is_llm", provider != "github"))
            if "billing_url" not in entry:
                entry["billing_url"] = ""
            if entry["is_llm"]:
                entry["opencode_models"] = opencode_models
                if opencode_models:
                    preferred_opencode = [
                        model_name
                        for model_name in opencode_models
                        if not details.get(model_name, {}).get("code_limited")
                    ] or opencode_models
                    opencode_candidates = preferred_models_by_provider.get(provider, [])
                    entry["opencode_default_model"] = next(
                        (candidate for candidate in opencode_candidates if candidate in preferred_opencode),
                        preferred_opencode[0],
                    )
                else:
                    entry["opencode_default_model"] = ""
            else:
                entry["opencode_models"] = []
                entry["opencode_default_model"] = ""

        return base_catalog

    @classmethod
    def sync_provider_models(
        cls,
        provider: str,
        models: list[DiscoveredModel],
        *,
        deactivate_missing: bool = False,
    ) -> int:
        """Upserts a list of discovered models into the provider_models table."""
        if not models:
            return 0

        normalized_provider = provider.strip().lower()
        now = datetime.now(UTC)
        upserted_count = 0
        normalized_models: list[tuple[DiscoveredModel, str, str | None]] = []
        for discovered_model in models:
            model_id = (discovered_model.id or "").strip()[:120]
            if not model_id:
                continue
            display_name = (discovered_model.display_name or "").strip()[:150] or None
            normalized_models.append((discovered_model, model_id, display_name))
        if not normalized_models:
            return 0
        discovered_ids = {normalized_id for _, normalized_id, _ in normalized_models}

        try:
            with get_sync_session() as session:
                dialect_name = session.bind.dialect.name if session.bind else "postgresql"

                for discovered_model, model_id, display_name in normalized_models:
                    payload = {
                        "provider": normalized_provider,
                        "model_id": model_id,
                        "display_name": display_name,
                        "context_window": discovered_model.context_window,
                        "is_reasoning": discovered_model.is_reasoning,
                        "is_active": True,
                        "last_synced_at": now,
                    }

                    if dialect_name == "postgresql":
                        stmt = (
                            pg_insert(ProviderModel)
                            .values(**payload)
                            .on_conflict_do_update(
                                constraint="uq_provider_model",
                                set_={
                                    "display_name": payload["display_name"],
                                    "context_window": payload["context_window"],
                                    "is_reasoning": payload["is_reasoning"],
                                    "is_active": True,
                                    "last_synced_at": now,
                                },
                            )
                        )
                    else:
                        stmt = (
                            sqlite_insert(ProviderModel)
                            .values(**payload)
                            .on_conflict_do_update(
                                index_elements=["provider", "model_id"],
                                set_={
                                    "display_name": payload["display_name"],
                                    "context_window": payload["context_window"],
                                    "is_reasoning": payload["is_reasoning"],
                                    "is_active": True,
                                    "last_synced_at": now,
                                },
                            )
                        )
                    session.execute(stmt)
                    upserted_count += 1

                if deactivate_missing and discovered_ids:
                    session.execute(
                        update(ProviderModel)
                        .where(
                            ProviderModel.provider == normalized_provider,
                            ProviderModel.is_active.is_(True),
                            ProviderModel.model_id.notin_(discovered_ids),
                        )
                        .values(is_active=False)
                    )

                session.commit()
                logger.info(
                    "[catalog] Synchronized %d models for provider '%s'",
                    upserted_count,
                    normalized_provider,
                )
        except Exception as exc:
            logger.error("[catalog] Failed to sync models for provider '%s': %s", normalized_provider, exc)

        # Si llegaron modelos sin tarifa en caché o expiró el TTL, sincronizar tarifas sin bloquear errores
        try:
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                PricingCatalogService.refresh_if_needed(
                    missing_models=[(normalized_provider, discovered_model.id) for discovered_model in models],
                )
        except Exception:
            pass

        return upserted_count

    @classmethod
    def deactivate_stale_models(cls, provider: str, seen_since: datetime) -> int:
        """Marks active models for `provider` inactive when unseen since `seen_since`."""
        normalized_provider = (provider or "").strip().lower()
        if not normalized_provider:
            return 0
        cutoff_utc = seen_since if seen_since.tzinfo is not None else seen_since.replace(tzinfo=UTC)
        try:
            with get_sync_session() as session:
                dialect_name = session.bind.dialect.name if session.bind else "postgresql"
                cutoff = cutoff_utc.replace(tzinfo=None) if dialect_name == "sqlite" else cutoff_utc
                update_result = session.execute(
                    update(ProviderModel)
                    .where(
                        ProviderModel.provider == normalized_provider,
                        ProviderModel.is_active.is_(True),
                        ProviderModel.last_synced_at < cutoff,
                    )
                    .values(is_active=False)
                )
                session.commit()
                deactivated = int(update_result.rowcount or 0)
                if deactivated:
                    logger.info(
                        "[catalog] Deactivated %d stale models for provider '%s' (unseen since %s)",
                        deactivated,
                        normalized_provider,
                        cutoff.isoformat(),
                    )
                return deactivated
        except Exception as exc:
            logger.error("[catalog] Failed to deactivate stale models for '%s': %s", normalized_provider, exc)
            return 0

    @classmethod
    def deactivate_model(cls, provider: str, model_id: str) -> bool:
        """Marks a specific `(provider, model_id)` inactive after confirmed provider deprecation/removal."""
        normalized_provider = (provider or "").strip().lower()
        normalized_model_id = (model_id or "").strip()[:120]
        if not normalized_provider or not normalized_model_id:
            return False
        try:
            with get_sync_session() as session:
                update_result = session.execute(
                    update(ProviderModel)
                    .where(
                        ProviderModel.provider == normalized_provider,
                        ProviderModel.model_id == normalized_model_id,
                        ProviderModel.is_active.is_(True),
                    )
                    .values(is_active=False)
                )
                session.commit()
                deactivated = bool(update_result.rowcount and update_result.rowcount > 0)
                if deactivated:
                    logger.warning(
                        "[catalog] Marked model '%s/%s' inactive after provider deprecation/removal",
                        normalized_provider,
                        normalized_model_id,
                    )
                return deactivated
        except Exception as exc:
            logger.debug(
                "[catalog] Could not deactivate model '%s/%s': %s",
                normalized_provider,
                normalized_model_id,
                exc,
            )
            return False

    @classmethod
    def default_model_for(cls, provider: str) -> str:
        full_catalog = cls.get_catalog()
        entry = full_catalog.get((provider or "").strip().lower())
        if entry and entry.get("default_model"):
            return entry["default_model"]
        models = entry.get("models", []) if entry else []
        return models[0] if models else ""

    @classmethod
    def models_for(cls, provider: str) -> list[str]:
        full_catalog = cls.get_catalog()
        entry = full_catalog.get((provider or "").strip().lower())
        return list(entry.get("models", [])) if entry else []

    @classmethod
    def opencode_models_for(cls, provider: str) -> list[str]:
        """Devuelve la intersección dinámica entre los modelos del proveedor y OpenCode (`models.dev`)."""
        full_catalog = cls.get_catalog()
        entry = full_catalog.get((provider or "").strip().lower())
        if not entry:
            return []
        if "opencode_models" in entry:
            return list(entry.get("opencode_models", []))
        return list(entry.get("models", []))

    @classmethod
    def opencode_default_model_for(cls, provider: str) -> str:
        full_catalog = cls.get_catalog()
        entry = full_catalog.get((provider or "").strip().lower())
        if not entry:
            return ""
        if entry.get("opencode_default_model"):
            return entry["opencode_default_model"]
        opencode_models = entry.get("opencode_models")
        if opencode_models:
            return opencode_models[0]
        return cls.default_model_for(provider)

    @classmethod
    def is_opencode_model_supported(cls, provider: str, model: str) -> bool:
        return PricingCatalogService.is_opencode_supported(provider, model)

    @classmethod
    def resolve_model(cls, provider: str, requested_model: str) -> str:
        """Tolerant model resolver: if requested_model is empty, returns default_model."""
        normalized_provider = (provider or "").strip().lower()
        cleaned_model = (requested_model or "").strip()
        if not cleaned_model:
            return cls.default_model_for(normalized_provider)
        return cleaned_model
