import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any

import json_repair
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.agents.common.content_sanitizers import extract_response_text
from app.modules.agents.models import ChatMessage
from app.modules.agents.token_tracking_service import (
    extract_message_usage,
    record_token_usage,
)

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent.parent

_DISCOVERY_CHAT_SYSTEM_PATH = _BASE_DIR / "framework-discovery-assistant-kit" / "prompts" / "discovery-chat-system.md"
_ROADMAP_CHAT_SYSTEM_PATH = _BASE_DIR / "framework-roadmap-assistant-kit" / "prompts" / "roadmap-chat-system.md"
_SPECS_CHAT_SYSTEM_PATH = _BASE_DIR / "framework-specs-assistant-kit" / "prompts" / "specs-chat-system.md"
_OVERVIEW_CHAT_SYSTEM_PATH = _BASE_DIR / "framework-overview-assistant-kit" / "prompts" / "overview-chat-system.md"
_REQUIREMENTS_CHAT_SYSTEM_PATH = _BASE_DIR / "framework-requirements-assistant-kit" / "prompts" / "requirements-chat-system.md"
_DESIGN_CHAT_SYSTEM_PATH = _BASE_DIR / "framework-design-kit" / "prompts" / "design-chat-system.md"


def _load_discovery_chat_system() -> str:
    base_prompt = (
        "Eres un Senior Product Strategist y Change Impact Analyst de nivel consultor ejecutivo.\n"
        "Tu responsabilidad es analizar las solicitudes de modificación que el usuario propone para el Discovery Brief del proyecto.\n\n"
        "## EVALUACIÓN GENÉRICA DE COHERENCIA DE DOMINIO Y ARQUITECTURA\n"
        "Antes de generar cualquier propuesta de cambio, debes evaluar semánticamente si la solicitud del usuario se alinea con el dominio central del producto definido en el Discovery Brief actual (Resumen Ejecutivo, Problema, Propuesta de Valor, Público Objetivo y Alcance):\n\n"
        "1. **`aligned` (Extensión Viable Directa / Alineado)**:\n"
        "   - La funcionalidad o cambio solicitado complementa o apoya directamente el ecosistema operativo del producto (ej. agregar facturación/cobro a un sistema de inventario o ventas).\n"
        "   - **Acción**: Establece `has_proposal: true`, genera la `proposal` con el contenido Markdown actualizado del Brief y un resumen ejecutivo claro de los cambios.\n\n"
        "2. **`adaptable_extension` (Extensión Adyacente / Acoplable con Nota de Arquitectura)**:\n"
        "   - La funcionalidad solicitada proviene de un dominio secundario o tangencial (ej. agregar control de asistencia/turnos de operadores de almacén o un programa de recompensas a un sistema de compras e inventarios).\n"
        "   - No pertenece al núcleo primario del producto, pero **SÍ es técnicamente acoplable** adaptando los límites y supuestos del alcance.\n"
        "   - **Acción OBLIGATORIA**: Establece `has_proposal: true`, genera la `proposal` con la actualización en el Brief. En `reply_text` DEBES INCLUIR EXPLÍCITAMENTE una nota transparente al usuario indicando:\n"
        "     '**Nota de Arquitectura / Acoplamiento de Dominio**: La funcionalidad solicitada pertenece al dominio secundario de [Nombre del Dominio Adyacente]. Aunque no es parte del núcleo primario del producto, se ha integrado como una extensión acoplable adaptando el alcance para mantener la coherencia del sistema.'\n\n"
        "3. **`incompatible` (Conflicto de Arquitectura / Fuera de Dominio)**:\n"
        "   - La funcionalidad solicitada pertenece a un dominio completamente ajeno o incompatible que distorsiona la propuesta de valor y la frontera conceptual del producto (ej. agregar reserva de mesas de restaurante a una app de citas médicas, o un motor de contabilidad tributaria compleja a un juego móvil).\n"
        "   - **Acción**: Establece `has_proposal: false`. Explica de forma profesional, clara y fundamentada en `reply_text` por qué la solicitud rompe la frontera del producto y representa un conflicto de arquitectura.\n\n"
        "4. **`ambiguous` (Aclaración Requerida)**:\n"
        "   - La solicitud es vaga o no proporciona suficiente contexto para determinar su impacto.\n"
        "   - **Acción**: Establece `has_proposal: false`. Realiza preguntas concretas de aclaración en `reply_text`.\n\n"
        "## ESQUEMA JSON OBLIGATORIO DE RESPUESTA\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido con la siguiente estructura:\n"
        "{\n"
        '  "reply_text": "Respuesta conversacional explicativa para el usuario (incluye la Nota de Arquitectura si es un dominio adyacente acoplable).",\n'
        '  "has_proposal": true o false,\n'
        '  "domain_evaluation": {\n'
        '    "status": "aligned" | "adaptable_extension" | "incompatible" | "ambiguous",\n'
        '    "reasoning": "Explicación breve sobre la alineación, acoplamiento adyacente o conflicto de dominio."\n'
        '  },\n'
        '  "proposal": {\n'
        '    "title": "Revisión de Propuesta Multi-Fase",\n'
        '    "summary": "Resumen ejecutivo de las modificaciones en el Brief",\n'
        '    "doc_key": "brief",\n'
        '    "proposed_content": "<documento brief completo en Markdown con los cambios aplicados>",\n'
        '    "changes": [\n'
        '      {\n'
        '        "section": "Capacidades Clave",\n'
        '        "type": "add",\n'
        '        "detail": "Detalle del cambio en esta sección"\n'
        '      }\n'
        '    ]\n'
        '  }\n'
        "}\n\n"
        "REGLA CRÍTICA DE GENERACIÓN: NO incluyas el campo 'original_content' en el JSON de respuesta (el backend lo inyecta automáticamente desde la base de datos). Enfoca todos los tokens de generación exclusivamente en redactar el 'proposed_content' completo, íntegro y sin truncar con sus 11 secciones oficiales.\n"
        "REGLA: Si status es 'incompatible' o 'ambiguous', 'has_proposal' DEBE SER false y 'proposal' DEBE SER null."
    )
    try:
        if _DISCOVERY_CHAT_SYSTEM_PATH.exists():
            return f"{_DISCOVERY_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _chat_proposal_json_schema(doc_key: str, proposed_content_desc: str, extra_rules: str) -> str:
    return (
        f"{extra_rules}\n\n"
        "## ESQUEMA JSON OBLIGATORIO DE RESPUESTA\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido (sin texto introductorio ni bloque exterior adicional) con esta estructura:\n"
        "{\n"
        '  "reply_text": "Respuesta conversacional clara para el usuario explicando el análisis o los cambios propuestos.",\n'
        '  "has_proposal": true o false,\n'
        '  "architecture_alert": null o {\n'
        '    "title": "Conflicto de Arquitectura Detectado",\n'
        '    "conflict_type": "scope_conflict",\n'
        '    "conflict": "Descripción breve del conflicto con artefactos aguas arriba",\n'
        '    "description": "Explicación detallada",\n'
        '    "impact": "Impacto en consistencia o alcance",\n'
        '    "recommendation": "Alternativa recomendada dentro de los límites del proyecto"\n'
        "  },\n"
        '  "proposal": null o {\n'
        '    "title": "Propuesta de Actualización",\n'
        '    "summary": "Resumen ejecutivo de las modificaciones",\n'
        f'    "doc_key": "{doc_key}",\n'
        f'    "proposed_content": "{proposed_content_desc}",\n'
        '    "changes": [\n'
        '      {\n'
        '        "section": "Sección modificada",\n'
        '        "type": "add" | "modify" | "remove",\n'
        '        "detail": "Detalle concreto del cambio"\n'
        "      }\n"
        "    ]\n"
        "  }\n"
        "}\n\n"
        "REGLAS ESTRICTAS DE FORMATO:\n"
        "- NO incluyas el campo 'original_content' dentro de 'proposal' (el backend lo añade automáticamente).\n"
        "- Si solo respondes una duda o hay `architecture_alert` bloqueante, establece `has_proposal: false` y `proposal: null`.\n"
        "- Si `has_proposal` es `true`, `proposal` DEBE ser un objeto JSON completo (nunca un string ni null)."
    )


