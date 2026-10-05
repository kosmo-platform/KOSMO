"""Canonical provider/model catalog — single source of truth for LLM providers.

The frontend consumes this catalog through GET /providers/catalog and keeps a
static copy in constants.ts only as a loading fallback. The database stores
user choices (provider/model per slot), not catalog data.
"""

from typing import Any

from app.core.model_metadata import model_metadata_for


class _Entry(dict):
    def __getattr__(self, name: str) -> Any:
        return self[name]


PROVIDER_CATALOG: dict[str, dict[str, Any]] = {
    "openai": {
        "label": "OpenAI",
        "models": ["gpt-4o", "gpt-4o-mini", "o3", "gpt-5-mini"],
        "default_model": "gpt-4o",
        "small_model": "gpt-4o-mini",
        "key_url": "https://platform.openai.com/api-keys",
        "key_prefix": "sk-",
    },
    "google": {
        "label": "Google (Gemini)",
        "models": [
            "gemini-2.5-pro",
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-3.1-flash-lite",
        ],
        "default_model": "gemini-2.5-flash",
        "small_model": "gemini-2.5-flash-lite",
        "key_url": "https://aistudio.google.com/apikey",
        "key_prefix": "AIza",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "models": [
            "claude-sonnet-4-5",
            "claude-haiku-4-5",
            "claude-opus-4-5",
            "claude-sonnet-5",
        ],
        "default_model": "claude-sonnet-4-5",
        "small_model": "claude-haiku-4-5",
        "key_url": "https://console.anthropic.com/keys",
        "key_prefix": "sk-ant-",
    },
    "deepseek": {
        "label": "DeepSeek",
        "models": ["deepseek-flash", "deepseek-v4-pro", "deepseek-v4-flash"],
        "default_model": "deepseek-flash",
        "small_model": "deepseek-flash",
        "key_url": "https://platform.deepseek.com/api_keys",
        "key_prefix": "sk-",
    },
    "github": {
        "label": "GitHub (OAuth)",
        "models": [],
        "default_model": "",
        "small_model": "",
        "key_url": "https://github.com",
        "key_prefix": "gh",
    },
}

LLM_PROVIDERS = ("openai", "google", "anthropic", "deepseek")


def entry_for(provider: str) -> dict[str, Any] | None:
    return PROVIDER_CATALOG.get(provider)


def default_model_for(provider: str) -> str:
    entry = PROVIDER_CATALOG.get(provider)
    return entry["default_model"] if entry else ""


def small_model_for(provider: str) -> str:
    entry = PROVIDER_CATALOG.get(provider)
    return entry["small_model"] if entry else ""


def models_for(provider: str) -> list[str]:
    entry = PROVIDER_CATALOG.get(provider)
    return list(entry["models"]) if entry else []


def catalog_public() -> dict[str, dict[str, Any]]:
    """Public catalog payload exposed via GET /providers/catalog."""
    return {
        provider: {
            "label": entry["label"],
            "models": list(entry["models"]),
            "key_url": entry["key_url"],
            "key_prefix": entry["key_prefix"],
            "is_llm": provider in LLM_PROVIDERS,
            "default_model": entry["default_model"],
            "model_details": model_metadata_for(provider),
        }
        for provider, entry in PROVIDER_CATALOG.items()
    }
