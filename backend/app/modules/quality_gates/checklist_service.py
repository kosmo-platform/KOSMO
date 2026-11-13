"""
Checklist Service for Quality Gates in KOSMO.
Generates, persists, and updates reviewer-owned quality checklists per phase.
Backed by SQLAlchemy ORM.
"""
from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import desc, select

from app.db.session import get_sync_session
from app.modules.agents.common.document_language import project_document_model
from app.modules.agents.service import _log_chat_token_usage, _resolve_model
from app.modules.projects.models import Document
from app.modules.quality_gates.context_builder import build_quality_gates_context
from app.modules.quality_gates.models import Checklist
from app.modules.quality_gates.schemas import ChecklistItem, ChecklistResponse
from app.modules.quality_gates.utils import (
    clean_integrated_document,
    get_canonical_integration_prompt,
    parse_quality_gates_json,
)


def _load_checklist_system_prompt() -> str:
    path = Path(__file__).resolve().parent.parent.parent.parent / "framework-quality-gates-kit" / "prompts" / "checklist-system.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return "Eres el Auditor de Calidad de Requisitos de KOSMO. Genera un checklist de calidad en formato JSON."


def generate_phase_checklist(
    access_token: str,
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
    ctx = build_quality_gates_context(access_token, project_id, doc_key, spec_id)
    formatted_context = ctx.to_formatted_context(skill_type="checklist")

    system_prompt = _load_checklist_system_prompt()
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

    res = resolved_model.invoke(messages)
    _log_chat_token_usage(
        project_id,
        user_id,
        access_token,
        provider,
        model_name,
        f"Checklist:Generate:{doc_key}",
        user_prompt,
        res,
        agent_role="Auditor de Calidad (Checklist)",
    )

    content_text = getattr(res, "content", "")
    if isinstance(content_text, list):
        content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

    parsed = parse_quality_gates_json(content_text)
    items_data = []
    if parsed and isinstance(parsed, dict) and "items" in parsed and isinstance(parsed["items"], list):
        for idx, item in enumerate(parsed["items"], start=1):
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

    # If parsing failed or was empty, provide fallback structured items
    if not items_data:
        items_data = [
            ChecklistItem(
                id="CHK-001",
                dimension="Completeness",
                question=f"¿Se encuentran definidos todos los flujos principales en '{ctx.target_doc_label}'?",
                reference="General",
                scenario_type="primary",
                status="pending",
            ),
            ChecklistItem(
                id="CHK-002",
                dimension="Clarity",
                question="¿Los términos y reglas descritos poseen criterios de aceptación verificables?",
                reference="General",
                scenario_type="non_functional",
                status="pending",
            ),
        ]

    # Save to Database via SQLAlchemy
    p_uuid = uuid.UUID(project_id)
    s_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        chk = Checklist(
            project_id=p_uuid,
            spec_id=s_uuid,
            doc_key=doc_key,
            focus=focus,
            items=[it.model_dump() for it in items_data],
        )
        session.add(chk)
        session.flush()
        session.refresh(chk)

        satisfied_count = sum(1 for it in items_data if it.status == "satisfied")

        return ChecklistResponse(
            id=str(chk.id),
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            focus=focus,
            items=items_data,
            total_items=len(items_data),
            satisfied_items=satisfied_count,
            created_at=str(chk.created_at or ""),
            updated_at=str(chk.updated_at or ""),
        )


def get_latest_checklist(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> ChecklistResponse | None:
    """Retrieves the most recent checklist for the specified phase / spec."""
    p_uuid = uuid.UUID(project_id)
    s_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        stmt = (
            select(Checklist)
            .where(Checklist.project_id == p_uuid, Checklist.doc_key == doc_key)
        )
        if s_uuid:
            stmt = stmt.where(Checklist.spec_id == s_uuid)
        else:
            stmt = stmt.where(Checklist.spec_id.is_(None))

        stmt = stmt.order_by(desc(Checklist.updated_at)).limit(1)
        chk = session.execute(stmt).scalar_one_or_none()
        if not chk:
            return None

        raw_items = chk.items or []
        items = []
        if isinstance(raw_items, list):
            for raw in raw_items:
                with contextlib.suppress(Exception):
                    items.append(ChecklistItem(**raw))

        satisfied_count = sum(1 for it in items if it.status == "satisfied")

        return ChecklistResponse(
            id=str(chk.id),
            project_id=project_id,
            spec_id=str(chk.spec_id) if chk.spec_id else None,
            doc_key=chk.doc_key or doc_key,
            focus=chk.focus or "general",
            items=items,
            total_items=len(items),
            satisfied_items=satisfied_count,
            created_at=str(chk.created_at or ""),
            updated_at=str(chk.updated_at or ""),
        )


def update_checklist_items(
    access_token: str,
    checklist_id: str,
    items: list[ChecklistItem],
    user_id: str | None = None,
) -> ChecklistResponse | None:
    """Updates the status and reviewer notes of items in an existing checklist."""
    c_uuid = uuid.UUID(checklist_id)

    with get_sync_session() as session:
        chk = session.get(Checklist, c_uuid)
        if not chk:
            return None

        if user_id:
            from app.db.models import Project
            proj = session.get(Project, chk.project_id)
            if not proj or str(proj.owner_id) != str(user_id):
                return None

        if any(item.get("_translation_stale") for item in (chk.items or [])):
            raise HTTPException(status_code=409, detail="translation_source_changed")
        chk.items = [it.model_dump() for it in items]
        chk.updated_at = datetime.now(UTC)
        session.flush()
        session.refresh(chk)

        satisfied_count = sum(1 for it in items if it.status == "satisfied")

        return ChecklistResponse(
            id=str(chk.id),
            project_id=str(chk.project_id),
            spec_id=str(chk.spec_id) if chk.spec_id else None,
            doc_key=chk.doc_key or "",
            focus=chk.focus or "general",
            items=items,
            total_items=len(items),
            satisfied_items=satisfied_count,
            created_at=str(chk.created_at or ""),
            updated_at=str(chk.updated_at or ""),
        )


def apply_checklist_remediations(
    access_token: str,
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
    real_doc_key = "brief" if doc_key == "discovery" else doc_key
    c_uuid = uuid.UUID(checklist_id)
    p_uuid = uuid.UUID(project_id)
    s_uuid = uuid.UUID(spec_id) if spec_id else None

    # 1. Fetch current checklist
    with get_sync_session() as session:
        chk = session.scalar(
            select(Checklist).where(
                Checklist.id == c_uuid,
                Checklist.project_id == p_uuid,
                Checklist.doc_key == real_doc_key,
            )
        )
        if not chk or chk.spec_id != s_uuid:
            raise HTTPException(status_code=404, detail=f"Checklist with ID {checklist_id} not found.")

        raw_items = chk.items or []
        if any(item.get("_translation_stale") for item in raw_items):
            raise HTTPException(status_code=409, detail="translation_source_changed")
        failed_items_to_remediate = []
        updated_items = []

        for it_dict in raw_items:
            it = ChecklistItem(**it_dict)
            if it.id in failed_item_ids:
                failed_items_to_remediate.append(it)
                it.status = "satisfied"
                if not it.reviewer_note:
                    it.reviewer_note = "Remediado automáticamente mediante IA."
            updated_items.append(it)

        if not failed_items_to_remediate:
            return ChecklistResponse(
                id=str(chk.id),
                project_id=project_id,
                spec_id=spec_id,
                doc_key=real_doc_key,
                focus=chk.focus or "general",
                items=updated_items,
                total_items=len(updated_items),
                satisfied_items=sum(1 for x in updated_items if x.status == "satisfied"),
                created_at=str(chk.created_at or ""),
                updated_at=str(chk.updated_at or ""),
            )

        # 2. Read current document content
        stmt = select(Document).where(Document.project_id == p_uuid, Document.doc_key == real_doc_key)
        if s_uuid:
            stmt = stmt.where(Document.spec_id == s_uuid)
        else:
            stmt = stmt.where(Document.spec_id.is_(None))
        existing_doc = session.execute(stmt).scalar_one_or_none()
        current_content = existing_doc.content if existing_doc else ""
        original_content = current_content

    # 3. Single LLM batch rewrite
    ctx = build_quality_gates_context(access_token, project_id, real_doc_key, spec_id)
    remediations_summary = "\n\n".join(
        f"### Item Fallido {i} ({it.id} - Dimensión: {it.dimension} - Escenario: {it.scenario_type}):\n"
        f"- **Criterio / Pregunta de Calidad que NO se cumplía:** {it.question}\n"
        f"- **Referencia / Sección Afectada:** {it.reference or 'General'}\n"
        f"- **Nota / Contexto del Revisor:** {it.reviewer_note or 'Incorporar los detalles, validaciones o flujos requeridos para satisfacer este criterio.'}"
        for i, it in enumerate(failed_items_to_remediate, start=1)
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

    resolved_model = project_document_model(
        _resolve_model(provider, model_name, api_key), project_id, ctx.doc_key, language=ctx.content_language
    )
    res = resolved_model.invoke([
        SystemMessage(content=integration_system_prompt),
        HumanMessage(content=user_prompt),
    ])

    if user_id and access_token:
        _log_chat_token_usage(
            project_id,
            user_id,
            access_token,
            provider,
            model_name,
            f"Checklist:Remediate:{real_doc_key}",
            user_prompt,
            res,
            agent_role="Checklist (Remediación)",
        )

    raw_res = getattr(res, "content", "")
    if isinstance(raw_res, list):
        raw_res = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in raw_res)

    updated_content = clean_integrated_document(raw_res, real_doc_key, current_content)

    # 4. Save updated document and checklist to DB via SQLAlchemy
    with get_sync_session() as session:
        if updated_content and len(updated_content) > 50:
            doc_stmt = select(Document).where(Document.project_id == p_uuid, Document.doc_key == real_doc_key)
            if s_uuid:
                doc_stmt = doc_stmt.where(Document.spec_id == s_uuid)
            else:
                doc_stmt = doc_stmt.where(Document.spec_id.is_(None))
            target_doc = session.execute(doc_stmt).scalar_one_or_none()
            if target_doc and target_doc.content != original_content:
                raise HTTPException(status_code=409, detail="document_changed")
            if target_doc:
                target_doc.content = updated_content
                target_doc.generated = True
                target_doc.updated_at = datetime.now(UTC)
            else:
                session.add(
                    Document(
                        project_id=p_uuid,
                        spec_id=s_uuid,
                        doc_key=real_doc_key,
                        content=updated_content,
                        generated=True,
                    )
                )

        target_chk = session.scalar(
            select(Checklist).where(
                Checklist.id == c_uuid,
                Checklist.project_id == p_uuid,
                Checklist.doc_key == real_doc_key,
            )
        )
        if target_chk and target_chk.spec_id == s_uuid:
            target_chk.items = [it.model_dump() for it in updated_items]
            target_chk.updated_at = datetime.now(UTC)
            session.flush()
            session.refresh(target_chk)
            created_at_val = str(target_chk.created_at or "")
            updated_at_val = str(target_chk.updated_at or "")
            focus_val = target_chk.focus or "general"
        else:
            created_at_val = ""
            updated_at_val = ""
            focus_val = "general"

    satisfied_count = sum(1 for it in updated_items if it.status == "satisfied")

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
