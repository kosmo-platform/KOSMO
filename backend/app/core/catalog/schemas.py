from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DiscoveredModel:
    """Canonical model entity discovered from a provider's official API."""

    id: str
    display_name: str
    context_window: int | None = None
    is_reasoning: bool = False


@dataclass(frozen=True)
class RequestConfig:
    """HTTP request specification for querying a provider's model endpoint."""

    url: str
    headers: dict[str, str]
    params: dict[str, Any]
