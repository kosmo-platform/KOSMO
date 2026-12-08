import asyncio
import contextlib
import json
import logging
import re
import sys

from langchain_core.messages import HumanMessage, SystemMessage

from app.modules.agents.chat.chat_helpers import (
    _format_specs_summary,
    _load_design_chat_system,
    _load_discovery_chat_system,
    _load_overview_chat_system,
    _load_requirements_chat_system,
    _load_roadmap_chat_system,
    _load_specs_chat_system,
    _log_chat_token_usage,
    dedupe_trailing_user_message,
    normalize_parsed_chat_result,
    parse_llm_json,
)
from app.modules.agents.chat.chat_helpers import (
    _get_conversation_history_messages as _raw_get_conversation_history_messages,
)
from app.modules.agents.chat.chat_persistence import (
    save_chat_message_to_db as _raw_save_chat_message_to_db,
)
from app.modules.agents.chat.progress import progress_message
from app.modules.agents.common.content_sanitizers import (
    extract_response_text,
    sanitize_brief_content,
)
from app.modules.agents.common.document_language import project_document_model
from app.modules.agents.common.model_factory import get_chat_model as _raw_resolve_model
from app.modules.agents.common.persistence_helpers import (
    read_brief_document as _raw_read_brief_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_design_document as _raw_read_design_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_overview_document as _raw_read_overview_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_project_info as _raw_read_project_info_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_requirements_document as _raw_read_requirements_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_roadmap_document as _raw_read_roadmap_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_spec_info as _raw_read_spec_info_from_db,
)
from app.modules.agents.common.persistence_helpers import (
    read_specs_list as _raw_read_specs_from_db,
)
from app.modules.agents.llm_errors import normalize_llm_error
from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback
from app.modules.agents.tools import DEFAULT_STEERING
from app.modules.agents.tools import _read_document as _raw_read_document


