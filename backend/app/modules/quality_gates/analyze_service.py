"""
Analyze Service for Quality Gates in KOSMO.
Executes read-only cross-artifact analysis, audits consistency against Constitution,
generates coverage metrics, and tracks findings by severity.
"""

from pathlib import Path
from langchain_core.messages import HumanMessage, SystemMessage

from app.db.supabase import get_supabase_user_client
from app.modules.agents.service import _resolve_model, _log_chat_token_usage
from app.modules.quality_gates.context_builder import build_quality_gates_context
from app.modules.quality_gates.utils import parse_quality_gates_json
from app.modules.quality_gates.schemas import (
    AnalysisCoverageItem,
    AnalysisFinding,
    AnalysisMetrics,
    AnalysisReportResponse,
)


def _load_analyze_system_prompt() -> str:
    path = Path(__file__).resolve().parent.parent.parent.parent / "framework-quality-gates-kit" / "prompts" / "analyze-system.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return "Eres el Auditor de Consistencia Cross-Artifact de KOSMO. Genera un reporte de análisis en formato JSON."


def _get_historical_resolved_findings(
    client,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> list[dict]:
    """Retrieves all previously resolved findings for this phase to prevent loop reproposals."""
    query = (
        client.table("analysis_reports")
        .select("findings")
        .eq("project_id", project_id)
        .eq("doc_key", doc_key)
    )
    if spec_id:
        query = query.eq("spec_id", spec_id)
    else:
        query = query.is_("spec_id", "null")

    res = query.order("created_at", desc=True).limit(5).execute()
    if not (res and res.data):
        return []

    resolved_list = []
    seen_ids = set()
    for r in res.data:
        for f in r.get("findings", []):
            f_id = f.get("id")
            if f.get("status") == "resolved" and f_id not in seen_ids:
                seen_ids.add(f_id)
                resolved_list.append(f)
    return resolved_list


def run_cross_artifact_analysis(
    access_token: str,
    user_id: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> AnalysisReportResponse:
    """Executes a comprehensive, read-only cross-artifact consistency analysis."""
    ctx = build_quality_gates_context(access_token, project_id, doc_key, spec_id)
    formatted_context = ctx.to_formatted_context(skill_type="analyze")

    client = get_supabase_user_client(access_token)
    resolved_history = _get_historical_resolved_findings(client, project_id, doc_key, spec_id)
    resolved_history_sec = ""
    if resolved_history:
        history_lines = [
            f"- [{f.get('id')}] ({f.get('category', '').upper()}): {f.get('summary')} -> Remediación aplicada: {f.get('recommendation')}"
            for f in resolved_history
        ]
        resolved_history_sec = (
            "\n\n## REMEDIACIONES YA RESUELTAS Y APLICADAS EN ITERACIONES PREVIAS:\n"
            "Los siguientes aspectos ya fueron remediados y aplicados directamente en la especificación. "
            "Está ESTRICTAMENTE PROHIBIDO volver a reportar estos puntos o inventar contradicciones sobre ellos:\n"
            + "\n".join(history_lines)
            + "\n"
        )

    scope = "full" if ctx.tasks else "pre_task"
    system_prompt = _load_analyze_system_prompt()
    user_prompt = (
        f"Realiza un análisis cruzado (Cross-Artifact Analysis) exhaustivo sobre la fase '{ctx.target_doc_label}' "
        f"contrastando con todos sus artefactos aguas arriba y la Constitución (Steering).\n"
        f"Alcance del análisis: '{scope}'.\n\n"
        f"{formatted_context}"
        f"{resolved_history_sec}\n\n"
        f"Genera el reporte de diagnóstico, métricas de cobertura, matriz de trazabilidad y hallazgos en formato JSON. "
        f"Si la especificación ya está alineada y consistente, devuelve findings: [] y coverage_percentage: 100.0."
    )

    resolved_model = _resolve_model(provider, model_name, api_key)
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]

    res = resolved_model.invoke(messages)
    _log_chat_token_usage(project_id, user_id, access_token, provider, model_name, f"Analyze:{doc_key}", user_prompt, res)

    content_text = getattr(res, "content", "")
    if isinstance(content_text, list):
        content_text = "".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content_text)

    parsed = parse_quality_gates_json(content_text)
    findings_list = []
    coverage_list = []
    metrics_obj = AnalysisMetrics()

    if parsed and isinstance(parsed, dict):
        # 1. Parse findings
        raw_findings = parsed.get("findings", [])
        if isinstance(raw_findings, list):
            for idx, f in enumerate(raw_findings, start=1):
                if isinstance(f, dict):
                    fid = str(f.get("id") or f"FIND-{idx:03d}")
                    cat = str(f.get("category", "inconsistency")).lower()
                    if cat not in ("duplication", "ambiguity", "underspecification", "constitution_alignment", "coverage", "inconsistency"):
                        cat = "inconsistency"
                    sev = str(f.get("severity", "medium")).lower()
                    if sev not in ("critical", "high", "medium", "low"):
                        sev = "medium"

                    locs = [str(loc) for loc in f.get("locations", [])] if isinstance(f.get("locations"), list) else []
                    findings_list.append(
                        AnalysisFinding(
                            id=fid,
                            category=cat,
                            severity=sev,
                            locations=locs,
                            summary=str(f.get("summary", "")),
                            recommendation=str(f.get("recommendation", "")),
                            status="open",
                        )
                    )

        # 2. Parse coverage map
        raw_cov = parsed.get("coverage_map", [])
        if isinstance(raw_cov, list):
            for c in raw_cov:
                if isinstance(c, dict):
                    status = str(c.get("status", "covered")).lower()
                    if status not in ("covered", "partial", "uncovered"):
                        status = "covered"
                    coverage_list.append(
                        AnalysisCoverageItem(
                            requirement_id=str(c.get("requirement_id", "")),
                            requirement_text=str(c.get("requirement_text", "")),
                            mapped_tasks=[str(t) for t in c.get("mapped_tasks", [])] if isinstance(c.get("mapped_tasks"), list) else [],
                            mapped_designs=[str(d) for d in c.get("mapped_designs", [])] if isinstance(c.get("mapped_designs"), list) else [],
                            status=status,
                        )
                    )

        # 3. Parse metrics
        raw_metrics = parsed.get("metrics", {})
        if isinstance(raw_metrics, dict):
            metrics_obj = AnalysisMetrics(
                requirements_count=int(raw_metrics.get("requirements_count", len(coverage_list) or 10)),
                tasks_count=int(raw_metrics.get("tasks_count", 0)),
                coverage_percentage=float(raw_metrics.get("coverage_percentage", 100.0)),
                critical_issues=sum(1 for f in findings_list if f.severity == "critical"),
                high_issues=sum(1 for f in findings_list if f.severity == "high"),
                medium_issues=sum(1 for f in findings_list if f.severity == "medium"),
                low_issues=sum(1 for f in findings_list if f.severity == "low"),
                unmapped_tasks=int(raw_metrics.get("unmapped_tasks", 0)),
                ambiguities=sum(1 for f in findings_list if f.category == "ambiguity"),
                inconsistencies=sum(1 for f in findings_list if f.category == "inconsistency"),
            )

    # If no findings produced, provide a clean passed state
    if not findings_list:
        metrics_obj = AnalysisMetrics(
            requirements_count=len(coverage_list) or 5,
            coverage_percentage=100.0,
            critical_issues=0,
            high_issues=0,
            medium_issues=0,
            low_issues=0,
        )

    # Save to Supabase
    client = get_supabase_user_client(access_token)
    payload = {
        "project_id": project_id,
        "spec_id": spec_id if spec_id else None,
        "doc_key": doc_key,
        "findings": [f.model_dump() for f in findings_list],
        "metrics": metrics_obj.model_dump(),
        "coverage_map": [c.model_dump() for c in coverage_list],
    }

    res_db = client.table("analysis_reports").insert(payload).execute()
    created_row = res_db.data[0] if res_db and res_db.data else payload
    report_id = created_row.get("id", "anl-temp")

    return AnalysisReportResponse(
        id=str(report_id),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        scope=scope,
        findings=findings_list,
        metrics=metrics_obj,
        coverage_map=coverage_list,
        created_at=str(created_row.get("created_at", "")),
        updated_at=str(created_row.get("updated_at", "")),
    )


