"""Adaptadores de formato por motor de generación → contrato único CodegenEvent.

Regla de arquitectura: los engines hablan **CodegenEvent** (el contrato canónico de
`events.py`); el formato de transporte de cada motor (NDJSON de opencode, JSON propio
de otro motor, callbacks, etc.) se traduce en un parser/adaptador específico.

- `EngineEventParser` (Protocol): firma que todo parser debe cumplir.
- `OpenCodeEventParser`: adaptador del NDJSON de `opencode run --format json` (v1.18).

Un motor futuro (p.ej. RemoteSandboxEngine) solo necesita implementar su propio parser y
emitir el mismo vocabulario: service/router/frontend no se tocan. Los parsers son
tolerantes: eventos desconocidos se ignoran (nunca rompen el stream).
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, Protocol

from app.core.crypto import redact_secrets
from app.modules.codegen.events import CodegenEvent, error_event, event, status_event

FILE_TOOLS = ("write", "edit", "apply_patch")
MAX_TEXT = 4000


class EngineEventParser(Protocol):
    def parse_line(self, line: str) -> Iterator[CodegenEvent]:
        """Convierte una línea del transporte del motor en eventos CodegenEvent."""
        ...


def _redact_args(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)[:MAX_TEXT]
    if isinstance(value, dict):
        return {arg_key: _redact_args(arg_value) for arg_key, arg_value in value.items()}
    if isinstance(value, list):
        return [_redact_args(item) for item in value]
    return value


def _format_and_redact_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return redact_secrets(value)[:MAX_TEXT]
    try:
        return redact_secrets(json.dumps(value, ensure_ascii=False))[:MAX_TEXT]
    except Exception:
        return redact_secrets(str(value))[:MAX_TEXT]


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _as_float(value: Any) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def _extract_step_usage(parsed_event: dict, part: dict, properties: dict) -> dict | None:
    sources = (part, properties, parsed_event)
    tokens = next(
        (
            source["tokens"]
            for source in sources
            if isinstance(source.get("tokens"), dict) and source.get("tokens")
        ),
        {},
    )
    cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
    input_tokens = _as_int(tokens.get("input", tokens.get("input_tokens", tokens.get("prompt_tokens"))))
    output_tokens = _as_int(tokens.get("output", tokens.get("output_tokens", tokens.get("completion_tokens"))))
    reasoning_tokens = _as_int(tokens.get("reasoning", tokens.get("reasoning_tokens")))
    cached_input_tokens = _as_int(
        cache.get("read", tokens.get("cache_read", tokens.get("cache_read_input_tokens")))
    )
    cache_creation_tokens = _as_int(
        cache.get("write", tokens.get("cache_write", tokens.get("cache_creation_input_tokens")))
    )
    cost = _as_float(
        next(
            (source["cost"] for source in sources if source.get("cost") is not None),
            0.0,
        )
    )
    if not any(
        (input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, cache_creation_tokens, cost)
    ):
        return None
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "reasoning_tokens": reasoning_tokens,
        "cached_input_tokens": cached_input_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "cost": cost,
    }


class OpenCodeEventParser:
    """NDJSON de `opencode run --format json` → CodegenEvent.

    Formato REAL verificado con probe en opencode v1.18.25: `step_start`, `tool_use`
    (part.type="tool" con state.input/output), `text` (part.type="text"), `step_finish`.
    Los linters (static-lint) llegan como `tool_use` de bash: su salida es el
    "diagnóstico" natural del run (no hay evento diagnostic propio).
    Se conservan mapeos defensivos (`message.part.*`, `session.*`) por si cambia la
    superficie; eventos desconocidos se ignoran.
    """

    def parse_line(self, line: str) -> Iterator[CodegenEvent]:
        try:
            parsed_event = json.loads(line)
        except Exception:
            return
        if not isinstance(parsed_event, dict):
            return

        event_type = parsed_event.get("type") or ""
        part = parsed_event.get("part") or {}
        if not isinstance(part, dict):
            part = {}
        properties = parsed_event.get("properties") or {}
        if not isinstance(properties, dict):
            properties = {}

        session_id = None
        for source in (parsed_event, properties, part):
            for key in ("sessionID", "session_id", "sessionId"):
                candidate = source.get(key) if isinstance(source, dict) else None
                if isinstance(candidate, str) and candidate.strip():
                    session_id = candidate.strip()
                    break
            if session_id:
                break
        if session_id:
            yield event("session", session_id=session_id)

        # ── Formato real de `run --format json` (v1.18) ────────────────────
        if event_type in ("tool_use", "tool", "tool_call") or part.get("type") == "tool":
            yield from self._part_events(part)
            return

        if event_type == "text":
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                yield event("text", text=redact_secrets(text.strip())[:MAX_TEXT])
            return

        if event_type in ("step_finish", "step-finish") or part.get("type") in (
            "step_finish",
            "step-finish",
        ):
            usage = _extract_step_usage(parsed_event, part, properties)
            if usage:
                yield event("usage", **usage)
            return

        if event_type in ("step_start", "step-start") or part.get("type") in (
            "step_start",
            "step-start",
        ):
            return

        # ── Defensivo: otras superficies/versiones ─────────────────────────
        if event_type == "message.part.delta":
            delta = properties.get("delta")
            if isinstance(delta, str) and delta.strip():
                yield event("text", text=redact_secrets(delta.strip())[:MAX_TEXT])
            return

        if event_type == "message.part.updated":
            yield from self._part_events(properties.get("part") or {})
            return

        if event_type == "message.updated":
            info = properties.get("info") or {}
            if isinstance(info, dict):
                for part_item in info.get("parts") or []:
                    yield from self._part_events(part_item)
            return

        if event_type == "session.diff":
            yield event("file_written", path=_format_and_redact_text(properties.get("path") or "diff"))
            return

        if event_type in ("error", "session.error"):
            error_detail = parsed_event.get("error") if event_type == "error" else properties.get("error")
            if error_detail is None:
                error_detail = properties.get("error") or parsed_event.get("error") or {}
            status_code = None
            if isinstance(error_detail, dict):
                err_data = error_detail.get("data") if isinstance(error_detail.get("data"), dict) else {}
                status_code = err_data.get("statusCode") or error_detail.get("statusCode")
                message = (
                    error_detail.get("message")
                    or err_data.get("message")
                    or error_detail.get("data")
                    or error_detail.get("name")
                    or str(error_detail)[:500]
                )
            else:
                message = str(error_detail)[:500]
            extra_payload: dict[str, Any] = {"transient": True}
            if status_code is not None:
                extra_payload["status_code"] = status_code
            yield error_event("agent_error", _format_and_redact_text(message), **extra_payload)
            return

        if event_type == "session.status":
            detail = properties.get("title") or properties.get("key") or properties.get("status") or ""
            if detail:
                yield status_event("running", _format_and_redact_text(detail)[:200])
            return

        if event_type == "tool.execute":
            tool = properties.get("tool") or properties.get("name") or properties.get("command") or ""
            if tool:
                yield event(
                    "tool_call",
                    tool=_format_and_redact_text(tool),
                    args=_redact_args(properties.get("args") or {}),
                    output="",
                )
            return

        # Otros tipos (session.idle, etc.): ignorar (tolerancia).

    @staticmethod
    def _part_events(part: Any) -> Iterator[CodegenEvent]:
        if not isinstance(part, dict):
            return
        part_type = part.get("type")

        if part_type == "text":
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                yield event("text", text=redact_secrets(text.strip())[:MAX_TEXT])
            return

        if part_type == "tool":
            state = part.get("state") or {}
            if not isinstance(state, dict):
                state = {}
            tool = part.get("tool") or ""
            args = state.get("input") or {}
            if not isinstance(args, dict):
                args = {}
            status = state.get("status")
            raw_output = state.get("output")
            if raw_output in (None, ""):
                raw_output = state.get("error")
            output = _format_and_redact_text(raw_output)
            yield event("tool_call", tool=tool, args=_redact_args(args), output=output, status=status or "")
            if status == "completed" and tool in FILE_TOOLS:
                # v1.18 usa input.filePath (camelCase) en write; otros tools usan file_path.
                meta = state.get("metadata") or {}
                path = (
                    args.get("filePath")
                    or args.get("file_path")
                    or (meta.get("filepath") if isinstance(meta, dict) else None)
                    or ""
                )
                if path:
                    yield event("file_written", path=str(path))
            return

        if part_type in ("step_finish", "step-finish"):
            usage = _extract_step_usage({}, part, {})
            if usage:
                yield event("usage", **usage)
            return

        # Partes desconocidas (step-start/reasoning): ignorar.
