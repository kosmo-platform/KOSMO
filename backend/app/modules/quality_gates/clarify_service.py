"""
Clarify Service — Resolves specification ambiguities through interactive Q&A
and applies refined decisions directly into documents via SQLAlchemy.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError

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
from app.modules.quality_gates.models import ClarifySession
from app.modules.quality_gates.prompts import get_clarify_system_prompt
from app.modules.quality_gates.schemas import (
    ClarifyOption,
    ClarifyProposedChange,
    ClarifyQuestion,
    ClarifySessionResponse,
)
from app.modules.quality_gates.utils import (
    get_canonical_integration_prompt,
    normalize_qg_doc_key,
    parse_quality_gates_json,
)


def _load_clarify_system_prompt(language: str = "es") -> str:
    return get_clarify_system_prompt(language)


def _normalize_doc_key(doc_key: str) -> str:
    return normalize_qg_doc_key(doc_key)


def handle_clarify_turn(
    user_id: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> ClarifySessionResponse:
    """
    Starts or retrieves an active clarification session.
    Generates all clarification questions in a SINGLE LLM invocation so the user
    can answer/omit/navigate instantly with zero latency.
    """
    real_doc_key = _normalize_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    # 1. Fetch or initialize active session
    with get_sync_session() as session:
        stmt = (
            select(ClarifySession)
            .where(
                ClarifySession.project_id == project_uuid,
                ClarifySession.doc_key.in_([doc_key, real_doc_key]),
                ClarifySession.status == "active",
            )
        )
        if spec_uuid:
            stmt = stmt.where(ClarifySession.spec_id == spec_uuid)
        else:
            stmt = stmt.where(ClarifySession.spec_id.is_(None))

        stmt = stmt.order_by(desc(ClarifySession.updated_at)).limit(1)
        session_row = session.execute(stmt).scalar_one_or_none()

        if not session_row:
            # Create new active session
            session_row = ClarifySession(
                project_id=project_uuid,
                spec_id=spec_uuid,
                doc_key=real_doc_key,
                status="active",
                questions_asked=0,
                max_questions=5,
                coverage_map={},
                history=[],
                current_question=None,
            )
            session.add(session_row)
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                session_row = session.execute(stmt).scalar_one_or_none()
                if not session_row:
                    raise

        session_id = str(session_row.id)
        history_data = session_row.history or []
        coverage_map = session_row.coverage_map or {}
        session_created_at = str(session_row.created_at)
        session_updated_at = str(session_row.updated_at)

    # If questions have already been generated in this session, return them immediately (0ms latency!)
    if history_data and len(history_data) > 0:
        parsed_history = [ClarifyQuestion(**history_item) for history_item in history_data]
        return ClarifySessionResponse(
            id=session_id,
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            status="active",
            questions_asked=len(parsed_history),
            max_questions=max(len(parsed_history), 5),
            coverage_map=coverage_map,
            current_question=parsed_history[0] if parsed_history else None,
            questions=parsed_history,
            history=parsed_history,
            is_finished=len(parsed_history) == 0,
            created_at=session_created_at,
            updated_at=session_updated_at,
        )

    # 2. Generate all clarification questions in a single LLM call
    ctx = build_quality_gates_context(project_id, real_doc_key, spec_id)
    formatted_context = ctx.to_formatted_context(skill_type="clarify")

    # Fetch previously answered questions from past sessions in this project and doc_key
    with get_sync_session() as session:
        past_stmt = (
            select(ClarifySession.history)
            .where(
                ClarifySession.project_id == project_uuid,
                ClarifySession.doc_key.in_([doc_key, real_doc_key]),
                ClarifySession.spec_id == spec_uuid if spec_uuid else ClarifySession.spec_id.is_(None),
            )
            .order_by(desc(ClarifySession.updated_at))
            .limit(5)
        )
        past_rows = list(session.execute(past_stmt).scalars().all())

    previously_resolved = []
    for history_entries in past_rows:
        for history_item in history_entries or []:
            if isinstance(history_item, dict) and history_item.get("status") == "answered" and history_item.get("user_answer"):
                q_text = history_item.get("question", "")
                ans_text = history_item.get("user_answer", "")
                cat = history_item.get("category", "General")
                previously_resolved.append(
                    f"- [{cat}] {q_text} -> Decisión adoptada: {ans_text}"
                )

    past_decisions_block = ""
    if previously_resolved:
        past_decisions_block = (
            "## DECISIONES Y ACLARACIONES YA DEFINIDAS EN SESIONES ANTERIORES:\n"
            + "\n".join(previously_resolved[:10])
            + "\n\nIMPORTANTE: Los temas anteriores ya están definidos y consensuados en el texto. "
            "ESTÁ PROHIBIDO volver a preguntar sobre estos mismos temas o sobre micro-variaciones de los mismos. "
            "Si la especificación actual ya cubre estos puntos y no hay nuevas lagunas mayores, devuelve 'questions': [].\n\n"
        )

    system_prompt = _load_clarify_system_prompt(ctx.content_language)
    task_intro = (
        f"Analiza en profundidad el documento '{ctx.target_doc_label}' para identificar entre 1 y 5 "
        "ambigüedades de negocio, público objetivo, propuesta de valor, capacidades clave, casos de uso "
        "o límites de alcance que requieran aclaración inmediata.\n"
        "IMPORTANTE PARA DISCOVERY BRIEF: Este documento define el producto a nivel estratégico y de alcance "
        "(sin stack tecnológico, arquitectura, modelo de datos ni requisitos técnicos RF/RNF); "
        "enfoca tus preguntas exclusivamente en negocio, usuarios, capacidades y límites de alcance."
        if real_doc_key == "brief"
        else (
            f"Analiza en profundidad la especificación '{ctx.target_doc_label}' para identificar entre 1 y 5 decisiones "
            "de diseño, arquitectura, modelo de datos o reglas de negocio de alto nivel que requieran aclaración inmediata."
        )
    )
    user_prompt = (
        f"{task_intro}\n\n"
        f"{past_decisions_block}"
        f"{formatted_context}\n\n"
        f"Devuelve un objeto JSON con el arreglo 'questions' conteniendo todas las preguntas necesarias con sus alternativas y recomendación, "
        f"o 'questions': [] si el documento ya está claro y resuelto."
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
        f"Clarify:{real_doc_key}",
        user_prompt,
        model_response,
        agent_role="Aclarar (Preguntas)",
    )

    content_text = extract_response_text(model_response)
    parsed = parse_quality_gates_json(content_text)
    if not isinstance(parsed, dict) or (
        "questions" not in parsed
        and not isinstance(parsed.get("question"), dict)
        and "question_id" not in parsed
    ):
        with get_sync_session() as session:
            session_entity = session.get(ClarifySession, uuid.UUID(session_id))
            if session_entity and not (session_entity.history or []):
                session_entity.status = "cancelled"
                session_entity.updated_at = datetime.now(UTC)
        raise HTTPException(status_code=502, detail="clarify_invalid_response")

    generated_questions: list[ClarifyQuestion] = []

    if parsed and isinstance(parsed, dict):
        if isinstance(parsed.get("coverage_map"), dict):
            coverage_map = parsed.get("coverage_map")

        raw_questions = parsed.get("questions")
        if not raw_questions and isinstance(parsed.get("question"), dict):
            raw_questions = [parsed.get("question")]
        elif not raw_questions and "question_id" in parsed:
            raw_questions = [parsed]

        if isinstance(raw_questions, list):
            for idx, q_dict in enumerate(raw_questions, start=1):
                if isinstance(q_dict, dict):
                    q_text = str(
                        q_dict.get("question") or q_dict.get("question_text") or ""
                    )
                    if not q_text:
                        continue

                    opts = []
                    for option_item in q_dict.get("options", []):
                        if isinstance(option_item, dict):
                            opts.append(
                                ClarifyOption(
                                    id=str(option_item.get("id", "A")),
                                    label=str(option_item.get("label", "")),
                                    description=str(option_item.get("description", "")),
                                )
                            )

                    prop_change = None
                    raw_change = q_dict.get("proposed_change")
                    if raw_change and isinstance(raw_change, dict):
                        prop_change = ClarifyProposedChange(
                            doc_key=str(raw_change.get("doc_key") or real_doc_key),
                            spec_id=raw_change.get("spec_id") if raw_change.get("spec_id") is not None else spec_id,
                            section=str(raw_change.get("section") or "Especificación"),
                            original_text=str(raw_change.get("original_text") or ""),
                            proposed_text=str(raw_change.get("proposed_text") or ""),
                            summary=str(raw_change.get("summary") or ""),
                        )

                    generated_questions.append(
                        ClarifyQuestion(
                            question_id=str(
                                q_dict.get("question_id", f"CLAR-{idx:03d}")
                            ),
                            question_number=idx,
                            category=str(q_dict.get("category", "General")),
                            question=q_text,
                            why_it_matters=str(q_dict.get("why_it_matters", "")),
                            question_type="multiple_choice" if opts else "short_answer",
                            options=opts,
                            recommended_option=q_dict.get("recommended_option"),
                            proposed_change=prop_change,
                            status="pending",
                        )
                    )

    # 3. Save questions into session row in database via SQLAlchemy
    saved_history = [question.model_dump() for question in generated_questions]
    with get_sync_session() as session:
        session_entity = session.get(ClarifySession, uuid.UUID(session_id))
        if session_entity:
            session_entity.status = "completed" if len(generated_questions) == 0 else "active"
            session_entity.questions_asked = 0
            session_entity.max_questions = max(len(generated_questions), 1)
            session_entity.history = saved_history
            session_entity.current_question = (
                generated_questions[0].model_dump() if generated_questions else None
            )
            session_entity.coverage_map = coverage_map
            session_entity.updated_at = datetime.now(UTC)
            session.flush()
            session_created_at = str(session_entity.created_at)
            session_updated_at = str(session_entity.updated_at)

    return ClarifySessionResponse(
        id=str(session_id),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        status="completed" if len(generated_questions) == 0 else "active",
        questions_asked=len(generated_questions),
        max_questions=max(len(generated_questions), 1),
        coverage_map=coverage_map,
        current_question=generated_questions[0] if generated_questions else None,
        questions=generated_questions,
        history=generated_questions,
        is_finished=len(generated_questions) == 0,
        created_at=session_created_at,
        updated_at=session_updated_at,
    )


def reset_clarify_session(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> bool:
    """Cancels any active or completed clarification session so a new one can be started."""
    real_doc_key = _normalize_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        stmt = select(ClarifySession).where(
            ClarifySession.project_id == project_uuid,
            ClarifySession.doc_key.in_([doc_key, real_doc_key]),
            ClarifySession.status.in_(["active", "completed"]),
        )
        if spec_uuid:
            stmt = stmt.where(ClarifySession.spec_id == spec_uuid)
        else:
            stmt = stmt.where(ClarifySession.spec_id.is_(None))

        rows = list(session.execute(stmt).scalars().all())
        for session_record in rows:
            session_record.status = "cancelled"
            session_record.updated_at = datetime.now(UTC)

    return True


def apply_clarify_batch_proposals(
    project_id: str,
    session_id: str,
    doc_key: str,
    spec_id: str | None = None,
    question_ids: list[str] | None = None,
    answers: dict[str, str] | None = None,
    user_id: str = "",
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> ClarifySessionResponse:
    """
    Applies all selected clarification decisions directly into the body of the document
    using an intelligent LLM rewrite, ensuring seamless cohesion without awkward footer blocks.
    """
    real_doc_key = _normalize_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None
    session_uuid = uuid.UUID(session_id)

    with get_sync_session() as session:
        session_entity = session.scalar(
            select(ClarifySession).where(
                ClarifySession.id == session_uuid,
                ClarifySession.project_id == project_uuid,
                ClarifySession.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if not session_entity or session_entity.spec_id != spec_uuid:
            raise HTTPException(status_code=404, detail="Sesión de Clarify no encontrada")

        history_raw = session_entity.history or []
        if session_entity.status == "cancelled":
            raise HTTPException(status_code=409, detail="translation_source_changed")
        session_coverage_map = session_entity.coverage_map or {}
        session_created_at = str(session_entity.created_at)

        # Read current doc content
        stmt = select(Document).where(
            Document.project_id == project_uuid,
            Document.doc_key == real_doc_key,
        )
        if spec_uuid:
            stmt = stmt.where(Document.spec_id == spec_uuid)
        else:
            stmt = stmt.where(Document.spec_id.is_(None))

        doc_obj = session.execute(stmt).scalar_one_or_none()
        current_content = doc_obj.content if doc_obj and doc_obj.content else ""
        original_content = current_content

    allowed_ids = set(question_ids) if question_ids is not None else None
    answers_map = answers or {}

    applied_changes_summary: list[str] = []
    updated_history: list[dict] = []
    applied_count = 0

    for item in history_raw:
        item_copy = dict(item)
        q_id = item_copy.get("question_id")
        should_apply = allowed_ids is None or q_id in allowed_ids

        if should_apply:
            user_choice = answers_map.get(q_id)
            if not user_choice:
                user_choice = item_copy.get("recommended_option") or item_copy.get("answer") or "Sí, aplicar cambio sugerido"

            item_copy["status"] = "answered"
            item_copy["user_answer"] = user_choice
            applied_count += 1

            q_text = item_copy.get("question", "")
            cat = item_copy.get("category", "General")
            applied_changes_summary.append(
                f"- [Decisión {cat}] Pregunta: {q_text} -> Decisión adoptada por el usuario: {user_choice}"
            )

        updated_history.append(item_copy)

    # ── CANONICAL LLM INLINE INTEGRATION ─────────────────────────────────────
    if applied_count > 0 and real_doc_key in ("specs", "design"):
        raise HTTPException(status_code=400, detail="clarify_remediation_unsupported_doc_key")

    if applied_count > 0 and current_content and real_doc_key not in ("specs", "design"):
        ctx = build_quality_gates_context(project_id, real_doc_key, spec_id)
        system_instruction = get_canonical_integration_prompt("clarify", real_doc_key)

        decisions_block = "\n".join(applied_changes_summary)
        user_integration_prompt = (
            f"Tienes el siguiente documento actual de la fase '{ctx.target_doc_label}':\n\n"
            f"```markdown\n{current_content}\n```\n\n"
            f"A continuación se detallan las aclaraciones y decisiones tomadas por el usuario:\n"
            f"{decisions_block}\n\n"
            "INTEGRA estos decisiones de manera precisa y orgánica en el cuerpo del documento. "
            "Devuelve únicamente el documento markdown completo resultante."
        )

        current_content = invoke_document_integration_llm(
            user_id=user_id,
            project_id=project_id,
            phase_or_document_key=ctx.doc_key,
            normalized_doc_key=real_doc_key,
            content_language=ctx.content_language,
            provider=provider,
            model_name=model_name,
            api_key=api_key,
            system_prompt=system_instruction,
            user_prompt=user_integration_prompt,
            telemetry_stage=f"Clarify-Integration:{real_doc_key}",
            agent_role="Aclarar (Integración)",
            current_content=current_content,
            failure_detail="clarify_integration_failed",
            resolve_model_fn=_resolve_model,
            wrap_model_for_language_fn=project_document_model,
            log_token_usage_fn=_log_chat_token_usage,
        )

    # ── PERSISTENCE VIA SQLALCHEMY ───────────────────────────────────────────
    with get_sync_session() as session:
        if applied_count > 0 and real_doc_key != "specs":
            save_integrated_document_if_unchanged(
                session,
                project_uuid=project_uuid,
                spec_uuid=spec_uuid,
                normalized_doc_key=real_doc_key,
                original_content=original_content,
                updated_content=current_content,
            )

        # Update session
        session_entity = session.scalar(
            select(ClarifySession).where(
                ClarifySession.id == session_uuid,
                ClarifySession.project_id == project_uuid,
                ClarifySession.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if session_entity and session_entity.spec_id == spec_uuid:
            session_entity.status = "completed"
            session_entity.history = updated_history
            session_entity.updated_at = datetime.now(UTC)
            session.flush()
            session_updated_at = str(session_entity.updated_at)
        else:
            session_updated_at = str(datetime.now(UTC))

    parsed_history = [ClarifyQuestion(**history_item) for history_item in updated_history]
    return ClarifySessionResponse(
        id=str(session_id),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        status="completed",
        questions_asked=len(parsed_history),
        max_questions=max(len(parsed_history), 1),
        coverage_map=session_coverage_map,
        current_question=None,
        questions=parsed_history,
        history=parsed_history,
        is_finished=True,
        updated_content=current_content,
        created_at=session_created_at,
        updated_at=session_updated_at,
    )
