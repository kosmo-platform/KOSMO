"""Contrato de eventos del módulo codegen (transport-agnostic).

Un único contrato alimenta la consola (CLI), el SSE del navegador y cualquier motor
de generación. Los adaptadores de formato por motor viven en `parsers.py`
(EngineEventParser): este módulo NO conoce a opencode.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class CodegenEvent:
    kind: str  # status | text | tool_call | file_written | done | error
    payload: dict[str, Any] = field(default_factory=dict)
    seq: int | None = None


def event(kind: str, **payload: Any) -> CodegenEvent:
    return CodegenEvent(kind=kind, payload=payload)


def to_sse(ev: CodegenEvent) -> str:
    if ev.kind == "ping":
        return ": keepalive\n\n"
    data = dict(ev.payload)
    if ev.seq is not None:
        data["seq"] = ev.seq
    return f"event: {ev.kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def error_event(code: str, message: str, **extra: Any) -> CodegenEvent:
    return event("error", code=code, message=message, **extra)


def status_event(phase: str, detail: str = "") -> CodegenEvent:
    return event("status", phase=phase, detail=detail)


def done_event(status: str, **payload: Any) -> CodegenEvent:
    return event("done", status=status, **payload)


def dump(ev: CodegenEvent) -> str:
    return json.dumps(asdict(ev), ensure_ascii=False)