def _resolve_model(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_resolve_model", _raw_resolve_model) if svc else _raw_resolve_model
    return fn(*args, **kwargs)


def _read_brief_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_brief_from_db", _raw_read_brief_from_db) if svc else _raw_read_brief_from_db
    return fn(*args, **kwargs)


def _read_roadmap_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_roadmap_from_db", _raw_read_roadmap_from_db) if svc else _raw_read_roadmap_from_db
    return fn(*args, **kwargs)


def _read_overview_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_overview_from_db", _raw_read_overview_from_db) if svc else _raw_read_overview_from_db
    return fn(*args, **kwargs)


def _read_requirements_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_requirements_from_db", _raw_read_requirements_from_db) if svc else _raw_read_requirements_from_db
    return fn(*args, **kwargs)


def _read_design_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_design_from_db", _raw_read_design_from_db) if svc else _raw_read_design_from_db
    return fn(*args, **kwargs)


def _read_spec_info_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_spec_info_from_db", _raw_read_spec_info_from_db) if svc else _raw_read_spec_info_from_db
    return fn(*args, **kwargs)


def _read_specs_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_specs_from_db", _raw_read_specs_from_db) if svc else _raw_read_specs_from_db
    return fn(*args, **kwargs)


def _read_project_info_from_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_project_info_from_db", _raw_read_project_info_from_db) if svc else _raw_read_project_info_from_db
    return fn(*args, **kwargs)


def _read_document(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_read_document", _raw_read_document) if svc else _raw_read_document
    return fn(*args, **kwargs)


def _get_conversation_history_messages(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "_get_conversation_history_messages", _raw_get_conversation_history_messages) if svc else _raw_get_conversation_history_messages
    return fn(*args, **kwargs)


def save_chat_message_to_db(*args, **kwargs):
    svc = sys.modules.get("app.modules.agents.service")
    fn = getattr(svc, "save_chat_message_to_db", _raw_save_chat_message_to_db) if svc else _raw_save_chat_message_to_db
    return fn(*args, **kwargs)


logger = logging.getLogger(__name__)

def run_discovery_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
) -> dict:
    """Execute the discovery conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_brief = (current_content and current_content.strip()) or _read_brief_from_db(access_token, project_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    resolved_model = project_document_model(
        resolved_model, project_id, 'brief', language=proj_info.get("content_language", "es")
    )

    system_prompt = _load_discovery_chat_system()

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"DOCUMENTO DISCOVERY BRIEF ACTUAL:\n```markdown\n{current_brief}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema DiscoveryProposal con 'reply_text', 'has_proposal' y 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, "brief", None, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Brief", user_prompt, res)
        content_text = extract_response_text(res)

        parsed = normalize_parsed_chat_result(parse_llm_json(content_text))
        if parsed:
            domain_eval = parsed.get("domain_evaluation") if isinstance(parsed.get("domain_evaluation"), dict) else {}
            eval_status = str(domain_eval.get("status", "")).lower()

            if eval_status == "incompatible" or parsed.get("is_domain_conflict"):
                parsed["has_proposal"] = False
                parsed["proposal"] = None
                conflict_reason = domain_eval.get("reasoning") or parsed.get("reply_text") or "La funcionalidad solicitada pertenece a un dominio ajeno que rompe la frontera conceptual del producto."
                parsed["architecture_alert"] = {
                    "title": "Conflicto de Arquitectura y Dominio Detectado",
                    "conflict_type": "incompatible_domain",
                    "conflict": conflict_reason,
                    "description": conflict_reason,
                    "impact": "Incompatibilidad de Dominio y Coherencia de Producto.",
                    "recommendation": "Se recomienda mantener el alcance acotado al dominio central definido en el Discovery Brief o considerar la creación de un producto independiente.",
                }
                return parsed

            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "brief"
                parsed["proposal"]["original_content"] = current_brief
                p_content = parsed["proposal"].get("proposed_content", "")
                if p_content:
                    parsed["proposal"]["proposed_content"] = sanitize_brief_content(p_content)

                # Execute downstream cascade propagation analysis (Discovery -> Roadmap -> Specs -> Subphases)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="brief",
                        source_spec_id=None,
                        source_original_content=current_brief,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Cambio en Discovery Brief"),
                        usage_context={
                            "project_id": project_id,
                            "user_id": user_id,
                            "provider": provider,
                            "model": model_name,
                            "access_token": access_token,
                        },
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    logger.error("[run_discovery_chat_agent] Error during downstream propagation: %s", prop_err)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        logger.error("[run_discovery_chat_agent] Error: %s", e)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en las secciones del Discovery Brief?",
        "has_proposal": False
    }





def run_roadmap_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
) -> dict:
    """Execute the roadmap conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_roadmap = (current_content and current_content.strip()) or _read_roadmap_from_db(access_token, project_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    resolved_model = project_document_model(
        resolved_model, project_id, 'roadmap', language=proj_info.get("content_language", "es")
    )

    system_prompt = _load_roadmap_chat_system()

    brief_context_str = (
        f"DISCOVERY BRIEF DE NOCIÓN DEL PROYECTO (Fuente de Verdad de solo lectura):\n"
        f"```markdown\n{brief_content}\n```\n\n"
        if brief_content
        else ""
    )

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"{brief_context_str}"
        f"DOCUMENTO ROADMAP ACTUAL:\n```markdown\n{current_roadmap}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema RoadmapProposal con 'reply_text', 'has_proposal' y 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, "roadmap", None, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Roadmap", user_prompt, res)
        content_text = extract_response_text(res)

        parsed = normalize_parsed_chat_result(parse_llm_json(content_text))
        if parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "roadmap"
                parsed["proposal"]["original_content"] = current_roadmap
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="roadmap",
                        source_spec_id=None,
                        source_original_content=current_roadmap,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación del Roadmap Maestro"),
                        usage_context={
                            "project_id": project_id,
                            "user_id": user_id,
                            "provider": provider,
                            "model": model_name,
                            "access_token": access_token,
                        },
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    logger.error("[run_roadmap_chat_agent] Error during downstream propagation: %s", prop_err)
                    parsed["downstream_impacts"] = []

            return parsed
    except Exception as e:
        logger.error("[run_roadmap_chat_agent] Error: %s", e)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en los módulos o dependencias del Roadmap?",
        "has_proposal": False
    }





