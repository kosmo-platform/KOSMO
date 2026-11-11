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


def _load_roadmap_chat_system() -> str:
    base_prompt = (
        "Eres un Arquitecto de Software Principal experto en diseño de sistemas de Monolito Modular y Vertical Slicing.\n"
        "Tu objetivo es asistir al usuario conversacionalmente para refinar el Roadmap del proyecto.\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema RoadmapProposal con 'reply_text', 'has_proposal' y 'proposal'."
    )
    try:
        if _ROADMAP_CHAT_SYSTEM_PATH.exists():
            return f"{_ROADMAP_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_specs_chat_system() -> str:
    base_prompt = (
        "Eres un Product Manager y Arquitecto de Software experto en modularización.\n"
        "Tu objetivo es ayudar al usuario a refinar la lista de Módulos (Specs) del proyecto.\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema SpecsProposal con 'reply_text', 'has_proposal' y 'proposal'."
    )
    try:
        if _SPECS_CHAT_SYSTEM_PATH.exists():
            return f"{_SPECS_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_overview_chat_system() -> str:
    base_prompt = (
        "Eres un Lead Software Engineer y Product Architect experto en definición de alcance y fronteras de módulos.\n"
        "Tu objetivo es ayudar al usuario a refinar el Overview del módulo actual.\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema OverviewProposal con 'reply_text', 'has_proposal' y 'proposal'."
    )
    try:
        if _OVERVIEW_CHAT_SYSTEM_PATH.exists():
            return f"{_OVERVIEW_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_requirements_chat_system() -> str:
    base_prompt = (
        "Eres un Ingeniero de Requisitos Senior experto en especificación formal bajo sintaxis EARS y criterios Given/When/Then.\n"
        "Tu objetivo es ayudar al usuario a refinar los Requisitos funcionales y no funcionales del módulo.\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema RequirementsProposal con 'reply_text', 'has_proposal' y 'proposal'."
    )
    try:
        if _REQUIREMENTS_CHAT_SYSTEM_PATH.exists():
            return f"{_REQUIREMENTS_CHAT_SYSTEM_PATH.read_text(encoding='utf-8')}\n\n{base_prompt}"
    except Exception:
        pass
    return base_prompt


def _load_design_chat_system() -> str:
    base_prompt = (
        "Eres un Arquitecto de Software Principal experto en diseño técnico detallado, modelado UML y árboles de código.\n"
        "Tu objetivo es ayudar al usuario a refinar el Diseño Técnico del módulo.\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema DesignProposal con 'reply_text', 'has_proposal' y 'proposal'."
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
            content_str = getattr(final_msg, "content", "")
            if isinstance(content_str, list):
                content_str = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_str)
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
