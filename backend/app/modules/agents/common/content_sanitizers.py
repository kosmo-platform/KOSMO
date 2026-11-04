import re
from typing import Any


def strip_markdown_code_fences(raw_content: str | None) -> str:
    if not raw_content:
        return ""
    cleaned = raw_content.strip()
    if cleaned.startswith("```markdown"):
        cleaned = cleaned[len("```markdown"):].strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:].strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()
    return cleaned.strip()


def sanitize_brief_text(content: str | None) -> str | None:
    if not content:
        return content
    cleaned = re.sub(
        r"##\s*(?:Especificaciones\s+del\s+Producto\s+por\s+Módulo|Product\s+Specifications\s+by\s+Module)[\s\S]*?(?=\n##\s|\Z)",
        "",
        content,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"##\s*(?:Matriz\s+de\s+Dependencias\s+entre\s+Módulos|Dependency\s+Matrix\s+between\s+Modules)[\s\S]*?(?=\n##\s|\Z)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def sanitize_roadmap_text(content: str | None) -> str | None:
    if not content:
        return content
    cleaned = re.sub(r"<[\uFF5C|]{2}DSML[\uFF5C|]{2}[\s\S]*?</[\uFF5C|]{2}DSML[\uFF5C|]{2}\s*calls>", "", content, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[\uFF5C|]{2}[\s\S]*?[\uFF5C|]{2}>", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_design_payloads(raw_content: str) -> tuple[str, str]:
    if not raw_content:
        return "", ""

    directory_tree_content = ""
    apollon_classes_content = ""

    first_section_match = re.search(r"##\s*1\.?\s*Árbol\s+de\s+Directorios[^\n]*\n([\s\S]*?)(?=##\s*2\.|\Z)", raw_content, re.IGNORECASE)
    second_section_match = re.search(r"##\s*2\.?\s*(?:Diagrama|Especificación)[^\n]*\n([\s\S]*)", raw_content, re.IGNORECASE)

    if first_section_match:
        section_body = first_section_match.group(1).strip()
        tree_fence = re.search(r"```(?:text)?\s*\n([\s\S]*?)\n```", section_body, re.IGNORECASE)
        directory_tree_content = tree_fence.group(1).strip() if tree_fence else section_body
    if second_section_match:
        section_body = second_section_match.group(1).strip()
        json_fence = re.search(r"```(?:json)?\s*\n([\s\S]*?)\n```", section_body, re.IGNORECASE)
        apollon_classes_content = json_fence.group(1).strip() if json_fence else section_body

    if not directory_tree_content or not apollon_classes_content:
        fallback_tree_match = re.search(r"```(?:text)?\s*\n(src/[\s\S]*?)\n```", raw_content)
        if fallback_tree_match:
            directory_tree_content = fallback_tree_match.group(1).strip()
            remaining_content = (raw_content[:fallback_tree_match.start()] + "\n" + raw_content[fallback_tree_match.end():]).strip()
            json_fence = re.search(r"```(?:json)?\s*\n([\s\S]*?)\n```", remaining_content, re.IGNORECASE)
            apollon_classes_content = json_fence.group(1).strip() if json_fence else remaining_content
        else:
            apollon_classes_content = raw_content.strip()
            directory_tree_content = ""

    return directory_tree_content, apollon_classes_content


def validate_minimum_length(content: str | None, minimum_characters: int = 50, error_message: str = "Generated content is insufficient.") -> None:
    if not content or len(content.strip()) < minimum_characters:
        raise RuntimeError(error_message)


_clean_markdown_fences = strip_markdown_code_fences
sanitize_brief_content = sanitize_brief_text
sanitize_roadmap_content = sanitize_roadmap_text
_extract_design_artifacts = extract_design_payloads


def extract_response_text(model_response) -> str:
    raw_content = getattr(model_response, "content", "")
    if isinstance(raw_content, list):
        return "".join(
            str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in raw_content
        )
    return str(raw_content or "")


def is_model_output_truncated(model_response: Any) -> tuple[bool, str | None]:
    metadata = getattr(model_response, "response_metadata", {}) or {}
    finish_reason = str(metadata.get("finish_reason") or "").lower()
    stop_reason = str(metadata.get("stop_reason") or "").lower()

    if finish_reason in ("length", "max_tokens") or stop_reason in (
        "max_tokens",
        "length",
        "model_context_window_exceeded",
    ):
        return True, finish_reason or stop_reason

    return False, None
