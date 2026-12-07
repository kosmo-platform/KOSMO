"""Downstream analyzer module for KOSMO propagation system.

Invokes LLM to evaluate downstream change impact and generate updated proposed_content for downstream documents.
"""

import json
import logging
import re
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import json_repair
from langchain_core.messages import HumanMessage, SystemMessage

from app.modules.agents.common.content_sanitizers import extract_response_text
from app.modules.agents.common.document_language import DOCUMENT_PHASES, DocumentLanguageModel
from app.modules.agents.propagation.schemas import DownstreamImpact
from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback

_USAGE_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar(
    "kosmo_propagation_usage", default=None
)


def set_usage_context(value: dict[str, Any] | None):
    return _USAGE_CONTEXT.set(value)


def reset_usage_context(token) -> None:
    _USAGE_CONTEXT.reset(token)


def _usage_tracker(source_doc_key: str) -> TokenUsageLoggerCallback | None:
    context = _USAGE_CONTEXT.get()
    if not context:
        return None
    return TokenUsageLoggerCallback(
        project_id=context["project_id"],
        user_id=context["user_id"],
        feature="propagation",
        stage=f"Propagation:{source_doc_key}",
        agent_role="Analizador de Impacto",
        provider=context["provider"],
        model=context["model"],
        access_token=context.get("access_token"),
    )

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parents[4]
_DISCOVERY_PROPAGATION_SYSTEM_PATH = _BASE_DIR / "framework-discovery-assistant-kit" / "prompts" / "discovery-propagation-system.md"
_ROADMAP_PROPAGATION_SYSTEM_PATH = _BASE_DIR / "framework-roadmap-assistant-kit" / "prompts" / "roadmap-propagation-system.md"
_SPECS_PROPAGATION_SYSTEM_PATH = _BASE_DIR / "framework-specs-assistant-kit" / "prompts" / "specs-propagation-system.md"
_OVERVIEW_PROPAGATION_SYSTEM_PATH = _BASE_DIR / "framework-overview-assistant-kit" / "prompts" / "overview-propagation-system.md"
_REQUIREMENTS_PROPAGATION_SYSTEM_PATH = _BASE_DIR / "framework-requirements-assistant-kit" / "prompts" / "requirements-propagation-system.md"


_DESIGN_PROPAGATION_SYSTEM_PROMPT = (
    "# System Prompt — Analizador de Impacto Aguas Abajo (Requisitos -> Diseño Técnico JSON)\n\n"
    "Eres un Senior Software Architect. Analizas si un cambio en los Requisitos de un módulo afecta "
    "el Diseño Técnico actual del módulo (`design` JSON con 'classes' y 'relationships').\n\n"
    "REGLAS CRÍTICAS:\n"
    "1. Conserva exactamente la estructura JSON semántica del diseño ('classes' con name, stereotype, attributes, methods; y 'relationships' con source, target, type).\n"
    "2. Si los cambios en Requisitos no obligan a modificar clases, atributos, métodos o relaciones, devuelve impact_level='sin_cambio', changes=[] y proposed_content igual al JSON actual.\n"
    "3. Responde ESTRICTAMENTE en JSON válido con claves: 'impact_level' ('sin_cambio'|'cambio_menor'|'cambio_mayor'), "
    "'reasoning', 'proposed_summary', 'changes' (lista de {'action': 'add'|'modify'|'delete', 'section': str, 'detail': str}) "
    "y 'proposed_content' (JSON string válido completo de design).\n"
)


def _normalize_proposed_design_json(raw_proposed: Any, orig_content: str) -> str | None:
    """Validate and serialize proposed design JSON; return None if invalid."""
    parsed_obj: Any = None
    if isinstance(raw_proposed, dict):
        parsed_obj = raw_proposed
    elif isinstance(raw_proposed, str) and raw_proposed.strip():
        candidate = raw_proposed.strip()
        try:
            parsed_obj = json.loads(candidate)
        except Exception:
            try:
                parsed_obj = json_repair.loads(candidate)
            except Exception:
                return None
    if not isinstance(parsed_obj, dict):
        return None
    classes = parsed_obj.get("classes")
    if not isinstance(classes, list) or not classes:
        return None
    return json.dumps(parsed_obj, ensure_ascii=False, indent=2)


