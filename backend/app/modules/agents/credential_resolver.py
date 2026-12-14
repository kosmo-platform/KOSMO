"""Shared LLM credential resolution helper for agent and quality-gate routers."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.core.provider_catalog import LLM_PROVIDERS, default_model_for


def resolve_slot_provider_model_and_key(
    keys: dict[str, str],
    slot_config: dict[str, Any],
    requested_provider: str | None = None,
    requested_model: str | None = None,
) -> tuple[str, str, str]:
    """Resolves (provider, model_name, api_key) strictly for the configured or requested provider."""
    provider = (requested_provider or slot_config.get("provider") or "").strip()
    model_name = requested_model or (
        (slot_config.get("model") or default_model_for(provider)) if provider else ""
    )

    api_key = keys.get(provider) if provider else ""
    if not provider:
        for fallback_provider, candidate_key in keys.items():
            if candidate_key and fallback_provider in LLM_PROVIDERS:
                provider = fallback_provider
                api_key = candidate_key
                model_name = requested_model or default_model_for(fallback_provider)
                break

    if not provider or not api_key:
        target_label = provider or "LLM"
        raise HTTPException(
            status_code=400,
            detail=f"No API key configured for {target_label}. Add it in Settings → API Keys.",
        )

    return provider, model_name, api_key
