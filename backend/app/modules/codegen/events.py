"""Contrato de eventos del módulo codegen (transport-agnostic).

Un único contrato alimenta la consola (CLI), el SSE del navegador y cualquier motor
de generación. Los adaptadores de formato por motor viven en `parsers.py`
(EngineEventParser): este módulo NO conoce a opencode.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

CODEGEN_EXECUTION_PHASES: tuple[dict[str, Any], ...] = (
    {"phase_id": "queued", "order": 0, "requires_github_sync": False},
    {"phase_id": "preparing", "order": 1, "requires_github_sync": False},
    {"phase_id": "cloning", "order": 1, "requires_github_sync": False},
    {"phase_id": "running", "order": 2, "requires_github_sync": False},
    {"phase_id": "verifying", "order": 3, "requires_github_sync": False},
    {"phase_id": "pushing", "order": 4, "requires_github_sync": True},
)


@dataclass
class CodegenEvent:
    kind: str  # status | text | tool_call | file_written | done | error
    payload: dict[str, Any] = field(default_factory=dict)
    seq: int | None = None


def event(kind: str, **payload: Any) -> CodegenEvent:
    return CodegenEvent(kind=kind, payload=payload)


def to_sse(codegen_event: CodegenEvent) -> str:
    if codegen_event.kind == "ping":
        return ": keepalive\n\n"
    data = dict(codegen_event.payload)
    if codegen_event.seq is not None:
        data["seq"] = codegen_event.seq
    return f"event: {codegen_event.kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def error_event(code: str, message: str, **extra: Any) -> CodegenEvent:
    return event("error", code=code, message=message, **extra)


def status_event(phase: str, detail: str = "") -> CodegenEvent:
    return event("status", phase=phase, detail=detail)


def done_event(status: str, **payload: Any) -> CodegenEvent:
    return event("done", status=status, **payload)
