"""
Clarify Service — Resolves specification ambiguities through interactive Q&A
and applies refined decisions directly into Supabase documents.
"""

from pathlib import Path
from langchain_core.messages import HumanMessage, SystemMessage

from app.db.supabase import get_supabase_user_client
from app.modules.agents.service import _resolve_model, _log_chat_token_usage
from app.modules.quality_gates.context_builder import build_quality_gates_context
from app.modules.quality_gates.utils import parse_quality_gates_json
from app.modules.quality_gates.schemas import (
    ClarifyOption,
    ClarifyProposedChange,
    ClarifyQuestion,
    ClarifySessionResponse,
)


def _load_clarify_system_prompt() -> str:
    path = (
        Path(__file__).resolve().parent.parent.parent.parent
        / "framework-quality-gates-kit"
        / "prompts"
        / "clarify-system.md"
    )
    if path.exists():
        return path.read_text(encoding="utf-8")
    return "Eres el Agente Clarificador de KOSMO. Formula preguntas para resolver ambigüedades en formato JSON."


def _normalize_doc_key(doc_key: str) -> str:
    if doc_key == "discovery":
        return "brief"
    return doc_key


def _clean_markdown_response(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```markdown"):
        cleaned = cleaned[len("```markdown") :].strip()
    elif cleaned.startswith("```md"):
        cleaned = cleaned[len("```md") :].strip()
    elif cleaned.startswith("```"):
        cleaned = cleaned[len("```") :].strip()
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3].strip()
    return cleaned


def handle_clarify_turn(
    access_token: str,
    user_id: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    answer: str | None = None,
    skip: bool = False,
    finish_early: bool = False,
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> ClarifySessionResponse:
    """
    Starts or retrieves an active clarification session.
    Generates all clarification questions in a SINGLE LLM invocation so the user
    can answer/omit/navigate instantly with zero latency.
    """
    client = get_supabase_user_client(access_token)
    real_doc_key = _normalize_doc_key(doc_key)

    # 1. Fetch or initialize active session
    q_session = (
        client.table("clarify_sessions")
        .select("*")
        .eq("project_id", project_id)
        .in_("doc_key", [doc_key, real_doc_key])
    )
    if spec_id:
        q_session = q_session.eq("spec_id", spec_id)
    else:
        q_session = q_session.is_("spec_id", "null")

    session_res = (
        q_session.eq("status", "active")
        .order("updated_at", desc=True)
        .limit(1)
        .execute()
    )

    session_row = (
        session_res.data[0]
        if session_res and session_res.data and len(session_res.data) > 0
        else None
    )

    if not session_row:
        # Create new active session
        init_payload = {
            "project_id": project_id,
            "spec_id": spec_id if spec_id else None,
            "doc_key": real_doc_key,
            "status": "active",
            "questions_asked": 0,
            "max_questions": 5,
            "coverage_map": {},
            "history": [],
            "current_question": None,
        }
        create_res = client.table("clarify_sessions").insert(init_payload).execute()
        session_row = (
            create_res.data[0] if create_res and create_res.data else init_payload
        )
        session_id = session_row.get("id", "clar-temp")
    else:
        session_id = session_row["id"]

    history_data = session_row.get("history", []) or []
    coverage_map = session_row.get("coverage_map", {}) or {}

    # If questions have already been generated in this session, return them immediately (0ms latency!)
    if history_data and len(history_data) > 0:
        parsed_history = [ClarifyQuestion(**h) for h in history_data]
        return ClarifySessionResponse(
            id=str(session_id),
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
            created_at=str(session_row.get("created_at", "")),
            updated_at=str(session_row.get("updated_at", "")),
        )

    # 2. Generate all clarification questions in a single LLM call
    ctx = build_quality_gates_context(access_token, project_id, real_doc_key, spec_id)
    formatted_context = ctx.to_formatted_context(skill_type="clarify")

    # Fetch previously answered questions from past sessions in this project and doc_key
    past_sessions_res = (
        client.table("clarify_sessions")
        .select("history")
        .eq("project_id", project_id)
        .in_("doc_key", [doc_key, real_doc_key])
        .order("updated_at", desc=True)
        .limit(5)
        .execute()
    )
    previously_resolved = []
    if past_sessions_res and past_sessions_res.data:
        for ps in past_sessions_res.data:
            for h in ps.get("history", []) or []:
                if h.get("status") == "answered" and h.get("user_answer"):
                    q_text = h.get("question", "")
                    ans_text = h.get("user_answer", "")
                    cat = h.get("category", "General")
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

    system_prompt = _load_clarify_system_prompt()
    user_prompt = (
        f"Analiza en profundidad la especificación '{ctx.target_doc_label}' para identificar entre 1 y 5 decisiones "
        f"de diseño, arquitectura, modelo de datos o reglas de negocio de alto nivel que requieran aclaración inmediata.\n\n"
        f"{past_decisions_block}"
        f"{formatted_context}\n\n"
        f"Devuelve un objeto JSON con el arreglo 'questions' conteniendo todas las preguntas necesarias con sus alternativas y recomendación, "
        f"o 'questions': [] si el documento ya está claro y resuelto."
    )

    resolved_model = _resolve_model(provider, model_name, api_key)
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
        f"Clarify:{real_doc_key}",
        user_prompt,
        res,
    )

    content_text = getattr(res, "content", "")
    if isinstance(content_text, list):
        content_text = "".join(
            str(x.get("text", x)) if isinstance(x, dict) else str(x)
            for x in content_text
        )

    parsed = parse_quality_gates_json(content_text)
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
                    for o in q_dict.get("options", []):
                        if isinstance(o, dict):
                            opts.append(
                                ClarifyOption(
                                    id=str(o.get("id", "A")),
                                    label=str(o.get("label", "")),
                                    description=str(o.get("description", "")),
                                )
                            )

                    prop_change = None
                    raw_change = q_dict.get("proposed_change")
                    if raw_change and isinstance(raw_change, dict):
                        prop_change = ClarifyProposedChange(
                            doc_key=raw_change.get("doc_key", real_doc_key),
                            spec_id=raw_change.get("spec_id", spec_id),
                            section=raw_change.get("section", "Especificación"),
                            original_text=raw_change.get("original_text", ""),
                            proposed_text=raw_change.get("proposed_text", ""),
                            summary=raw_change.get("summary", ""),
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

    # 3. Save questions into session row in Supabase
    saved_history = [q.model_dump() for q in generated_questions]
    client.table("clarify_sessions").update({
        "status": "completed" if len(generated_questions) == 0 else "active",
        "questions_asked": 0,
        "max_questions": max(len(generated_questions), 1),
        "history": saved_history,
        "current_question": generated_questions[0].model_dump()
        if generated_questions
        else None,
        "coverage_map": coverage_map,
    }).eq("id", session_id).execute()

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
        created_at=str(session_row.get("created_at", "")),
        updated_at=str(session_row.get("updated_at", "")),
    )


