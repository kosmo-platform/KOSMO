"""
Checklist Service for Quality Gates in KOSMO.
Generates, persists, and updates reviewer-owned quality checklists per phase.
Backed by SQLAlchemy ORM.
"""
from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import desc, select

from app.db.session import get_sync_session
from app.modules.agents.chat.chat_helpers import _log_chat_token_usage
from app.modules.agents.common.content_sanitizers import extract_response_text
from app.modules.agents.common.document_language import project_document_model
from app.modules.agents.common.model_factory import get_chat_model as _resolve_model
from app.modules.projects.models import Document
from app.modules.quality_gates.context_builder import build_quality_gates_context
from app.modules.quality_gates.integration_persistence import (
    invoke_document_integration_llm,
    save_integrated_document_if_unchanged,
)
from app.modules.quality_gates.models import Checklist
from app.modules.quality_gates.prompts import get_checklist_system_prompt
from app.modules.quality_gates.schemas import ChecklistItem, ChecklistResponse
from app.modules.quality_gates.utils import (
    get_canonical_integration_prompt,
    normalize_qg_doc_key,
    parse_quality_gates_json,
)


def _load_checklist_system_prompt(language: str = "es") -> str:
    return get_checklist_system_prompt(language)


def generate_phase_checklist(
    user_id: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    focus: str = "general",
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> ChecklistResponse:
    """Generates a structured quality checklist for the specified phase and stores it in DB."""
    # 1. Build rich context for the target phase
    ctx = build_quality_gates_context(project_id, doc_key, spec_id)
    formatted_context = ctx.to_formatted_context(skill_type="checklist")

    system_prompt = _load_checklist_system_prompt(ctx.content_language)
    user_prompt = (
        f"Analiza el siguiente contexto del proyecto y el documento actual de la fase '{ctx.target_doc_label}'.\n"
        f"Foco solicitado para este checklist: '{focus}'.\n\n"
        f"{formatted_context}\n\n"
        f"Genera entre 10 y 20 preguntas de calidad críticas para esta fase en formato JSON."
    )

    resolved_model = project_document_model(
        _resolve_model(provider, model_name, api_key), project_id, ctx.doc_key, language=ctx.content_language
    )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]

    model_response = resolved_model.invoke(messages)
    _log_chat_token_usage(
        project_id,
        user_id,
        provider,
        model_name,
        f"Checklist:Generate:{doc_key}",
        user_prompt,
        model_response,
        agent_role="Auditor de Calidad (Checklist)",
    )

    content_text = extract_response_text(model_response)
    parsed = parse_quality_gates_json(content_text)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
        raise HTTPException(status_code=502, detail="checklist_invalid_response")

    items_data = []
    for idx, item in enumerate(parsed["items"], start=1):
        if not isinstance(item, dict):
            continue
        item_id = item.get("id") or f"CHK-{idx:03d}"
        dimension = item.get("dimension") or "Completeness"
        if dimension not in ("Completeness", "Clarity", "Consistency", "Measurability", "Coverage"):
            dimension = "Completeness"
        scenario = item.get("scenario_type") or "primary"
        if scenario not in ("primary", "alternate", "exception", "recovery", "non_functional"):
            scenario = "primary"

        items_data.append(
            ChecklistItem(
                id=item_id,
                dimension=dimension,
                question=str(item.get("question", "")),
                reference=str(item.get("reference")) if item.get("reference") else None,
                scenario_type=scenario,
                status="pending",
                reviewer_note=None,
            )
        )

    # Save to Database via SQLAlchemy
    real_doc_key = normalize_qg_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        checklist = Checklist(
            project_id=project_uuid,
            spec_id=spec_uuid,
            doc_key=real_doc_key,
            focus=focus,
            items=[checklist_item.model_dump() for checklist_item in items_data],
        )
        session.add(checklist)
        session.flush()
        session.refresh(checklist)

        satisfied_count = sum(1 for checklist_item in items_data if checklist_item.status == "satisfied")

        return ChecklistResponse(
            id=str(checklist.id),
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            focus=focus,
            items=items_data,
            total_items=len(items_data),
            satisfied_items=satisfied_count,
            created_at=str(checklist.created_at or ""),
            updated_at=str(checklist.updated_at or ""),
        )


