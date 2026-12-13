"""Shared JSON extraction and repair utilities for LLM responses."""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

import json_repair


def strip_markdown_fences(raw_text: str) -> str:
    """Removes outer ```json / ``` Markdown code fences around a payload."""
    cleaned = str(raw_text or "").strip()
    if "```json" in cleaned:
        cleaned = re.sub(r"^```json\s*", "", cleaned, flags=re.MULTILINE)
        cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
    elif "```" in cleaned:
        cleaned = re.sub(r"^```\s*", "", cleaned, flags=re.MULTILINE)
        cleaned = re.sub(r"\s*```$", "", cleaned, flags=re.MULTILINE)
    return cleaned.strip()


def parse_repaired_json(raw_text: str) -> Any:
    """Parses JSON from an LLM string, stripping fences and tolerating formatting quirks."""
    if not raw_text:
        return None

    clean_text = strip_markdown_fences(raw_text)
    if not clean_text:
        return None

    try:
        return json_repair.loads(clean_text)
    except Exception:
        pass

    braced_match = re.search(r"\{[\s\S]*\}", clean_text)
    if braced_match:
        json_candidate = braced_match.group(0)
        try:
            return json_repair.loads(json_candidate)
        except Exception:
            pass
        try:
            return json.loads(json_candidate, strict=False)
        except Exception:
            pass

    return None


def parse_repaired_json_object(
    raw_text: str,
    *,
    required_keys: Iterable[str] = (),
) -> dict[str, Any] | None:
    """Parses a JSON object from an LLM response and validates optional required keys."""
    parsed = parse_repaired_json(raw_text)
    if not isinstance(parsed, dict):
        return None
    if any(required_key not in parsed for required_key in required_keys):
        return None
    return parsed
