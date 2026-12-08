from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .schemas import DiscoveredModel, RequestConfig


class BaseModelAdapter(ABC):
    """Abstract Strategy/Adapter interface for AI model providers."""

    provider: str

    @abstractmethod
    def build_request(self, api_key: str) -> RequestConfig:
        """Builds URL, headers and query parameters to fetch models from the provider."""
        pass

    @abstractmethod
    def parse_models(self, payload: dict[str, Any]) -> list[DiscoveredModel]:
        """Parses the raw JSON response and returns sanitized conversational models."""
        pass

    def next_page_params(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Optional pagination hook for providers whose model list endpoint is paginated."""
        return None
