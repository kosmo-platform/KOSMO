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

from app.modules.codegen.events import CodegenEvent, error_event, event, status_event

FILE_TOOLS = ("write", "edit", "apply_patch")
MAX_TEXT = 4000


class EngineEventParser(Protocol):
    def parse_line(self, line: str) -> Iterator[CodegenEvent]:
        """Convierte una línea del transporte del motor en eventos CodegenEvent."""
        ...


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)[:MAX_TEXT]
    except Exception:
        return str(value)[:MAX_TEXT]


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
            obj = json.loads(line)
        except Exception:
            return
        if not isinstance(obj, dict):
            return

        etype = obj.get("type") or ""
        part = obj.get("part") or {}
        if not isinstance(part, dict):
            part = {}
        props = obj.get("properties") or {}
        if not isinstance(props, dict):
            props = {}

        # ── Formato real de `run --format json` (v1.18) ────────────────────
        if etype in ("tool_use", "tool", "tool_call") or part.get("type") == "tool":
            yield from self._part_events(part)
            return

        if etype == "text":
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                yield event("text", text=text.strip()[:MAX_TEXT])
            return

        if etype in ("step_start", "step_finish"):
            # step_finish lleva reason/tokens; no aporta texto útil al feed.
            return

        # ── Defensivo: otras superficies/versiones ─────────────────────────
        if etype == "message.part.delta":
            delta = props.get("delta")
            if isinstance(delta, str) and delta.strip():
                yield event("text", text=delta.strip()[:MAX_TEXT])
            return

        if etype == "message.part.updated":
            yield from self._part_events(props.get("part") or {})
            return

        if etype == "message.updated":
            info = props.get("info") or {}
            if isinstance(info, dict):
                for p in info.get("parts") or []:
                    yield from self._part_events(p)
            return

        if etype == "session.diff":
            yield event("file_written", path=_stringify(props.get("path") or "diff"))
            return

        if etype == "session.error":
            err = props.get("error") or {}
            if isinstance(err, dict):
                message = err.get("message") or err.get("data") or str(err)[:500]
            else:
                message = str(err)[:500]
            yield error_event("agent_error", _stringify(message))
            return

        if etype == "session.status":
            detail = props.get("title") or props.get("key") or props.get("status") or ""
            if detail:
                yield status_event("running", _stringify(detail)[:200])
            return

        if etype == "tool.execute":
            tool = props.get("tool") or props.get("name") or props.get("command") or ""
            if tool:
                yield event("tool_call", tool=_stringify(tool), args=props.get("args") or {}, output="")
            return

        # Otros tipos (session.idle, etc.): ignorar (tolerancia).

    @staticmethod
    def _part_events(part: Any) -> Iterator[CodegenEvent]:
        if not isinstance(part, dict):
            return
        ptype = part.get("type")

        if ptype == "text":
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                yield event("text", text=text.strip()[:MAX_TEXT])
            return

        if ptype == "tool":
            state = part.get("state") or {}
            if not isinstance(state, dict):
                state = {}
            tool = part.get("tool") or ""
            args = state.get("input") or {}
            if not isinstance(args, dict):
                args = {}
            status = state.get("status")
            output = _stringify(state.get("output"))
            yield event("tool_call", tool=tool, args=args, output=output, status=status or "")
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

        # Partes desconocidas (step-start/step-finish/reasoning): ignorar.