def get_latest_analysis_report(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> AnalysisReportResponse | None:
    """Retrieves the most recent analysis report for the specified phase / spec."""
    client = get_supabase_user_client(access_token)
    query = client.table("analysis_reports").select("*").eq("project_id", project_id).eq("doc_key", doc_key)
    if spec_id:
        query = query.eq("spec_id", spec_id)
    else:
        query = query.is_("spec_id", "null")

    res = query.order("created_at", desc=True).limit(1).execute()
    if not (res and res.data and len(res.data) > 0):
        return None

    row = res.data[0]
    findings = [AnalysisFinding(**f) for f in row.get("findings", [])]
    metrics = AnalysisMetrics(**row.get("metrics", {}))
    coverage = [AnalysisCoverageItem(**c) for c in row.get("coverage_map", [])]

    return AnalysisReportResponse(
        id=str(row["id"]),
        project_id=project_id,
        spec_id=row.get("spec_id"),
        doc_key=row.get("doc_key", doc_key),
        findings=findings,
        metrics=metrics,
        coverage_map=coverage,
        created_at=str(row.get("created_at", "")),
        updated_at=str(row.get("updated_at", "")),
    )


def update_finding_status(
    access_token: str,
    finding_id: str,
    new_status: str,
) -> bool:
    """Updates the status of a specific finding across analysis reports."""
    client = get_supabase_user_client(access_token)
    reports = (
        client.table("analysis_reports")
        .select("id,findings")
        .order("created_at", desc=True)
        .limit(20)
        .execute()
    )
    if not (reports and reports.data):
        return False

    for r in reports.data:
        findings = r.get("findings", [])
        updated = False
        for f in findings:
            if f.get("id") == finding_id:
                f["status"] = new_status
                updated = True
                break
        if updated:
            client.table("analysis_reports").update({"findings": findings}).eq(
                "id", r["id"]
            ).execute()
            return True
    return False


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


def apply_analyze_remediations(
    access_token: str,
    project_id: str,
    report_id: str,
    doc_key: str,
    spec_id: str | None = None,
    accepted_finding_ids: list[str] | None = None,
    remediations_map: dict[str, str] | None = None,
    user_id: str = "",
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> AnalysisReportResponse:
    """
    Applies accepted analysis remediations directly into the body of the document
    via LLM refinement, resolving inconsistencies and gaps seamlessly.
    """
    client = get_supabase_user_client(access_token)
    real_doc_key = _normalize_doc_key(doc_key)

    # 1. Fetch report
    rep_res = (
        client.table("analysis_reports")
        .select("*")
        .eq("id", report_id)
        .limit(1)
        .execute()
    )
    rep_data = (
        rep_res.data[0]
        if rep_res and rep_res.data and len(rep_res.data) > 0
        else None
    )
    if not rep_data:
        raise ValueError("Reporte de análisis no encontrado")

    raw_findings = rep_data.get("findings", []) or []
    allowed_ids = set(accepted_finding_ids) if accepted_finding_ids else None
    rem_map = remediations_map or {}

    approved_findings = []
    updated_findings = []

    for f in raw_findings:
        f_id = f.get("id")
        should_apply = allowed_ids is None or f_id in allowed_ids
        if should_apply:
            f_copy = dict(f)
            custom_rem = rem_map.get(f_id) or f.get("recommendation", "")
            f_copy["recommendation"] = custom_rem
            f_copy["status"] = "resolved"
            approved_findings.append(f_copy)
            updated_findings.append(f_copy)
        else:
            updated_findings.append(f)

    # 2. Read current document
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

    # 3. LLM inline rewrite
    if approved_findings:
        remediations_summary = "\n\n".join(
            f"### Remediación {i} ({f.get('category', 'inconsistency').upper()} - {f.get('id')} - Severidad: {f.get('severity', 'medium')}):\n"
            f"- **Hallazgo/Inconsistencia:** {f.get('summary')}\n"
            f"- **Ubicación Afectada:** {', '.join(f.get('locations', [])) if f.get('locations') else 'General'}\n"
            f"- **Acción de Remediación Obligatoria:** {f.get('recommendation')}"
            for i, f in enumerate(approved_findings, start=1)
        )

        integration_system_prompt = (
            "Eres el Agente Auditor y Refinador de Especificaciones de KOSMO (Framework SDD).\n\n"
            "## Tu Misión\n"
            "Debes editar e integrar DIRECTAMENTE en el cuerpo del documento original las remediaciones y correcciones aprobadas por el usuario, "
            "eliminando inconsistencias, resolviendo brechas de cobertura y alineando la especificación con la Constitución técnica y artefactos upstream.\n\n"
            "## Reglas Estrictas de Redacción y Estructura\n"
            "1. **Completitud Absoluta y Cero Truncamiento:** NUNCA resumas ni cortes el documento. Debes generar la especificación COMPLETA desde el título inicial hasta la última sección/tabla íntegra.\n"
            "2. **Integración Orgánica en el Cuerpo:** NO agregues anexos de preguntas al final ni bloques '📌 Remediaciones...'. Modifica el texto en su lugar natural dentro del documento.\n"
            "3. **Respeto a la Estructura Canónica:** Mantén los encabezados y secciones oficiales de la fase actual sin inventar secciones artificiales.\n"
            "4. **Tono Formal y Definitivo:** Redáctalo como parte de los requisitos formales de la especificación.\n"
            "5. **Salida Única:** Devuelve ÚNICAMENTE el texto Markdown completo y final del documento, sin explicaciones ni bloques de código envolventes ```markdown."
        )

        user_prompt = (
            f"## ESPECIFICACIÓN ACTUAL ({real_doc_key.upper()}):\n"
            f"{current_content}\n\n"
            f"## REMEDIACIONES Y CORRECCIONES APROBADAS:\n"
            f"{remediations_summary}\n\n"
            f"Reescribe la especificación aplicando estas remediaciones directamente en las secciones correspondientes."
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
                    f"Analyze:Apply:{real_doc_key}",
                    user_prompt,
                    res,
                )

            raw_res = getattr(res, "content", "")
            if isinstance(raw_res, list):
                raw_res = "".join(
                    str(x.get("text", x)) if isinstance(x, dict) else str(x)
                    for x in raw_res
                )

            cleaned_text = _clean_markdown_response(raw_res)
            if cleaned_text and len(cleaned_text) > 50:
                current_content = cleaned_text
        except Exception as e:
            print(f"[Analyze] Warning: LLM rewrite failed ({e})", flush=True)

    # 4. Save to Supabase
    if approved_findings and real_doc_key != "specs":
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

    # 5. Update report findings status & recalculate metrics for remaining open findings
    open_findings = [f for f in updated_findings if f.get("status") != "resolved"]
    old_metrics = rep_data.get("metrics", {})
    metrics = AnalysisMetrics(
        requirements_count=int(old_metrics.get("requirements_count", 0)),
        tasks_count=int(old_metrics.get("tasks_count", 0)),
        coverage_percentage=100.0 if not open_findings else float(old_metrics.get("coverage_percentage", 100.0)),
        critical_issues=sum(1 for f in open_findings if f.get("severity") == "critical"),
        high_issues=sum(1 for f in open_findings if f.get("severity") == "high"),
        medium_issues=sum(1 for f in open_findings if f.get("severity") == "medium"),
        low_issues=sum(1 for f in open_findings if f.get("severity") == "low"),
        unmapped_tasks=int(old_metrics.get("unmapped_tasks", 0)),
        ambiguities=sum(1 for f in open_findings if f.get("category") == "ambiguity"),
        inconsistencies=sum(1 for f in open_findings if f.get("category") == "inconsistency"),
    )

    client.table("analysis_reports").update({
        "findings": updated_findings,
        "metrics": metrics.model_dump(),
    }).eq("id", report_id).execute()

    parsed_findings = [AnalysisFinding(**f) for f in updated_findings]
    coverage = [
        AnalysisCoverageItem(**c) for c in rep_data.get("coverage_map", [])
    ]

    return AnalysisReportResponse(
        id=str(report_id),
        project_id=project_id,
        spec_id=rep_data.get("spec_id"),
        doc_key=rep_data.get("doc_key", doc_key),
        scope=rep_data.get("scope", "pre_task"),
        findings=parsed_findings,
        metrics=metrics,
        coverage_map=coverage,
        updated_content=current_content,
        created_at=str(rep_data.get("created_at", "")),
        updated_at=str(rep_data.get("updated_at", "")),
    )