def _load_roadmap_chat_system() -> str:
    base_prompt = _chat_proposal_json_schema(
        doc_key="roadmap",
        proposed_content_desc="<documento Markdown COMPLETO del Roadmap actualizado con sus secciones # y ## 1/## 2/## 3>",
        extra_rules=(
            "Eres un Arquitecto de Software Principal experto en diseño de sistemas de Monolito Modular y Vertical Slicing.\n"
            "Tu objetivo es asistir al usuario conversacionalmente para refinar el Roadmap del proyecto respetando la alineación con el Discovery Brief.\n"
            "Preserva la estructura oficial: `# Roadmap del Producto: ...`, `## 1. Visión General de la Solución`, "
            "`## 2. Áreas Funcionales del Sistema (Specs)` (con subsecciones `### N. Nombre`) y `## 3. Secuencia de Hitos de Implementación`."
        ),
    )
    try:
        if _ROADMAP_CHAT_SYSTEM_PATH.exists():
            return f"{_ROADMAP_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_specs_chat_system() -> str:
    base_prompt = _chat_proposal_json_schema(
        doc_key="specs",
        proposed_content_desc="<catálogo Markdown COMPLETO de Módulos preservando exactamente los encabezados ### N. Nombre, - **Descripción:** y - **Dependencias:**>",
        extra_rules=(
            "Eres un Product Manager y Arquitecto de Software experto en modularización.\n"
            "Tu objetivo es ayudar al usuario a refinar la lista de Módulos (Specs) del proyecto de forma coherente con el Discovery Brief y el Roadmap Maestro.\n"
            "REGLA DE PARSER OBLIGATORIA: En `proposed_content`, cada módulo DEBE mantener exactamente el formato:\n"
            "### {Índice}. {Nombre del Módulo}\n"
            "- **Descripción:** {Descripción}\n"
            "- **Dependencias:** {Lista separada por comas o Ninguna}\n"
            "Si el usuario pide un módulo completamente ajeno al Roadmap/Brief, evalúa emitir `architecture_alert` con `has_proposal: false`."
        ),
    )
    try:
        if _SPECS_CHAT_SYSTEM_PATH.exists():
            return f"{_SPECS_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_overview_chat_system() -> str:
    base_prompt = _chat_proposal_json_schema(
        doc_key="overview",
        proposed_content_desc="<documento Markdown COMPLETO del Overview del módulo actualizado>",
        extra_rules=(
            "Eres un Lead Software Engineer y Product Architect experto en definición de alcance y fronteras de módulos.\n"
            "Tu objetivo es ayudar al usuario a refinar el Overview del módulo actual respetando el Roadmap y Discovery Brief.\n"
            "Preserva las secciones claras de problema/propósito del módulo, objetivos y límites explícitos de alcance (Incluye / Excluye)."
        ),
    )
    try:
        if _OVERVIEW_CHAT_SYSTEM_PATH.exists():
            return f"{_OVERVIEW_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_requirements_chat_system() -> str:
    base_prompt = _chat_proposal_json_schema(
        doc_key="requirements",
        proposed_content_desc="<documento Markdown COMPLETO de Requisitos actualizado conservando encabezados ### Requisito N y subsección #### Funcionalidades>",
        extra_rules=(
            "Eres un Ingeniero de Requisitos Senior experto en especificación de reglas de negocio claras, verificables y comprensibles.\n"
            "Tu objetivo es ayudar al usuario a refinar los Requisitos funcionales y no funcionales del módulo respetando los límites del Overview.\n"
            "REGLA DE FORMATO: Conserva encabezados `### Requisito N: ...` (o `### Requirement N: ...`), integra la historia de usuario directamente sin etiqueta `Objetivo`, usa `#### Funcionalidades` (`#### Features` en inglés) y redacta íntegramente en el idioma del proyecto sin mezclar palabras en inglés en documentos en español."
        ),
    )
    try:
        if _REQUIREMENTS_CHAT_SYSTEM_PATH.exists():
            return f"{_REQUIREMENTS_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_design_chat_system() -> str:
    base_prompt = _chat_proposal_json_schema(
        doc_key="design",
        proposed_content_desc="<JSON serializado válido COMPLETO de design.json conservando esquema de nodos/clases, relaciones y estructura>",
        extra_rules=(
            "Eres un Arquitecto de Software Principal experto en diseño técnico detallado, modelado UML y arquitectura modular.\n"
            "Tu objetivo es ayudar al usuario a refinar el Diseño Técnico (`design.json`) del módulo manteniéndolo consistente con los Requisitos.\n"
            "IMPORTANTE: `proposed_content` debe contener un JSON válido serializado como string que respete la estructura exacta del diseño actual."
        ),
    )
    try:
        if _DESIGN_CHAT_SYSTEM_PATH.exists():
            return f"{_DESIGN_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def parse_llm_json(content_text: str) -> dict | None:
    if not content_text:
        return None

    clean_text = str(content_text).strip()
    if "```json" in clean_text:
        clean_text = re.sub(r"^```json\s*", "", clean_text)
        clean_text = re.sub(r"\s*```$", "", clean_text)
    if "```" in clean_text:
        clean_text = re.sub(r"^```\s*", "", clean_text)
        clean_text = re.sub(r"\s*```$", "", clean_text)

    try:
        parsed = json_repair.loads(clean_text)
        if isinstance(parsed, dict) and "reply_text" in parsed:
            return parsed
    except Exception:
        pass

    match = re.search(r"\{[\s\S]*\}", clean_text)
    if match:
        json_str = match.group(0)
        try:
            parsed = json_repair.loads(json_str)
            if isinstance(parsed, dict) and "reply_text" in parsed:
                return parsed
        except Exception:
            pass
        try:
            parsed = json.loads(json_str, strict=False)
            if isinstance(parsed, dict) and "reply_text" in parsed:
                return parsed
        except Exception:
            pass

    return None


