"""Canonical provider/model catalog — single source of truth for LLM providers.

Delegates dynamically to ProviderCatalogService in app.core.catalog, falling back to
default_catalog.json for cold starts.
"""
from typing import Any

from app.core.catalog.service import ProviderCatalogService

LLM_PROVIDERS: tuple[str, ...] = ProviderCatalogService.get_llm_providers()


def entry_for(provider: str) -> dict[str, Any] | None:
    catalog = ProviderCatalogService.get_catalog()
    return catalog.get((provider or "").strip().lower())


def default_model_for(provider: str) -> str:
    return ProviderCatalogService.default_model_for(provider)


def small_model_for(provider: str) -> str:
    return ProviderCatalogService.small_model_for(provider)


def models_for(provider: str) -> list[str]:
    return ProviderCatalogService.models_for(provider)


def opencode_models_for(provider: str) -> list[str]:
    return ProviderCatalogService.opencode_models_for(provider)


def opencode_default_model_for(provider: str) -> str:
    return ProviderCatalogService.opencode_default_model_for(provider)


def is_opencode_model_supported(provider: str, model: str) -> bool:
    return ProviderCatalogService.is_opencode_model_supported(provider, model)


def deactivate_model(provider: str, model_id: str) -> bool:
    return ProviderCatalogService.deactivate_model(provider, model_id)


def catalog_public() -> dict[str, dict[str, Any]]:
    """Public catalog payload exposed via GET /providers/catalog."""
    return ProviderCatalogService.get_catalog()
