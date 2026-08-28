import json
import re

import json_repair


def parse_quality_gates_json(content_text: str) -> dict | None:
    """
    Robust generic JSON parser for Quality Gates LLM responses.
    Uses json_repair to auto-fix formatting anomalies, unescaped quotes and markdown blocks.
    """
    if not content_text:
        return None

    clean_text = str(content_text).strip()
    # Remove markdown code fences
    if "```json" in clean_text:
        clean_text = re.sub(r"^```json\s*", "", clean_text, flags=re.MULTILINE)
        clean_text = re.sub(r"\s*```$", "", clean_text, flags=re.MULTILINE)
    elif "```" in clean_text:
        clean_text = re.sub(r"^```\s*", "", clean_text, flags=re.MULTILINE)
        clean_text = re.sub(r"\s*```$", "", clean_text, flags=re.MULTILINE)

    clean_text = clean_text.strip()

    # 1. Primary: direct json_repair
    try:
        parsed = json_repair.loads(clean_text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    # 2. Fallback: match outermost JSON braces
    match = re.search(r"\{[\s\S]*\}", clean_text)
    if match:
        json_str = match.group(0)
        try:
            parsed = json_repair.loads(json_str)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
        try:
            parsed = json.loads(json_str, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

    return None
