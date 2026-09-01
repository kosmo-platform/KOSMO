"""
Checklist Service for Quality Gates in KOSMO.
Generates, persists, and updates reviewer-owned quality checklists per phase.
"""

import contextlib
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage

from app.db.supabase import get_supabase_user_client
from app.modules.agents.service import _log_chat_token_usage, _resolve_model
from app.modules.quality_gates.context_builder import build_quality_gates_context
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
        f"Checklist:{doc_key}",
        user_prompt,
        res,
        agent_role="Checklist (Evaluación)",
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

    # Save to Supabase
    client = get_supabase_user_client(access_token)
    payload = {
        "project_id": project_id,
        "spec_id": spec_id if spec_id else None,
        "doc_key": doc_key,
        "focus": focus,
        "items": [it.model_dump() for it in items_data],
    }

    res_db = client.table("checklists").insert(payload).execute()
    created_row = res_db.data[0] if res_db and res_db.data else payload
    checklist_id = created_row.get("id", "chk-temp")

    satisfied_count = sum(1 for it in items_data if it.status == "satisfied")

    return ChecklistResponse(
        id=str(checklist_id),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        focus=focus,
        items=items_data,
        total_items=len(items_data),
        satisfied_items=satisfied_count,
        created_at=str(created_row.get("created_at", "")),
        updated_at=str(created_row.get("updated_at", "")),
    )


def get_latest_checklist(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> ChecklistResponse | None:
    """Retrieves the most recent checklist for the specified phase / spec."""
    client = get_supabase_user_client(access_token)
    query = client.table("checklists").select("*").eq("project_id", project_id).eq("doc_key", doc_key)
    query = query.eq("spec_id", spec_id) if spec_id else query.is_("spec_id", "null")

    res = query.order("updated_at", desc=True).limit(1).execute()
    if not (res and res.data and len(res.data) > 0):
        return None

    row = res.data[0]
    raw_items = row.get("items", [])
    items = []
    if isinstance(raw_items, list):
        for raw in raw_items:
            with contextlib.suppress(Exception):
                items.append(ChecklistItem(**raw))

    satisfied_count = sum(1 for it in items if it.status == "satisfied")

    return ChecklistResponse(
        id=str(row["id"]),
        project_id=project_id,
        spec_id=row.get("spec_id"),
        doc_key=row.get("doc_key", doc_key),
        focus=row.get("focus", "general"),
        items=items,
        total_items=len(items),
        satisfied_items=satisfied_count,
        created_at=str(row.get("created_at", "")),
        updated_at=str(row.get("updated_at", "")),
    )


def update_checklist_items(
    access_token: str,
    checklist_id: str,
    items: list[ChecklistItem],
) -> ChecklistResponse | None:
    """Updates the status and reviewer notes of items in an existing checklist."""
    client = get_supabase_user_client(access_token)
    payload = {
        "items": [it.model_dump() for it in items],
    }
    res = client.table("checklists").update(payload).eq("id", checklist_id).execute()
    if not (res and res.data and len(res.data) > 0):
        return None

    row = res.data[0]
    satisfied_count = sum(1 for it in items if it.status == "satisfied")

    return ChecklistResponse(
        id=str(row["id"]),
        project_id=str(row["project_id"]),
        spec_id=row.get("spec_id"),
        doc_key=str(row.get("doc_key", "")),
        focus=str(row.get("focus", "general")),
        items=items,
        total_items=len(items),
        satisfied_items=satisfied_count,
        created_at=str(row.get("created_at", "")),
        updated_at=str(row.get("updated_at", "")),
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
    client = get_supabase_user_client(access_token)
    real_doc_key = "brief" if doc_key == "discovery" else doc_key

    # 1. Fetch current checklist
    chk_res = client.table("checklists").select("*").eq("id", checklist_id).execute()
    if not chk_res or not chk_res.data:
        raise ValueError(f"Checklist with ID {checklist_id} not found.")

    chk_row = chk_res.data[0]
    raw_items = chk_row.get("items", []) or []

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
            id=str(chk_row["id"]),
            project_id=project_id,
            spec_id=spec_id,
            doc_key=real_doc_key,
            focus=str(chk_row.get("focus", "general")),
            items=updated_items,
            total_items=len(updated_items),
            satisfied_items=sum(1 for x in updated_items if x.status == "satisfied"),
            created_at=str(chk_row.get("created_at", "")),
            updated_at=str(chk_row.get("updated_at", "")),
        )

    # 2. Read current document content
    query = (
        client.table("documents")
        .select("id,content")
        .eq("project_id", project_id)
        .eq("doc_key", real_doc_key)
    )
    query = query.eq("spec_id", spec_id) if spec_id else query.is_("spec_id", "null")
    doc_res = query.order("created_at", desc=True).limit(1).execute()

    existing_doc = doc_res.data[0] if doc_res and doc_res.data else None
    current_content = existing_doc.get("content", "") if existing_doc else ""

    # 3. Single LLM batch rewrite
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
            f"Checklist:Remediate:{real_doc_key}",
            user_prompt,
            res,
            agent_role="Checklist (Remediación)",
        )

    raw_res = getattr(res, "content", "")
    if isinstance(raw_res, list):
        raw_res = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in raw_res)

    updated_content = clean_integrated_document(raw_res, real_doc_key, current_content)

    # 4. Save updated document to Supabase
    if updated_content and len(updated_content) > 50:
        if existing_doc and "id" in existing_doc:
            client.table("documents").update({
                "content": updated_content,
                "generated": True,
            }).eq("id", existing_doc["id"]).execute()
        else:
            new_doc_payload = {
                "project_id": project_id,
                "doc_key": real_doc_key,
                "content": updated_content,
                "generated": True,
            }
            if spec_id:
                new_doc_payload["spec_id"] = spec_id
            client.table("documents").insert(new_doc_payload).execute()

    # 5. Update checklist items status in DB
    client.table("checklists").update({
        "items": [it.model_dump() for it in updated_items],
    }).eq("id", checklist_id).execute()

    satisfied_count = sum(1 for it in updated_items if it.status == "satisfied")

    return ChecklistResponse(
        id=str(chk_row["id"]),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=real_doc_key,
        focus=str(chk_row.get("focus", "general")),
        items=updated_items,
        total_items=len(updated_items),
        satisfied_items=satisfied_count,
        created_at=str(chk_row.get("created_at", "")),
        updated_at=str(chk_row.get("updated_at", "")),
        updated_content=updated_content if updated_content and len(updated_content) > 50 else None,
    )
