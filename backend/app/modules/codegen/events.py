"""Contrato de eventos del módulo codegen (transport-agnostic).

Un único contrato alimenta la consola (CLI) y el SSE del navegador. El bridge
convierte el NDJSON de `opencode run --format json` en CodegenEvent.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any

FILE_TOOLS = ("write", "edit", "apply_patch")


@dataclass
class CodegenEvent:
    kind: str  # status | text | tool_call | file_written | done | error
    payload: dict[str, Any] = field(default_factory=dict)
    seq: int | None = None


def event(kind: str, **payload: Any) -> CodegenEvent:
    return CodegenEvent(kind=kind, payload=payload)


def to_sse(ev: CodegenEvent) -> str:
    data = dict(ev.payload)
    if ev.seq is not None:
        data["seq"] = ev.seq
    return f"event: {ev.kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)[:4000]
    except Exception:
        return str(value)[:4000]


def parse_ndjson(line: str) -> Iterator[CodegenEvent]:
    """Mapea una línea NDJSON de opencode (`run --format json`) a eventos.

    v1 event types relevantes: message.updated / message.part.updated /
    message.part.delta / session.diff / session.error / session.status.
    Los linters (static-lint) llegan como tool_call de bash: su salida es el
    "diagnóstico" natural del run (no hay evento diagnostic propio en v1).
    """
    try:
        obj = json.loads(line)
    except Exception:
        return

    etype = obj.get("type") or ""
    props = obj.get("properties") or {}

    if etype == "message.part.delta":
        delta = props.get("delta")
        if isinstance(delta, str) and delta.strip():
            yield event("text", text=delta)
        return

    if etype == "message.part.updated":
        part = props.get("part") or {}
        if part.get("type") == "text" and part.get("text"):
            yield event("text", text=part["text"])
        elif part.get("type") == "tool":
            state = part.get("state") or {}
            tool = part.get("tool") or ""
            args = state.get("input") or {}
            output = _stringify(state.get("output"))
            yield event("tool_call", tool=tool, args=args, output=output)
            if state.get("status") == "completed" and tool in FILE_TOOLS:
                path = args.get("file_path") or args.get("path") or ""
                if path:
                    yield event("file_written", path=str(path))
        return

    if etype == "session.diff":
        yield event("file_written", path=_stringify(props.get("path") or "diff"))
        return

    if etype == "session.error":
        err = props.get("error") or {}
        message = err.get("message") or err.get("data") or str(err)[:500]
        yield event("error", code="agent_error", message=_stringify(message))
        return


def error_event(code: str, message: str) -> CodegenEvent:
    return event("error", code=code, message=message)


def status_event(phase: str, detail: str = "") -> CodegenEvent:
    return event("status", phase=phase, detail=detail)


def done_event(status: str, **payload: Any) -> CodegenEvent:
    return event("done", status=status, **payload)


def dump(ev: CodegenEvent) -> str:
    return json.dumps(asdict(ev), ensure_ascii=False)