def run_specs_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
) -> dict:
    """Execute the specs conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)

    if current_content and current_content.strip() and "###" in current_content:
        current_specs = current_content.strip()
    else:
        specs_list = _read_specs_from_db(access_token, project_id)
        if specs_list:
            lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
            for idx, s in enumerate(specs_list, start=1):
                deps_raw = s.get("dependencies", "Ninguna")
                if isinstance(deps_raw, list):
                    deps_str = ", ".join(deps_raw) if deps_raw else "Ninguna"
                else:
                    deps_str = str(deps_raw) if deps_raw else "Ninguna"
                lines.append(
                    f"### {idx}. {s.get('name', '')}\n"
                    f"- **Descripción:** {s.get('description', '')}\n"
                    f"- **Dependencias:** {deps_str}\n"
                )
            current_specs = "\n".join(lines)
        else:
            current_specs = (current_content and current_content.strip()) or "# Especificaciones del Producto\n\nNo se han identificado módulos aún."

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    resolved_model = project_document_model(
        resolved_model, project_id, 'specs', language=proj_info.get("content_language", "es")
    )
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""

    system_prompt = _load_specs_chat_system()

    brief_section = (
        f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable Aguas Arriba):\n"
        f"```markdown\n{brief_content}\n```\n\n"
        if brief_content
        else ""
    )
    roadmap_section = (
        f"ROADMAP MAESTRO DEL PROYECTO (Fuente de Verdad de Módulos y Arquitectura - Inmutable Aguas Arriba):\n"
        f"```markdown\n{roadmap_content}\n```\n\n"
        if roadmap_content
        else ""
    )

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"{brief_section}"
        f"{roadmap_section}"
        f"ESPECIFICACIONES Y MÓDULOS ACTUALES:\n```markdown\n{current_specs}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema SpecsProposal con 'reply_text', 'has_proposal', 'architecture_alert' (si hay conflicto de módulo no definido en Roadmap) o 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, "specs", None, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Specs", user_prompt, res)
        content_text = extract_response_text(res)

        parsed = normalize_parsed_chat_result(parse_llm_json(content_text))
        if parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "specs"
                parsed["proposal"]["original_content"] = current_specs
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="specs",
                        source_spec_id=None,
                        source_original_content=current_specs,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación en Especificaciones de Módulos"),
                        usage_context={
                            "project_id": project_id,
                            "user_id": user_id,
                            "provider": provider,
                            "model": model_name,
                            "access_token": access_token,
                        },
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    logger.error("[run_specs_chat_agent] Error during downstream propagation: %s", prop_err)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        logger.error("[run_specs_chat_agent] Error: %s", e)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en los módulos de las especificaciones?",
        "has_proposal": False
    }





def run_overview_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the overview conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_doc = (current_content and current_content.strip()) or _read_overview_from_db(access_token, project_id, spec_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
    specs_list = _read_specs_from_db(access_token, project_id) or []
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    resolved_model = project_document_model(
        resolved_model, project_id, 'overview', language=proj_info.get("content_language", "es")
    )
    spec_name = spec_info.get("name", "Módulo Actual")

    system_prompt = _load_overview_chat_system()

    brief_section = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
    roadmap_section = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
    specs_section = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
    spec_info_section = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"

    user_prompt = (
        f"PROYECTO: {proj_name}\n"
        f"MÓDULO: {spec_name}\n\n"
        f"{brief_section}"
        f"{roadmap_section}"
        f"{specs_section}"
        f"{spec_info_section}"
        f"DOCUMENTO OVERVIEW ACTUAL DEL MÓDULO:\n```markdown\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, "overview", spec_id, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Overview", user_prompt, res)
        content_text = extract_response_text(res)

        parsed = normalize_parsed_chat_result(parse_llm_json(content_text))
        if parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "overview"
                parsed["proposal"]["spec_id"] = spec_id
                parsed["proposal"]["original_content"] = current_doc
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="overview",
                        source_spec_id=spec_id,
                        source_original_content=current_doc,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación del Overview"),
                        usage_context={
                            "project_id": project_id,
                            "user_id": user_id,
                            "provider": provider,
                            "model": model_name,
                            "access_token": access_token,
                        },
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    logger.error("[run_overview_chat_agent] Error during downstream propagation: %s", prop_err)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        logger.error("[run_overview_chat_agent] Error: %s", e)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en el Overview de este módulo?",
        "has_proposal": False
    }





def run_requirements_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the requirements conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_doc = (current_content and current_content.strip()) or _read_requirements_from_db(access_token, project_id, spec_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
    specs_list = _read_specs_from_db(access_token, project_id) or []
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    resolved_model = project_document_model(
        resolved_model, project_id, 'requirements', language=proj_info.get("content_language", "es")
    )
    spec_name = spec_info.get("name", "Módulo Actual")

    system_prompt = _load_requirements_chat_system()

    brief_section = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
    roadmap_section = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
    specs_section = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
    spec_info_section = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
    overview_section = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out - Inmutable):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""

    user_prompt = (
        f"PROYECTO: {proj_name}\n"
        f"MÓDULO: {spec_name}\n\n"
        f"{brief_section}"
        f"{roadmap_section}"
        f"{specs_section}"
        f"{spec_info_section}"
        f"{overview_section}"
        f"DOCUMENTO REQUISITOS ACTUAL DEL MÓDULO:\n```markdown\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, "requirements", spec_id, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Requirements", user_prompt, res)
        content_text = extract_response_text(res)

        parsed = normalize_parsed_chat_result(parse_llm_json(content_text))
        if parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "requirements"
                parsed["proposal"]["spec_id"] = spec_id
                parsed["proposal"]["original_content"] = current_doc
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                try:
                    from app.modules.agents.propagation import propagate_cascade_sync
                    impacts = propagate_cascade_sync(
                        model=resolved_model,
                        access_token=access_token,
                        project_id=project_id,
                        source_doc_key="requirements",
                        source_spec_id=spec_id,
                        source_original_content=current_doc,
                        source_proposed_content=parsed["proposal"].get("proposed_content", ""),
                        change_summary=parsed["proposal"].get("summary", "Modificación de Requisitos"),
                        usage_context={
                            "project_id": project_id,
                            "user_id": user_id,
                            "provider": provider,
                            "model": model_name,
                            "access_token": access_token,
                        },
                    )
                    parsed["downstream_impacts"] = [imp.model_dump() for imp in impacts]
                except Exception as prop_err:
                    logger.error("[run_requirements_chat_agent] Error during downstream propagation: %s", prop_err)
                    parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        logger.error("[run_requirements_chat_agent] Error: %s", e)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas agregar o modificar algún requisito o funcionalidad específica?",
        "has_proposal": False
    }





def run_design_chat_agent(
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
) -> dict:
    """Execute the design conversational chat assistant to analyze user requests and produce proposals."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    current_doc = (current_content and current_content.strip()) or _read_design_from_db(access_token, project_id, spec_id) or ""
    brief_content = _read_brief_from_db(access_token, project_id) or ""
    roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
    specs_list = _read_specs_from_db(access_token, project_id) or []
    spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
    overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
    requirements_content = _read_requirements_from_db(access_token, project_id, spec_id) or ""
    steering_content = _read_document(project_id, "steering", None) or DEFAULT_STEERING

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    spec_name = spec_info.get("name", "Módulo Actual")

    system_prompt = _load_design_chat_system()

    brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
    roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
    specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
    spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
    overview_sec = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""
    reqs_sec = f"REQUISITOS DEL MÓDULO (Funcionalidades y Reglas a Satisfacer):\n```markdown\n{requirements_content}\n```\n\n" if requirements_content else ""
    steering_sec = f"TECNOLOGÍA Y CONVENCIONES (STEERING):\n```markdown\n{steering_content}\n```\n\n"

    user_prompt = (
        f"PROYECTO: {proj_name}\n"
        f"MÓDULO: {spec_name}\n\n"
        f"{brief_sec}"
        f"{roadmap_sec}"
        f"{specs_sec}"
        f"{spec_info_sec}"
        f"{overview_sec}"
        f"{reqs_sec}"
        f"{steering_sec}"
        f"DOCUMENTO DE DISEÑO ACTUAL DEL MÓDULO:\n```json\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido respetando el esquema con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, "design", spec_id, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    try:
        res = resolved_model.invoke(messages)
        _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, "Design", user_prompt, res)
        content_text = extract_response_text(res)

        parsed = normalize_parsed_chat_result(parse_llm_json(content_text))
        if parsed:
            if parsed.get("has_proposal") and isinstance(parsed.get("proposal"), dict):
                parsed["proposal"]["doc_key"] = "design"
                parsed["proposal"]["spec_id"] = spec_id
                parsed["proposal"]["original_content"] = current_doc
                from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
                raw_changes = parsed["proposal"].get("changes", [])
                if isinstance(raw_changes, list):
                    parsed["proposal"]["changes"] = _consolidate_changes(raw_changes)
                parsed["downstream_impacts"] = []
            return parsed
    except Exception as e:
        logger.error("[run_design_chat_agent] Error: %s", e)

    return {
        "reply_text": "He analizado tu mensaje. ¿Deseas hacer algún cambio específico en el diseño de clases o componentes de este módulo?",
        "has_proposal": False
    }