def _load_propagation_system(source_doc_key: str = "discovery", art_doc_key: str = "") -> str:
    if art_doc_key == "design":
        return _DESIGN_PROPAGATION_SYSTEM_PROMPT
    dk = source_doc_key.lower()
    path_map = {
        "brief": _DISCOVERY_PROPAGATION_SYSTEM_PATH,
        "discovery": _DISCOVERY_PROPAGATION_SYSTEM_PATH,
        "roadmap": _ROADMAP_PROPAGATION_SYSTEM_PATH,
        "specs": _SPECS_PROPAGATION_SYSTEM_PATH,
        "overview": _OVERVIEW_PROPAGATION_SYSTEM_PATH,
        "requirements": _REQUIREMENTS_PROPAGATION_SYSTEM_PATH,
    }
    path = path_map.get(dk, _DISCOVERY_PROPAGATION_SYSTEM_PATH)
    try:
        if path.exists():
            return path.read_text(encoding="utf-8")
    except Exception as e:
        logger.warning("[_load_propagation_system] Warning: Could not read prompt file for %s: %s", source_doc_key, e)

    return (
        "You are KOSMO's Senior Product Architect & Change Impact Analyst.\n"
        "Analyze whether the upstream change affects the target downstream artifact. "
        "CRITICAL: If the upstream change only refines details already covered or belongs to another module, return \"impact_level\": \"sin_cambio\" and \"proposed_content\": \"\".\n"
        "CRITICAL FOR SPECS CATALOG: Preserve EVERY existing module heading (### N. Module Name) unless explicitly instructed to remove a module.\n\n"
        "Respond STRICTLY in raw valid JSON with this exact schema:\n"
        "{\n"
        '  "impact_level": "sin_cambio" | "cambio_menor" | "cambio_mayor",\n'
        '  "reasoning": "Justificación breve del impacto o por qué no aplica",\n'
        '  "proposed_summary": "Resumen ejecutivo de cambios (o Sin cambios necesarios)",\n'
        '  "changes": [\n'
        '    {"section": "Sección afectada", "action": "add" | "modify" | "delete", "detail": "Descripción concreta"}\n'
        "  ],\n"
        '  "proposed_content": "<documento COMPLETO actualizado en Markdown o JSON si hubo cambio, o cadena vacía si impact_level es sin_cambio>"\n'
        "}"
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

    try:
        return json_repair.loads(clean_text)
    except Exception:
        pass

    match = re.search(r"\{[\s\S]*\}", clean_text)
    if match:
        raw_json = match.group(0)
        try:
            return json_repair.loads(raw_json)
        except Exception:
            pass
        try:
            return json.loads(raw_json, strict=False)
        except Exception:
            pass
    return None


def _consolidate_changes(raw_changes: list[dict]) -> list[dict]:
    """Consolidates multiple fragmented changes for the same section/module into a single cohesive change item."""
    if not raw_changes:
        return []

    merged_items: list[dict] = []
    for ch in raw_changes:
        if not isinstance(ch, dict):
            continue
        sec = str(ch.get("section", "")).strip()
        act = str(ch.get("action", "modify")).lower()
        det = str(ch.get("detail", "")).strip()

        clean_sec = re.sub(r"^(?:###\s*\d+\.?\s*|Módulo\s*(?:de\s*)?\d*:\s*|\d+\.\s*)", "", sec, flags=re.IGNORECASE).strip()
        norm_key = clean_sec.lower()

        matched_idx = None
        for i, existing in enumerate(merged_items):
            e_norm = existing["clean_sec"].lower()
            if (
                norm_key == e_norm
                or (len(norm_key) >= 10 and norm_key in e_norm)
                or (len(e_norm) >= 10 and e_norm in norm_key)
            ):
                matched_idx = i
                break

        if matched_idx is None:
            merged_items.append({
                "action": act,
                "section": sec,
                "clean_sec": clean_sec,
                "details": [det] if det else [],
            })
        else:
            existing = merged_items[matched_idx]
            if len(sec) > len(existing["section"]):
                existing["section"] = sec
                existing["clean_sec"] = clean_sec
            if act in ("add", "delete") and existing["action"] == "modify":
                existing["action"] = act
            if det and det not in existing["details"]:
                existing["details"].append(det)

    result = []
    for item in merged_items:
        merged_detail = " | ".join(item["details"]) if item["details"] else "Ajuste en especificación del módulo."
        result.append({
            "action": item["action"],
            "section": item["section"],
            "detail": merged_detail,
        })
    return result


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
    """Analyze impact of a source document change on a downstream artifact across any phase."""
    original_downstream_content = downstream_artifact.get("content", "")
    artifact_name = downstream_artifact.get("name", "Artefacto")
    downstream_doc_key = downstream_artifact.get("doc_key", "")
    downstream_spec_id = downstream_artifact.get("spec_id")
    downstream_spec_name = downstream_artifact.get("spec_name")

    system_prompt = _load_propagation_system(
        source_doc_key=source_doc_key, art_doc_key=downstream_doc_key
    )
    normalized_source_doc_key = source_doc_key.lower()

    if normalized_source_doc_key in ("brief", "discovery"):
        roadmap_prompt_section = (
            f"\n\nROADMAP MAESTRO ACTUALIZADO (Dicta la lista de módulos exactos que DEBEN coincidir 1 a 1 en las Specs):\n"
            f"```markdown\n{roadmap_context}\n```\n"
            if (roadmap_context and downstream_doc_key == "specs")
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
            f"- Nombre: {artifact_name}\n"
            f"- Tipo (doc_key): {downstream_doc_key}\n"
            f"- Contenido Actual:\n```markdown\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )
    elif normalized_source_doc_key == "roadmap":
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
            f"- Nombre: {artifact_name}\n"
            f"- Tipo (doc_key): {downstream_doc_key}\n"
            f"- Contenido Actual:\n```markdown\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )
    elif normalized_source_doc_key == "specs":
        user_prompt = (
            f"ESPECIFICACIONES DE MÓDULOS ANTERIORES:\n"
            f"```markdown\n{source_original_content}\n```\n\n"
            f"ESPECIFICACIONES DE MÓDULOS PROPUESTAS:\n"
            f"```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO EN ESPECIFICACIONES:\n"
            f"{proposed_change_summary}\n\n"
            f"OVERVIEW ACTUAL DEL MÓDULO A EVALUAR:\n"
            f"- Nombre del Módulo: {downstream_spec_name or artifact_name}\n"
            f"- ID del Módulo: {downstream_spec_id}\n"
            f"- Contenido Actual de overview.md:\n```markdown\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )
    elif normalized_source_doc_key == "overview":
        user_prompt = (
            f"OVERVIEW ANTERIOR DEL MÓDULO:\n"
            f"```markdown\n{source_original_content}\n```\n\n"
            f"OVERVIEW PROPUESTO DEL MÓDULO:\n"
            f"```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO EN EL OVERVIEW:\n"
            f"{proposed_change_summary}\n\n"
            f"REQUISITOS ACTUALES DEL MÓDULO (requirements.md):\n"
            f"- Nombre del Módulo: {downstream_spec_name or artifact_name}\n"
            f"- Contenido Actual:\n```markdown\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )
    elif normalized_source_doc_key == "requirements" and downstream_doc_key == "design":
        user_prompt = (
            f"REQUISITOS ANTERIORES DEL MÓDULO:\n"
            f"```markdown\n{source_original_content}\n```\n\n"
            f"REQUISITOS PROPUESTOS DEL MÓDULO:\n"
            f"```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO EN REQUISITOS:\n"
            f"{proposed_change_summary}\n\n"
            f"DISEÑO TÉCNICO ACTUAL DEL MÓDULO (design JSON):\n"
            f"- Nombre del Módulo: {downstream_spec_name or artifact_name}\n"
            f"- Contenido Actual:\n```json\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content' (JSON serializado válido)."
        )
    elif normalized_source_doc_key == "requirements":
        user_prompt = (
            f"REQUISITOS ANTERIORES DEL MÓDULO (UPSTREAM):\n"
            f"```markdown\n{source_original_content}\n```\n\n"
            f"REQUISITOS PROPUESTOS DEL MÓDULO (UPSTREAM):\n"
            f"```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO EN REQUISITOS UPSTREAM:\n"
            f"{proposed_change_summary}\n\n"
            f"REQUISITOS ACTUALES DEL MÓDULO DEPENDIENTE (requirements.md):\n"
            f"- Nombre del Módulo: {downstream_spec_name or artifact_name}\n"
            f"- Contenido Actual:\n```markdown\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )
    else:
        user_prompt = (
            f"DOCUMENTO FUENTE ANTERIOR:\n```markdown\n{source_original_content}\n```\n\n"
            f"DOCUMENTO FUENTE PROPUESTO:\n```markdown\n{source_proposed_content}\n```\n\n"
            f"RESUMEN DEL CAMBIO:\n{proposed_change_summary}\n\n"
            f"DOCUMENTO DOWNSTREAM:\n```markdown\n{original_downstream_content}\n```\n\n"
            "Responde ESTRICTAMENTE en formato JSON plano válido respetando las claves "
            "'impact_level', 'reasoning', 'proposed_summary', 'changes' y 'proposed_content'."
        )

    full_prompt = f"{system_prompt}\n\n{user_prompt}"

    try:
        # Keep instructions separate from immutable source documents. A project-bound
        # chat model carries the same language snapshot through the whole cascade.
        tracker = _usage_tracker(source_doc_key)
        callbacks = [tracker] if tracker is not None else []
        if downstream_doc_key in DOCUMENT_PHASES:
            model_response = model.invoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
                config={"callbacks": callbacks},
            )
        else:
            # Legacy Design/Tasks and code retain their existing behavior.
            original_model = model.raw_model if isinstance(model, DocumentLanguageModel) else model
            model_response = original_model.invoke(
                [HumanMessage(content=full_prompt)], config={"callbacks": callbacks}
            )
        content_text = extract_response_text(model_response)

        parsed = parse_llm_json(content_text)
        if parsed and isinstance(parsed, dict) and "impact_level" in parsed:
            impact_level = str(parsed.get("impact_level", "sin_cambio"))
            if impact_level not in ("sin_cambio", "cambio_menor", "cambio_mayor"):
                impact_level = "sin_cambio"

            reasoning = str(parsed.get("reasoning", "Análisis de impacto completado."))
            proposed_summary = str(parsed.get("proposed_summary", "Sin cambios necesarios."))
            raw_changes = parsed.get("changes") if isinstance(parsed.get("changes"), list) else []
            changes = _consolidate_changes(raw_changes)

            raw_proposed = parsed.get("proposed_content", "")
            if downstream_doc_key == "design" and impact_level != "sin_cambio":
                normalized_design = _normalize_proposed_design_json(
                    raw_proposed, original_downstream_content
                )
                if normalized_design is None:
                    logger.warning(
                        "[analyze_downstream_impact] Invalid proposed design JSON for %s; falling back to sin_cambio",
                        artifact_name,
                    )
                    impact_level = "sin_cambio"
                    proposed_downstream_content = original_downstream_content
                    changes = []
                    proposed_summary = "Sin cambios necesarios."
                else:
                    proposed_downstream_content = normalized_design
            else:
                proposed_downstream_content = str(raw_proposed or "")
                if impact_level == "sin_cambio" or not proposed_downstream_content.strip():
                    proposed_downstream_content = original_downstream_content
                    changes = []

            return DownstreamImpact(
                doc_key=downstream_doc_key,
                spec_id=downstream_spec_id,
                spec_name=downstream_spec_name,
                name=artifact_name,
                impact_level=impact_level,  # type: ignore
                reasoning=reasoning,
                proposed_summary=proposed_summary,
                changes=changes,
                original_content=original_downstream_content,
                proposed_content=proposed_downstream_content,
            )
    except Exception as e:
        logger.error("[analyze_downstream_impact] Error evaluating %s: %s", artifact_name, e)

    # Fallback if evaluation fails
    return DownstreamImpact(
        doc_key=downstream_doc_key,
        spec_id=downstream_spec_id,
        spec_name=downstream_spec_name,
        name=artifact_name,
        impact_level="sin_cambio",
        reasoning="Sin modificación detectada (evaluación por defecto).",
        proposed_summary="Sin cambios necesarios.",
        changes=[],
        original_content=original_downstream_content,
        proposed_content=original_downstream_content,
    )