def get_latest_checklist(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> ChecklistResponse | None:
    """Retrieves the most recent checklist for the specified phase / spec."""
    real_doc_key = normalize_qg_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        stmt = (
            select(Checklist)
            .where(Checklist.project_id == project_uuid, Checklist.doc_key.in_([doc_key, real_doc_key]))
        )
        if spec_uuid:
            stmt = stmt.where(Checklist.spec_id == spec_uuid)
        else:
            stmt = stmt.where(Checklist.spec_id.is_(None))

        stmt = stmt.order_by(desc(Checklist.updated_at)).limit(1)
        checklist = session.execute(stmt).scalar_one_or_none()
        if not checklist:
            return None

        raw_items = checklist.items or []
        items = []
        if isinstance(raw_items, list):
            for raw in raw_items:
                with contextlib.suppress(Exception):
                    items.append(ChecklistItem(**raw))

        satisfied_count = sum(1 for checklist_item in items if checklist_item.status == "satisfied")

        return ChecklistResponse(
            id=str(checklist.id),
            project_id=project_id,
            spec_id=str(checklist.spec_id) if checklist.spec_id else None,
            doc_key=checklist.doc_key or doc_key,
            focus=checklist.focus or "general",
            items=items,
            total_items=len(items),
            satisfied_items=satisfied_count,
            created_at=str(checklist.created_at or ""),
            updated_at=str(checklist.updated_at or ""),
        )


def update_checklist_items(
    checklist_id: str,
    items: list[ChecklistItem],
    user_id: str | None = None,
) -> ChecklistResponse | None:
    """Updates the status and reviewer notes of items in an existing checklist."""
    checklist_uuid = uuid.UUID(checklist_id)

    with get_sync_session() as session:
        checklist = session.get(Checklist, checklist_uuid)
        if not checklist:
            return None

        if user_id:
            from app.db.models import Project
            project = session.get(Project, checklist.project_id)
            if not project or str(project.owner_id) != str(user_id):
                return None

        if any(item.get("_translation_stale") for item in (checklist.items or [])):
            raise HTTPException(status_code=409, detail="translation_source_changed")
        checklist.items = [checklist_item.model_dump() for checklist_item in items]
        checklist.updated_at = datetime.now(UTC)
        session.flush()
        session.refresh(checklist)

        satisfied_count = sum(1 for checklist_item in items if checklist_item.status == "satisfied")

        return ChecklistResponse(
            id=str(checklist.id),
            project_id=str(checklist.project_id),
            spec_id=str(checklist.spec_id) if checklist.spec_id else None,
            doc_key=checklist.doc_key or "",
            focus=checklist.focus or "general",
            items=items,
            total_items=len(items),
            satisfied_items=satisfied_count,
            created_at=str(checklist.created_at or ""),
            updated_at=str(checklist.updated_at or ""),
        )


def apply_checklist_remediations(
    project_id: str,
    checklist_id: str,
    doc_key: str,
    spec_id: str | None,
    failed_item_ids: list[str],
    user_id: str | None = None,
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> ChecklistResponse:
    """
    Applies batch remediations for failed checklist items in a single LLM execution,
    updating the document inline and marking resolved items as 'satisfied'.
    """
    real_doc_key = normalize_qg_doc_key(doc_key)
    if real_doc_key in ("specs", "design"):
        raise HTTPException(status_code=400, detail="checklist_remediation_unsupported_doc_key")
    checklist_uuid = uuid.UUID(checklist_id)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    # 1. Fetch current checklist
    with get_sync_session() as session:
        checklist = session.scalar(
            select(Checklist).where(
                Checklist.id == checklist_uuid,
                Checklist.project_id == project_uuid,
                Checklist.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if not checklist or checklist.spec_id != spec_uuid:
            raise HTTPException(status_code=404, detail=f"Checklist with ID {checklist_id} not found.")

        raw_items = checklist.items or []
        if any(item.get("_translation_stale") for item in raw_items):
            raise HTTPException(status_code=409, detail="translation_source_changed")
        failed_items_to_remediate = []
        updated_items = []

        for item_data in raw_items:
            checklist_item = ChecklistItem(**item_data)
            if checklist_item.id in failed_item_ids:
                failed_items_to_remediate.append(checklist_item)
                checklist_item.status = "satisfied"
                if not checklist_item.reviewer_note:
                    checklist_item.reviewer_note = "Remediado automáticamente mediante IA."
            updated_items.append(checklist_item)

        if not failed_items_to_remediate:
            return ChecklistResponse(
                id=str(checklist.id),
                project_id=project_id,
                spec_id=spec_id,
                doc_key=real_doc_key,
                focus=checklist.focus or "general",
                items=updated_items,
                total_items=len(updated_items),
                satisfied_items=sum(1 for updated_item in updated_items if updated_item.status == "satisfied"),
                created_at=str(checklist.created_at or ""),
                updated_at=str(checklist.updated_at or ""),
            )

        # 2. Read current document content
        stmt = select(Document).where(Document.project_id == project_uuid, Document.doc_key == real_doc_key)
        if spec_uuid:
            stmt = stmt.where(Document.spec_id == spec_uuid)
        else:
            stmt = stmt.where(Document.spec_id.is_(None))
        existing_document = session.execute(stmt).scalar_one_or_none()
        current_content = existing_document.content if existing_document else ""
        original_content = current_content

    # 3. Single LLM batch rewrite
    ctx = build_quality_gates_context(project_id, real_doc_key, spec_id)
    remediations_summary = "\n\n".join(
        f"### Item Fallido {index} ({checklist_item.id} - Dimensión: {checklist_item.dimension} - Escenario: {checklist_item.scenario_type}):\n"
        f"- **Criterio / Pregunta de Calidad que NO se cumplía:** {checklist_item.question}\n"
        f"- **Referencia / Sección Afectada:** {checklist_item.reference or 'General'}\n"
        f"- **Nota / Contexto del Revisor:** {checklist_item.reviewer_note or 'Incorporar los detalles, validaciones o flujos requeridos para satisfacer este criterio.'}"
        for index, checklist_item in enumerate(failed_items_to_remediate, start=1)
    )

    integration_system_prompt = get_canonical_integration_prompt("checklist", real_doc_key)
    user_prompt = (
        f"## ESPECIFICACIÓN ACTUAL ({real_doc_key.upper()}):\n"
        f"{current_content}\n\n"
        f"## CRITERIOS DEL CHECKLIST QUE DEBEN SER REMEDIADOS:\n"
        f"{remediations_summary}\n\n"
        f"Reescribe la especificación COMPLETA satisfaciendo todos los criterios dentro de sus secciones existentes. "
        f"ESTÁ ESTRICTAMENTE PROHIBIDO crear nuevas secciones '##'. Devuelve exactamente UNA copia completa del documento."
    )

    updated_content = invoke_document_integration_llm(
        user_id=user_id,
        project_id=project_id,
        phase_or_document_key=ctx.doc_key,
        normalized_doc_key=real_doc_key,
        content_language=ctx.content_language,
        provider=provider,
        model_name=model_name,
        api_key=api_key,
        system_prompt=integration_system_prompt,
        user_prompt=user_prompt,
        telemetry_stage=f"Checklist:Remediate:{real_doc_key}",
        agent_role="Checklist (Remediación)",
        current_content=current_content,
        failure_detail="checklist_integration_failed",
        resolve_model_fn=_resolve_model,
        wrap_model_for_language_fn=project_document_model,
        log_token_usage_fn=_log_chat_token_usage if user_id else None,
    )

    # 4. Save updated document and checklist to DB via SQLAlchemy
    with get_sync_session() as session:
        if updated_content and len(updated_content) > 50:
            save_integrated_document_if_unchanged(
                session,
                project_uuid=project_uuid,
                spec_uuid=spec_uuid,
                normalized_doc_key=real_doc_key,
                original_content=original_content,
                updated_content=updated_content,
            )

        target_checklist = session.scalar(
            select(Checklist).where(
                Checklist.id == checklist_uuid,
                Checklist.project_id == project_uuid,
                Checklist.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if target_checklist and target_checklist.spec_id == spec_uuid:
            target_checklist.items = [checklist_item.model_dump() for checklist_item in updated_items]
            target_checklist.updated_at = datetime.now(UTC)
            session.flush()
            session.refresh(target_checklist)
            created_at_val = str(target_checklist.created_at or "")
            updated_at_val = str(target_checklist.updated_at or "")
            focus_val = target_checklist.focus or "general"
        else:
            created_at_val = ""
            updated_at_val = ""
            focus_val = "general"

    satisfied_count = sum(1 for checklist_item in updated_items if checklist_item.status == "satisfied")

    return ChecklistResponse(
        id=checklist_id,
        project_id=project_id,
        spec_id=spec_id,
        doc_key=real_doc_key,
        focus=focus_val,
        items=updated_items,
        total_items=len(updated_items),
        satisfied_items=satisfied_count,
        created_at=created_at_val,
        updated_at=updated_at_val,
        updated_content=updated_content if updated_content and len(updated_content) > 50 else None,
    )
