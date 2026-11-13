from __future__ import annotations

from .adapters import (
    AnthropicModelAdapter,
    DeepSeekModelAdapter,
    GoogleModelAdapter,
    OpenAIModelAdapter,
)
from .base_adapter import BaseModelAdapter

_ADAPTERS: dict[str, BaseModelAdapter] = {
    "openai": OpenAIModelAdapter(),
    "google": GoogleModelAdapter(),
    "anthropic": AnthropicModelAdapter(),
    "deepseek": DeepSeekModelAdapter(),
}


def get_model_adapter(provider: str) -> BaseModelAdapter | None:
    """Returns the adapter instance for the specified provider."""
    return _ADAPTERS.get((provider or "").strip().lower())


def supported_adapters() -> tuple[str, ...]:
    """Returns all supported provider keys."""
    return tuple(_ADAPTERS.keys())