async def stream_chat_agent(
    doc_key: str,
    project_id: str,
    user_id: str,
    access_token: str,
    api_key: str,
    provider: str,
    model_name: str,
    message: str,
    current_content: str | None = None,
    spec_id: str | None = None,
):
    """Async generator for streaming chat agent responses with real-time SSE chunks and multi-turn history."""
    resolved_model = _resolve_model(provider, model_name, api_key)
    raw_doc_key = "brief" if doc_key in ("brief", "discovery", "") else doc_key
    spec_info: dict = {}

    if raw_doc_key == "specs":
        if current_content and current_content.strip() and "###" in current_content:
            current_doc = current_content.strip()
        else:
            specs_list = _read_specs_from_db(access_token, project_id)
            if specs_list:
                lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
                for idx, s in enumerate(specs_list, start=1):
                    deps_raw = s.get("dependencies", "Ninguna")
                    deps_str = ", ".join(deps_raw) if isinstance(deps_raw, list) else str(deps_raw or "Ninguna")
                    lines.append(f"### {idx}. {s.get('name', '')}\n- **Descripción:** {s.get('description', '')}\n- **Dependencias:** {deps_str}\n")
                current_doc = "\n".join(lines)
            else:
                current_doc = (current_content and current_content.strip()) or "# Especificaciones del Producto\n\nNo se han identificado módulos aún."
        system_prompt = _load_specs_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable Aguas Arriba):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO DEL PROYECTO (Fuente de Verdad de Módulos y Arquitectura - Inmutable Aguas Arriba):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        upstream_context = f"{brief_sec}{roadmap_sec}"
        doc_label = "Especificaciones y Módulos"

    elif raw_doc_key == "roadmap":
        current_doc = (current_content and current_content.strip()) or _read_roadmap_from_db(access_token, project_id) or ""
        system_prompt = _load_roadmap_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        upstream_context = f"DISCOVERY BRIEF DE NOCIÓN DEL PROYECTO (Fuente de Verdad de solo lectura):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        doc_label = "Roadmap"

    elif raw_doc_key == "overview":
        current_doc = (current_content and current_content.strip()) or _read_overview_from_db(access_token, project_id, spec_id) or ""
        system_prompt = _load_overview_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        specs_list = _read_specs_from_db(access_token, project_id) or []
        spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
        spec_name = spec_info.get("name", "Módulo Actual")

        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
        spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
        upstream_context = f"{brief_sec}{roadmap_sec}{specs_sec}{spec_info_sec}"
        doc_label = f"Overview ({spec_name})"

    elif raw_doc_key == "requirements":
        current_doc = (current_content and current_content.strip()) or _read_requirements_from_db(access_token, project_id, spec_id) or ""
        system_prompt = _load_requirements_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        specs_list = _read_specs_from_db(access_token, project_id) or []
        spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
        overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
        spec_name = spec_info.get("name", "Módulo Actual")

        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
        spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
        overview_sec = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out - Inmutable):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""
        upstream_context = f"{brief_sec}{roadmap_sec}{specs_sec}{spec_info_sec}{overview_sec}"
        doc_label = f"Requisitos ({spec_name})"

    elif raw_doc_key == "design":
        current_doc = (current_content and current_content.strip()) or _read_design_from_db(access_token, project_id, spec_id) or ""
        system_prompt = _load_design_chat_system()
        brief_content = _read_brief_from_db(access_token, project_id) or ""
        roadmap_content = _read_roadmap_from_db(access_token, project_id) or ""
        specs_list = _read_specs_from_db(access_token, project_id) or []
        spec_info = _read_spec_info_from_db(access_token, project_id, spec_id) or {}
        overview_content = _read_overview_from_db(access_token, project_id, spec_id) or ""
        requirements_content = _read_requirements_from_db(access_token, project_id, spec_id) or ""
        steering_content = _read_document(project_id, "steering", None) or DEFAULT_STEERING
        spec_name = spec_info.get("name", "Módulo Actual")

        brief_sec = f"DISCOVERY BRIEF DEL PROYECTO (Fuente de Verdad de Negocio - Inmutable):\n```markdown\n{brief_content}\n```\n\n" if brief_content else ""
        roadmap_sec = f"ROADMAP MAESTRO (Fuente de Verdad de Arquitectura - Inmutable):\n```markdown\n{roadmap_content}\n```\n\n" if roadmap_content else ""
        specs_sec = f"{_format_specs_summary(specs_list)}\n\n" if specs_list else ""
        spec_info_sec = f"INFORMACIÓN DEL MÓDULO ACTUAL:\n- Nombre: {spec_name}\n- Descripción: {spec_info.get('description', '')}\n- Dependencias Upstream: {spec_info.get('dependencies', 'Ninguna')}\n\n"
        overview_sec = f"OVERVIEW DEL MÓDULO (Límites Scope In / Out):\n```markdown\n{overview_content}\n```\n\n" if overview_content else ""
        reqs_sec = f"REQUISITOS DEL MÓDULO (Funcionalidades y Reglas):\n```markdown\n{requirements_content}\n```\n\n" if requirements_content else ""
        steering_sec = f"TECNOLOGÍA Y CONVENCIONES (STEERING):\n```markdown\n{steering_content}\n```\n\n"
        upstream_context = f"{brief_sec}{roadmap_sec}{specs_sec}{spec_info_sec}{overview_sec}{reqs_sec}{steering_sec}"
        doc_label = f"Diseño ({spec_name})"

    elif raw_doc_key == "brief":
        current_doc = (current_content and current_content.strip()) or _read_brief_from_db(access_token, project_id) or ""
        system_prompt = _load_discovery_chat_system()
        upstream_context = ""
        doc_label = "Discovery Brief"

    else:
        yield {
            "event": "error",
            "data": {"code": "unsupported_doc_key", "message": f"Unsupported chat phase: {doc_key}"},
        }
        return

    proj_info = _read_project_info_from_db(access_token, project_id) or {}
    proj_name = proj_info.get("name", "Proyecto")
    resolved_model = project_document_model(
        resolved_model, project_id, raw_doc_key, language=proj_info.get("content_language", "es")
    )

    user_prompt = (
        f"PROYECTO: {proj_name}\n\n"
        f"{upstream_context}"
        f"DOCUMENTO {doc_label.upper()} ACTUAL:\n```markdown\n{current_doc}\n```\n\n"
        f"SOLICITUD DEL USUARIO EN EL CHAT:\n{message}\n\n"
        "Responde ESTRICTAMENTE en formato JSON plano válido con 'reply_text', 'has_proposal', 'architecture_alert' (si aplica) y 'proposal' (si aplica)."
    )

    history_msgs = dedupe_trailing_user_message(
        _get_conversation_history_messages(access_token, project_id, raw_doc_key, spec_id, limit=8),
        message,
    )
    messages = [
        SystemMessage(content=system_prompt),
        *history_msgs,
        HumanMessage(content=user_prompt),
    ]

    accumulated = ""
    last_yielded_len = 0
    logged_proposal_started = False
    logged_changes_started = False

    yield {"event": "log", "data": progress_message("analysis", phase=raw_doc_key, model=model_name)}

    token_tracker = TokenUsageLoggerCallback(
        project_id=project_id,
        user_id=user_id,
        feature="chat_assistant",
        stage=raw_doc_key,
        agent_role="Chat Assistant",
        provider=provider,
        model=model_name,
        access_token=access_token,
    )

    try:
        async for chunk in resolved_model.astream(messages, config={"callbacks": [token_tracker]}):
            chunk_text = extract_response_text(chunk)
            if not chunk_text:
                continue
            accumulated += chunk_text

            # Stream every single raw token in real-time
            yield {"event": "raw_chunk", "data": {"text": chunk_text}}

            match_reply = re.search(r'"reply_text"\s*:\s*"((?:[^"\\]|\\.)*)', accumulated)
            if match_reply:
                current_raw = match_reply.group(1)
                try:
                    current_clean = json.loads(f'"{current_raw}"')
                except Exception:
                    current_clean = current_raw.replace('\\"', '"').replace('\\n', '\n')

                new_delta = current_clean[last_yielded_len:]
                if new_delta:
                    last_yielded_len = len(current_clean)
                    yield {"event": "chunk", "data": {"text": new_delta}}

            if not logged_proposal_started and ('"proposed_content"' in accumulated or '"proposal"' in accumulated):
                logged_proposal_started = True
                yield {"event": "log", "data": progress_message("draft")}

            if not logged_changes_started and '"changes"' in accumulated:
                logged_changes_started = True
                yield {"event": "log", "data": progress_message("sections")}

    except Exception as e:
        logger.error("[stream_chat_agent] Error during streaming: %s", e)
        norm = normalize_llm_error(e, provider=provider, model_name=model_name)
        yield {"event": "error", "data": norm}
        return

    yield {"event": "log", "data": progress_message("validate")}
    parsed_result = normalize_parsed_chat_result(parse_llm_json(accumulated))
    if not parsed_result:
        parsed_result = {
            "reply_text": (
                "I could not prepare a complete proposal. Please try again."
                if proj_info.get("content_language") == "en"
                else "No pude preparar una propuesta completa. Inténtalo de nuevo."
            ),
            "has_proposal": False,
        }
    else:
        domain_eval = parsed_result.get("domain_evaluation") if isinstance(parsed_result.get("domain_evaluation"), dict) else {}
        eval_status = str(domain_eval.get("status", "")).lower()
        if eval_status == "incompatible" or parsed_result.get("is_domain_conflict"):
            parsed_result["has_proposal"] = False
            parsed_result["proposal"] = None
            conflict_reason = (
                domain_eval.get("reasoning")
                or parsed_result.get("reply_text")
                or "La funcionalidad solicitada pertenece a un dominio ajeno que rompe la frontera conceptual del producto."
            )
            parsed_result["architecture_alert"] = {
                "title": "Conflicto de Arquitectura y Dominio Detectado",
                "conflict_type": "incompatible_domain",
                "conflict": conflict_reason,
                "description": conflict_reason,
                "impact": "Incompatibilidad de Dominio y Coherencia de Producto.",
                "recommendation": "Mantener el alcance acotado al dominio central definido en el Discovery Brief o considerar la creación de un producto independiente.",
            }

        if parsed_result.get("has_proposal") and isinstance(parsed_result.get("proposal"), dict):
            from app.modules.agents.propagation.downstream_analyzer import _consolidate_changes
            raw_changes = parsed_result["proposal"].get("changes", [])
            if isinstance(raw_changes, list):
                parsed_result["proposal"]["changes"] = _consolidate_changes(raw_changes)
            parsed_result["proposal"]["doc_key"] = raw_doc_key
            parsed_result["proposal"]["original_content"] = current_doc
            if spec_id:
                parsed_result["proposal"]["spec_id"] = spec_id
                if spec_info and spec_info.get("name"):
                    parsed_result["proposal"]["spec_name"] = spec_info.get("name")

            if raw_doc_key == "brief":
                p_content = parsed_result["proposal"].get("proposed_content", "")
                if p_content:
                    parsed_result["proposal"]["proposed_content"] = sanitize_brief_content(p_content)

            # Downstream cascade propagation across all phases & subphases
            if raw_doc_key in ("brief", "discovery", "roadmap", "specs", "overview", "requirements"):
                try:
                    from app.modules.agents.propagation import propagate_cascade
                    log_queue = asyncio.Queue()

                    def on_progress_sync(text: dict):
                        log_queue.put_nowait(text)

                    cascade_task = asyncio.create_task(
                        propagate_cascade(
                            model=resolved_model,
                            access_token=access_token,
                            project_id=project_id,
                            source_doc_key=raw_doc_key,
                            source_spec_id=spec_id,
                            source_original_content=current_doc,
                            source_proposed_content=parsed_result["proposal"].get("proposed_content", ""),
                            change_summary=parsed_result["proposal"].get("summary", "Modificación del documento"),
                            usage_context={
                                "project_id": project_id,
                                "user_id": user_id,
                                "provider": provider,
                                "model": model_name,
                                "access_token": access_token,
                            },
                            on_progress=on_progress_sync,
                        )
                    )

                    try:
                        while not cascade_task.done():
                            try:
                                log_msg = await asyncio.wait_for(log_queue.get(), timeout=0.15)
                                yield {"event": "log", "data": log_msg}
                            except TimeoutError:
                                pass

                        while not log_queue.empty():
                            log_msg = log_queue.get_nowait()
                            yield {"event": "log", "data": log_msg}

                        impacts = await cascade_task
                        parsed_result["downstream_impacts"] = [i.model_dump() for i in impacts]
                    finally:
                        if not cascade_task.done():
                            cascade_task.cancel()
                            with contextlib.suppress(asyncio.CancelledError, Exception):
                                await cascade_task
                except Exception as p_err:
                    logger.error("[stream_chat_agent] Propagation error: %s", p_err)
                    yield {"event": "log", "data": progress_message("propagationWarning")}

    yield {"event": "log", "data": progress_message("save")}
    proposal_data = parsed_result.get("proposal") if parsed_result.get("has_proposal") else None
    if proposal_data and isinstance(proposal_data, dict):
        proposal_data["status"] = "pending"
        if parsed_result.get("downstream_impacts"):
            proposal_data["downstream_impacts"] = parsed_result.get("downstream_impacts")
    elif not proposal_data and parsed_result.get("architecture_alert"):
        proposal_data = {"architecture_alert": parsed_result.get("architecture_alert")}

    saved_msg = save_chat_message_to_db(
        access_token=access_token,
        user_id=user_id,
        project_id=project_id,
        doc_key=raw_doc_key,
        spec_id=spec_id,
        role="agent",
        agent_name=f"Asistente de {raw_doc_key.capitalize()}",
        message_text=parsed_result.get("reply_text", ""),
        proposal_json=proposal_data,
    )

    if saved_msg and parsed_result.get("has_proposal") and isinstance(parsed_result.get("proposal"), dict):
        msg_id = str(saved_msg.get("id"))
        parsed_result["proposal"]["id"] = msg_id
        parsed_result["proposal"]["message_id"] = msg_id
        parsed_result["proposal"]["status"] = "pending"

    yield {"event": "complete", "data": parsed_result}