def reset_clarify_session(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> bool:
    """Cancels any active or completed clarification session so a new one can be started."""
    client = get_supabase_user_client(access_token)
    real_doc_key = _normalize_doc_key(doc_key)
    query = (
        client.table("clarify_sessions")
        .update({"status": "cancelled"})
        .eq("project_id", project_id)
        .in_("doc_key", [doc_key, real_doc_key])
    )
    if spec_id:
        query = query.eq("spec_id", spec_id)
    else:
        query = query.is_("spec_id", "null")
    query.in_("status", ["active", "completed"]).execute()
    return True


def apply_clarify_batch_proposals(
    access_token: str,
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
    client = get_supabase_user_client(access_token)
    real_doc_key = _normalize_doc_key(doc_key)

    session_res = (
        client.table("clarify_sessions")
        .select("*")
        .eq("id", session_id)
        .limit(1)
        .execute()
    )
    session_data = (
        session_res.data[0]
        if session_res and session_res.data and len(session_res.data) > 0
        else None
    )
    if not session_data:
        raise ValueError("Sesión de Clarify no encontrada")

    history_raw = session_data.get("history", []) or []

    # Read current doc content
    query = (
        client.table("documents")
        .select("id,content")
        .eq("project_id", project_id)
        .eq("doc_key", real_doc_key)
    )
    if spec_id:
        query = query.eq("spec_id", spec_id)
    else:
        query = query.is_("spec_id", "null")

    doc_res = query.order("created_at", desc=True).limit(1).execute()
    existing_doc = (
        doc_res.data[0]
        if doc_res and doc_res.data and len(doc_res.data) > 0
        else None
    )
    current_content = existing_doc.get("content", "") if existing_doc else ""

    allowed_ids = set(question_ids) if question_ids else None
    answers_map = answers or {}

    updated_history = []
    applied_count = 0
    approved_decisions_list = []

    for h in history_raw:
        try:
            q_obj = ClarifyQuestion(**h)
            q_id = q_obj.question_id

            if q_id in answers_map and answers_map[q_id]:
                q_obj.user_answer = answers_map[q_id]
                q_obj.status = "answered"

            should_apply = (
                allowed_ids is None or q_id in allowed_ids
            ) and q_obj.status == "answered"

            if should_apply:
                ans_text = q_obj.user_answer or "Aclaración aprobada"
                cat = q_obj.category or "General"
                approved_decisions_list.append({
                    "id": q_id,
                    "category": cat,
                    "question": q_obj.question,
                    "answer": ans_text,
                    "why_it_matters": q_obj.why_it_matters,
                })
                q_obj.change_applied = True
                applied_count += 1

            updated_history.append(q_obj.model_dump())
        except Exception:
            updated_history.append(h)

    # ── INTELLIGENT INLINE REWRITE VIA LLM ──────────────────────────────────
    if applied_count > 0 and approved_decisions_list:
        decisions_summary_text = "\n\n".join(
            f"### Decisión {i} ({d['category']} - {d['id']}):\n"
            f"- **Pregunta o Dilema:** {d['question']}\n"
            f"- **Resolución Acordada por el Usuario:** {d['answer']}\n"
            f"- **Justificación y Motivo:** {d['why_it_matters']}"
            for i, d in enumerate(approved_decisions_list, start=1)
        )

        integration_system_prompt = (
            "Eres el Agente Editor y Refinador de Especificaciones de KOSMO (Framework SDD).\n\n"
            "## Tu Misión\n"
            "Debes editar e integrar DIRECTAMENTE en el cuerpo del documento original las decisiones tomadas por el usuario, "
            "eliminando ambigüedades y actualizando las secciones pertinentes existentes (Alcance, Modelo de Dominio, Reglas de Negocio, Capacidades Clave, Restricciones, etc.).\n\n"
            "## Reglas Estrictas de Redacción y Estructura\n"
            "1. **Completitud Absoluta y Cero Truncamiento:** NUNCA resumas ni cortes el documento. Debes generar la especificación COMPLETA desde el título inicial hasta la última sección. Si el documento contiene una 'Matriz de Dependencias y Orden de Ejecución' o tablas comparativas, debes incluir TODAS las filas de todos los módulos definidos (1 a N) con formato Markdown válido (| Columna 1 | Columna 2 | ...).\n"
            "2. **Respeto a la Estructura Canónica (NO inventes Secciones Extras):** Integra las decisiones exclusivamente dentro de las secciones ya existentes del documento:\n"
            "   - En **Roadmap**, las decisiones transversales de seguridad/autenticación/arquitectura se integran en '1. Visión y Estrategia de Arquitectura' o en el 'Módulo 1 (core_foundation)'. Las reglas de negocio o cupos van dentro del módulo específico en '2. Módulos (Specs)'. NO crees secciones numeradas artificiales como '4. Requisitos Transversales' al final.\n"
            "   - En **Discovery (Brief)**, ubica las decisiones en Capacidades Clave, Alcance, Supuestos o Restricciones.\n"
            "   - En **Requirements**, ubica las decisiones dentro de los Requisitos Funcionales con criterios de aceptación o Casos Borde.\n"
            "3. **Tono Formal y Definitivo:** NO escribas 'el usuario decidió que...', 'según la reunión...', ni 'aclaración acordada:'. Redáctalo como parte de los requisitos formales de la especificación.\n"
            "4. **Salida Única:** Devuelve ÚNICAMENTE el texto Markdown completo y final del documento, sin explicaciones ni bloques de código envolventes ```markdown."
        )

        user_prompt = (
            f"## ESPECIFICACIÓN ACTUAL ({real_doc_key.upper()}):\n"
            f"{current_content}\n\n"
            f"## DECISIONES TOMADAS QUE DEBES INTEGRAR EN EL CUERPO DEL TEXTO:\n"
            f"{decisions_summary_text}\n\n"
            f"Reescribe la especificación integrando estas decisiones directamente en sus secciones correspondientes."
        )

        try:
            resolved_model = _resolve_model(provider, model_name, api_key)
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
                    f"Clarify:Apply:{real_doc_key}",
                    user_prompt,
                    res,
                )

            raw_res = getattr(res, "content", "")
            if isinstance(raw_res, list):
                raw_res = "".join(
                    str(x.get("text", x)) if isinstance(x, dict) else str(x)
                    for x in raw_res
                )

            cleaned_refined_text = _clean_markdown_response(raw_res)
            if cleaned_refined_text and len(cleaned_refined_text) > 50:
                current_content = cleaned_refined_text
        except Exception as e:
            print(
                f"[Clarify] Warning: LLM inline integration failed ({e}), falling back to structured update",
                flush=True,
            )

    # ── PERSISTENCE IN SUPABASE ──────────────────────────────────────────────
    if applied_count > 0 and real_doc_key != "specs":
        if existing_doc and existing_doc.get("id"):
            client.table("documents").update({
                "content": current_content,
                "generated": True,
            }).eq("id", existing_doc["id"]).execute()
        else:
            client.table("documents").insert({
                "project_id": project_id,
                "spec_id": spec_id if spec_id else None,
                "doc_key": real_doc_key,
                "content": current_content,
                "generated": True,
            }).execute()

    # Update session in Supabase
    client.table("clarify_sessions").update({
        "status": "completed",
        "history": updated_history,
    }).eq("id", session_id).execute()

    parsed_history = [ClarifyQuestion(**h) for h in updated_history]
    return ClarifySessionResponse(
        id=str(session_id),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        status="completed",
        questions_asked=len(parsed_history),
        max_questions=max(len(parsed_history), 1),
        coverage_map=session_data.get("coverage_map", {}),
        current_question=None,
        questions=parsed_history,
        history=parsed_history,
        is_finished=True,
        updated_content=current_content,
        created_at=str(session_data.get("created_at", "")),
        updated_at=str(session_data.get("updated_at", "")),
    )
