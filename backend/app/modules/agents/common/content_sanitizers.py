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


_NON_TEXT_BLOCK_TYPES = frozenset({
    "thinking",
    "redacted_thinking",
    "reasoning",
    "reasoning_content",
    "tool_use",
    "tool_call",
    "server_tool_use",
})


def extract_response_text(model_response) -> str:
    raw_content = getattr(model_response, "content", None)
    if raw_content is None and isinstance(model_response, str):
        return model_response
    if isinstance(raw_content, list):
        parts: list[str] = []
        for block in raw_content:
            if isinstance(block, str):
                parts.append(block)
                continue
            if isinstance(block, dict):
                block_type = str(block.get("type") or "").strip().lower()
                if block_type in _NON_TEXT_BLOCK_TYPES or block.get("thought") is True:
                    continue
                text_val = block.get("text")
                if isinstance(text_val, str) and text_val:
                    parts.append(text_val)
                elif block_type in ("text", "output_text") and text_val is not None:
                    parts.append(str(text_val))
                continue
            if getattr(block, "thought", False):
                continue
            text_attr = getattr(block, "text", None)
            if isinstance(text_attr, str) and text_attr:
                parts.append(text_attr)
        return "".join(parts)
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


def compact_design_classes_for_prompt(raw_design: str | None) -> str:
    """
    Strips visual canvas coordinates (bounds, x, y, width, height, strokeColor, owner, etc.)
    and outputs a concise, semantic representation of classes and relationships for LLM prompts.
    """
    if not raw_design or not raw_design.strip():
        return ""

    text = raw_design.strip()
    json_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, flags=re.IGNORECASE)
    candidate_json = json_match.group(1).strip() if json_match else text

    try:
        import json_repair
        data = json_repair.loads(candidate_json)
    except Exception:
        return text

    if not isinstance(data, dict):
        return text

    lines: list[str] = []

    elements = data.get("elements")
    if isinstance(elements, dict) and elements:
        lines.append("### Clases y Componentes de Arquitectura")
        for _elem_id, elem in elements.items():
            if not isinstance(elem, dict):
                continue
            name = elem.get("name")
            if not name:
                continue
            elem_type = elem.get("type", "Class")
            attrs = [str(a) for a in elem.get("attributes", []) if a]
            methods = [str(m) for m in elem.get("methods", []) if m]

            detail = f"- **{name}** ({elem_type})"
            lines.append(detail)
            if attrs:
                lines.append(f"  - Atributos: {', '.join(attrs)}")
            if methods:
                lines.append(f"  - Métodos: {', '.join(methods)}")

        rels = data.get("relationships")
        if isinstance(rels, dict) and rels:
            lines.append("\n### Relaciones")
            for _rel_id, rel in rels.items():
                if not isinstance(rel, dict):
                    continue
                source_id = rel.get("source", {}).get("element") if isinstance(rel.get("source"), dict) else rel.get("source")
                target_id = rel.get("target", {}).get("element") if isinstance(rel.get("target"), dict) else rel.get("target")
                source_name = elements.get(source_id, {}).get("name", source_id) if isinstance(elements.get(source_id), dict) else source_id
                target_name = elements.get(target_id, {}).get("name", target_id) if isinstance(elements.get(target_id), dict) else target_id
                rel_type = rel.get("type", "Relationship")
                if source_name and target_name:
                    lines.append(f"- {source_name} -> {target_name} ({rel_type})")

        return "\n".join(lines)

    classes = data.get("classes")
    if isinstance(classes, list) and classes:
        lines.append("### Clases y Componentes de Arquitectura")
        for cls in classes:
            if not isinstance(cls, dict):
                continue
            name = cls.get("name")
            if not name:
                continue
            attrs = [str(a) for a in cls.get("attributes", []) if a]
            methods = [str(m) for m in cls.get("methods", []) if m]
            lines.append(f"- **{name}**")
            if attrs:
                lines.append(f"  - Atributos: {', '.join(attrs)}")
            if methods:
                lines.append(f"  - Métodos: {', '.join(methods)}")

        rels = data.get("relationships")
        if isinstance(rels, list) and rels:
            lines.append("\n### Relaciones")
            for rel in rels:
                if isinstance(rel, dict):
                    src = rel.get("source")
                    tgt = rel.get("target")
                    rel_type = rel.get("type", "Association")
                    if src and tgt:
                        lines.append(f"- {src} -> {tgt} ({rel_type})")

        return "\n".join(lines)

    return candidate_json