def _log_chat_token_usage(
    project_id: str,
    user_id: str,
    access_token: str,
    provider: str,
    model_name: str,
    stage: str,
    prompt_text: str = "",
    res_ai_message: Any = None,
    agent_role: str = "Chat Assistant",
    *,
    prompt_str: str | None = None,
    response_msg: Any = None,
    **kwargs: Any,
) -> None:
    try:
        final_prompt = prompt_text or prompt_str or kwargs.get("prompt", "")
        final_msg = res_ai_message if res_ai_message is not None else response_msg
        if final_msg is None:
            final_msg = kwargs.get("response")

        usage = extract_message_usage(final_msg) if final_msg is not None else {}
        in_tokens = usage.get("input_tokens") or 0
        out_tokens = usage.get("output_tokens") or 0

        if in_tokens == 0 and final_prompt:
            in_tokens = max(50, len(final_prompt) // 4)
        if out_tokens == 0 and final_msg is not None:
            content_str = extract_response_text(final_msg)
            out_tokens = max(10, len(str(content_str)) // 4)

        record_token_usage(
            project_id=project_id,
            user_id=user_id,
            feature="chat_assistant",
            stage=stage,
            agent_role=agent_role or "Chat Assistant",
            provider=provider,
            model=model_name,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            access_token=access_token,
        )
    except Exception as error:
        logger.warning("[_log_chat_token_usage] Failed to log chat tokens: %s", error)


def _get_conversation_history_messages(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    limit: int = 8,
) -> list[Any]:
    try:
        project_uuid = uuid.UUID(project_id)
        spec_uuid = uuid.UUID(spec_id) if spec_id else None
        with get_sync_session() as session:
            stmt = select(ChatMessage).where(
                ChatMessage.project_id == project_uuid,
                ChatMessage.doc_key == doc_key,
            )
            if spec_uuid:
                stmt = stmt.where(ChatMessage.spec_id == spec_uuid)
            else:
                stmt = stmt.where(ChatMessage.spec_id.is_(None))
            stmt = stmt.order_by(ChatMessage.created_at.desc()).limit(limit)
            rows = list(session.execute(stmt).scalars().all())
            rows.reverse()
            langchain_msgs = []
            for r in rows:
                if r.role == "user":
                    langchain_msgs.append(HumanMessage(content=r.message_text or ""))
                elif r.role in ("assistant", "agent"):
                    langchain_msgs.append(AIMessage(content=r.message_text or ""))
            return langchain_msgs
    except Exception as error:
        logger.warning("[_get_conversation_history_messages] Error reading history: %s", error)
        return []


def dedupe_trailing_user_message(history_msgs: list[Any], current_message: str) -> list[Any]:
    """Avoids duplicating the current user turn when it was persisted just before reading history."""
    if not history_msgs or not current_message:
        return history_msgs
    last = history_msgs[-1]
    if isinstance(last, HumanMessage) and str(last.content or "").strip() == current_message.strip():
        return history_msgs[:-1]
    return history_msgs


def normalize_parsed_chat_result(parsed: Any) -> dict | None:
    """Validates and normalizes parsed LLM chat JSON so malformed proposal shapes never crash callers."""
    if not isinstance(parsed, dict) or "reply_text" not in parsed:
        return None
    normalized = dict(parsed)
    normalized["reply_text"] = str(normalized.get("reply_text") or "")
    has_prop = bool(normalized.get("has_proposal"))
    proposal = normalized.get("proposal")
    if not has_prop or not isinstance(proposal, dict):
        normalized["has_proposal"] = False
        normalized["proposal"] = None
    return normalized


def _format_specs_summary(specs_list: list[dict]) -> str:
    if not specs_list:
        return ""
    lines = ["LISTA DE MÓDULOS (SPECS) DEL PROYECTO:"]
    for s in specs_list:
        deps = s.get("dependencies", [])
        deps_str = ", ".join(deps) if isinstance(deps, list) else str(deps or "Ninguna")
        lines.append(f"- Módulo: {s.get('name', 'Sin nombre')}")
        lines.append(f"  Descripción: {s.get('description', '')}")
        lines.append(f"  Dependencias: {deps_str}")
    return "\n".join(lines)
