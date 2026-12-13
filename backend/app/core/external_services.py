"""Shared external service endpoints, SSE headers, and canonical document-key helpers."""
from __future__ import annotations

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
    {"", "ninguna", "ninguna.", "ninguno", "n/a", "na", "none", "sin dependencias"}
)


def to_agent_slot_stage_key(document_key: str) -> str:
    """Maps a persisted document key (e.g. 'brief') to its agent slot stage key ('discovery')."""
    return "discovery" if document_key == "brief" else document_key


def to_persisted_document_key(document_key: str) -> str:
    """Maps a stage key (e.g. 'discovery') to its persisted document key ('brief')."""
    return "brief" if document_key == "discovery" else document_key
