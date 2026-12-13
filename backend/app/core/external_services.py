"""Shared external service endpoints, SSE headers, and canonical document-key helpers."""
from __future__ import annotations

from typing import Any

GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_WEB_BASE_URL = "https://github.com"
RENDER_API_BASE_URL = "https://api.render.com/v1"
RENDER_DASHBOARD_BASE_URL = "https://dashboard.render.com"

SSE_STREAM_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

EMPTY_DEPENDENCY_MARKERS: frozenset[str] = frozenset(
    {"", "ninguna", "ninguna.", "ningunas", "ninguno", "n/a", "na", "none", "sin dependencias", "[]"}
)


def is_empty_dependency_label(raw_value: Any) -> bool:
    """True when a dependency token or text represents absence of upstream dependencies."""
    if raw_value is None:
        return True
    return str(raw_value).strip().lower() in EMPTY_DEPENDENCY_MARKERS


def to_agent_slot_stage_key(document_key: str) -> str:
    """Maps a persisted document key (e.g. 'brief') to its agent slot stage key ('discovery')."""
    return "discovery" if document_key == "brief" else document_key


def to_persisted_document_key(document_key: str) -> str:
    """Maps a stage key (e.g. 'discovery') to its persisted document key ('brief')."""
    return "brief" if document_key == "discovery" else document_key
