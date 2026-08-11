"""Downstream analyzer module for KOSMO propagation system.

Invokes LLM to evaluate downstream change impact and generate updated proposed_content for downstream documents.
"""

import json
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from app.modules.agents.propagation.schemas import DownstreamImpact

_DISCOVERY_KIT_DIR = Path(__file__).resolve().parents[4] / "framework-discovery-assistant-kit"
_ROADMAP_KIT_DIR = Path(__file__).resolve().parents[4] / "framework-roadmap-assistant-kit"

_DISCOVERY_PROPAGATION_SYSTEM_PATH = _DISCOVERY_KIT_DIR / "prompts" / "discovery-propagation-system.md"
_ROADMAP_PROPAGATION_SYSTEM_PATH = _ROADMAP_KIT_DIR / "prompts" / "roadmap-propagation-system.md"


def _load_propagation_system(source_doc_key: str = "discovery") -> str:
    try:
        path = (
            _ROADMAP_PROPAGATION_SYSTEM_PATH
            if source_doc_key == "roadmap"
            else _DISCOVERY_PROPAGATION_SYSTEM_PATH
        )
        if path.exists():
            return path.read_text(encoding="utf-8")
    except Exception as e:
        print(f"[_load_propagation_system] Warning: Could not read prompt file for {source_doc_key}: {e}")

    return (
        "Eres un Senior Product Architect & Change Impact Analyst. "
        "Evalúa si el cambio propuesto afecta al documento downstream y responde en JSON estricto."
    )


def parse_llm_json(content_text: str) -> dict | None:
    if not content_text:
        return None
    clean_text = content_text.strip()
    if "```json" in clean_text:
        clean_text = re.sub(r"^```json\s*", "", clean_text)
        clean_text = re.sub(r"\s*```$", "", clean_text)
    if "```" in clean_text:
        clean_text = re.sub(r"^```\s*", "", clean_text)
        clean_text = re.sub(r"\s*```$", "", clean_text)

    match = re.search(r"\{[\s\S]*\}", clean_text)
    if match:
        raw_json = match.group(0)
        try:
            return json.loads(raw_json, strict=False)
        except Exception as e1:
            try:
                # Sanitize control characters inside JSON text
                fixed_json = re.sub(r"[\x00-\x1f\x7f-\x9f]", lambda m: f"\\u{ord(m.group(0)):04x}", raw_json)
                return json.loads(fixed_json, strict=False)
            except Exception:
                pass
            print(f"[parse_llm_json] Fallback failed for JSON payload: {e1}", flush=True)
    return None


def analyze_downstream_impact(
    model: Any,
    source_original_content: str,
    source_proposed_content: str,
    proposed_change_summary: str,
    downstream_artifact: dict[str, Any],
    roadmap_context: str | None = None,
    source_doc_key: str = "discovery",
    upstream_brief_context: str | None = None,
) -> DownstreamImpact:
    """Analyze impact of source document (Discovery Brief or Roadmap) change on a downstream artifact (Roadmap or Specs)."""
    orig_content = downstream_artifact.get("content", "")
    art_name = downstream_artifact.get("name", "Artefacto")
    art_doc_key = downstream_artifact.get("doc_key", "")
    art_spec_id = downstream_artifact.get("spec_id")

    system_prompt = _load_propagation_system(source_doc_key=source_doc_key)

    if source_doc_key == "roadmap":
        brief_section = (
            f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de solo lectura):\n"
            f"```markdown\n{upstream_brief_context}\n```\n\n"
            if upstream_brief_context
            else ""
        )
        user_prompt = (
            f"{brief_section}"
            f"ROADMAP MAESTRO ANTERIOR:\n"
            f"```markdown\n{source_original_content}\n```\n\n"
            f"ROADMAP MAESTRO PROPUESTO (Fuente de Verdad de Módulos):\n"
            f"```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO PROPUESTO EN ROADMAP MAESTRO:\n"
            f"{proposed_change_summary}\n\n"
            f"DOCUMENTO DOWNSTREAM A ANALIZAR:\n"
            f"- Nombre: {art_name}\n"
            f"- Tipo (doc_key): {art_doc_key}\n"
            f"- Contenido Actual:\n```markdown\n{orig_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )
    else:
        roadmap_prompt_section = (
            f"\n\nROADMAP MAESTRO ACTUALIZADO (Dicta la lista de módulos exactos que DEBEN coincidir 1 a 1 en las Specs):\n"
            f"```markdown\n{roadmap_context}\n```\n"
            if (roadmap_context and art_doc_key == "specs")
            else ""
        )

        user_prompt = (
            f"DISCOVERY BRIEF ANTERIOR (Fuente de Verdad Original):\n"
            f"```markdown\n{source_original_content}\n```\n\n"
            f"DISCOVERY BRIEF PROPUESTO (Nueva Fuente de Verdad):\n"
            f"```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO PROPUESTO EN DISCOVERY BRIEF:\n"
            f"{proposed_change_summary}"
            f"{roadmap_prompt_section}\n\n"
            f"DOCUMENTO DOWNSTREAM A ANALIZAR:\n"
            f"- Nombre: {art_name}\n"
            f"- Tipo (doc_key): {art_doc_key}\n"
            f"- Contenido Actual:\n```markdown\n{orig_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )

    full_prompt = f"{system_prompt}\n\n{user_prompt}"

    try:
        res = model.invoke([HumanMessage(content=full_prompt)])
        content_text = getattr(res, "content", "")
        if isinstance(content_text, list):
            content_text = "".join(
                str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text
            )

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "impact_level" in parsed:
            impact_level = str(parsed.get("impact_level", "sin_cambio"))
            if impact_level not in ("sin_cambio", "cambio_menor", "cambio_mayor"):
                impact_level = "sin_cambio"

            reasoning = str(parsed.get("reasoning", "Análisis de impacto completado."))
            proposed_summary = str(parsed.get("proposed_summary", "Sin cambios necesarios."))
            changes = parsed.get("changes") if isinstance(parsed.get("changes"), list) else []

            p_content = str(parsed.get("proposed_content", ""))
            if impact_level == "sin_cambio" or not p_content.strip():
                p_content = orig_content
                changes = []

            return DownstreamImpact(
                doc_key=art_doc_key,
                spec_id=art_spec_id,
                name=art_name,
                impact_level=impact_level,  # type: ignore
                reasoning=reasoning,
                proposed_summary=proposed_summary,
                changes=changes,
                original_content=orig_content,
                proposed_content=p_content,
            )
    except Exception as e:
        print(f"[analyze_downstream_impact] Error evaluating {art_name}: {e}")

    # Fallback if evaluation fails
    return DownstreamImpact(
        doc_key=art_doc_key,
        spec_id=art_spec_id,
        name=art_name,
        impact_level="sin_cambio",
        reasoning="Sin modificación detectada (evaluación por defecto).",
        proposed_summary="Sin cambios necesarios.",
        changes=[],
        original_content=orig_content,
        proposed_content=orig_content,
    )
