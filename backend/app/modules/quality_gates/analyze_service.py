"""
Analyze Service for Quality Gates in KOSMO.
Executes read-only cross-artifact analysis, audits consistency against Constitution,
generates coverage metrics, and tracks findings by severity.
"""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import desc, select

from app.db.session import get_sync_session
from app.modules.agents.common.content_sanitizers import extract_response_text
from app.modules.agents.common.document_language import project_document_model
from app.modules.agents.service import _log_chat_token_usage, _resolve_model
from app.modules.projects.models import Document
from app.modules.quality_gates.context_builder import build_quality_gates_context
from app.modules.quality_gates.models import AnalysisReport
from app.modules.quality_gates.prompts import get_analyze_system_prompt
from app.modules.quality_gates.schemas import (
    AnalysisCoverageItem,
    AnalysisFinding,
    AnalysisMetrics,
    AnalysisReportResponse,
)
from app.modules.quality_gates.utils import (
    clean_integrated_document,
    get_canonical_integration_prompt,
    normalize_qg_doc_key,
    parse_quality_gates_json,
)


def _load_analyze_system_prompt(language: str = "es") -> str:
    return get_analyze_system_prompt(language)


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 100.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


ACTIVE_FINDING_STATUSES = frozenset({"open", "acknowledged"})


def _recalculate_analysis_metrics(
    findings: list[dict[str, Any]],
    previous_metrics: dict[str, Any] | None = None,
) -> AnalysisMetrics:
    """Recalculates report metrics using active (open or acknowledged) findings."""
    prev = previous_metrics or {}
    active_findings = [
        finding
        for finding in findings
        if finding.get("status", "open") in ACTIVE_FINDING_STATUSES
    ]
    return AnalysisMetrics(
        requirements_count=_safe_int(prev.get("requirements_count"), 0),
        tasks_count=_safe_int(prev.get("tasks_count"), 0),
        coverage_percentage=(
            100.0 if not active_findings else _safe_float(prev.get("coverage_percentage"), 100.0)
        ),
        critical_issues=sum(1 for f in active_findings if f.get("severity") == "critical"),
        high_issues=sum(1 for f in active_findings if f.get("severity") == "high"),
        medium_issues=sum(1 for f in active_findings if f.get("severity") == "medium"),
        low_issues=sum(1 for f in active_findings if f.get("severity") == "low"),
        unmapped_tasks=_safe_int(prev.get("unmapped_tasks"), 0),
        ambiguities=sum(1 for f in active_findings if f.get("category") == "ambiguity"),
        inconsistencies=sum(1 for f in active_findings if f.get("category") == "inconsistency"),
    )


def _count_markdown_tasks(tasks_markdown: str | None) -> int:
    if not tasks_markdown or not isinstance(tasks_markdown, str):
        return 0
    checkbox_hits = re.findall(r"^\s*[-*]\s*\[[ xX]\]", tasks_markdown, flags=re.MULTILINE)
    if checkbox_hits:
        return len(checkbox_hits)
    id_hits = re.findall(r"\b(?:T-\d+|TASK-\d+)\b", tasks_markdown)
    if id_hits:
        return len(set(id_hits))
    bullet_hits = re.findall(r"^\s*(?:[-*]|\d+\.)\s+\S", tasks_markdown, flags=re.MULTILINE)
    return len(bullet_hits)


def _get_historical_resolved_findings(
    client_or_project: Any,
    project_id_or_doc_key: str,
    doc_key_or_spec_id: str | None = None,
    spec_id: str | None = None,
) -> list[dict]:
    """Retrieves all previously resolved findings for this phase to prevent loop reproposals."""
    # Support both signatures: (project_id, doc_key, spec_id) and (client, project_id, doc_key, spec_id)
    if isinstance(client_or_project, str):
        p_id = client_or_project
        d_key = project_id_or_doc_key
        s_id = doc_key_or_spec_id
    else:
        p_id = project_id_or_doc_key
        d_key = str(doc_key_or_spec_id)
        s_id = spec_id

    p_uuid = uuid.UUID(p_id)
    s_uuid = uuid.UUID(s_id) if s_id else None
    real_d_key = normalize_qg_doc_key(d_key)

    with get_sync_session() as session:
        stmt = (
            select(AnalysisReport.findings)
            .where(
                AnalysisReport.project_id == p_uuid,
                AnalysisReport.doc_key.in_([d_key, real_d_key]),
            )
        )
        if s_uuid:
            stmt = stmt.where(AnalysisReport.spec_id == s_uuid)
        else:
            stmt = stmt.where(AnalysisReport.spec_id.is_(None))

        stmt = stmt.order_by(desc(AnalysisReport.created_at)).limit(5)
        rows = list(session.execute(stmt).scalars().all())

    resolved_list: list[dict] = []
    seen_ids: set[str] = set()
    for findings in rows:
        for f in findings or []:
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

    resolved_history = _get_historical_resolved_findings(project_id, doc_key, spec_id)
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
    system_prompt = _load_analyze_system_prompt(ctx.content_language)
    brief_scope_hint = (
        "NOTA DE FASE (Discovery Brief): Evalúa únicamente la coherencia estratégica de producto y su alcance según su plantilla canónica; NO reportes como faltantes secciones de fases posteriores (RF/RNF, historias de usuario, modelo de datos, métricas ni matriz de trazabilidad).\n"
        if doc_key == "brief"
        else ""
    )
    user_prompt = (
        f"Realiza un análisis cruzado (Cross-Artifact Analysis) exhaustivo sobre la fase '{ctx.target_doc_label}' "
        f"contrastando con todos sus artefactos aguas arriba y la Constitución (Steering).\n"
        f"Alcance del análisis: '{scope}'.\n"
        f"{brief_scope_hint}\n"
        f"{formatted_context}"
        f"{resolved_history_sec}\n"
        "Devuelve únicamente el JSON con el formato especificado."
    )

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]

    model = project_document_model(
        _resolve_model(provider, model_name, api_key), project_id, ctx.doc_key, language=ctx.content_language
    )
    res = model.invoke(messages)

    if user_id:
        _log_chat_token_usage(
            project_id=project_id,
            user_id=user_id,
            access_token=access_token,
            provider=provider,
            model_name=model_name,
            stage=f"Analyze:{doc_key}",
            prompt_text=user_prompt,
            res_ai_message=res,
            agent_role="Auditor de Consistencia",
        )

    raw_content = extract_response_text(res)
    parsed = parse_quality_gates_json(raw_content)
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=502, detail="analyze_invalid_response")

    findings_data = parsed.get("findings")
    findings_data = findings_data if isinstance(findings_data, list) else []
    coverage_data = parsed.get("coverage_map")
    coverage_data = coverage_data if isinstance(coverage_data, list) else []
    metrics_data = parsed.get("metrics")

    findings_list: list[AnalysisFinding] = []
    for f in findings_data:
        if isinstance(f, dict):
            findings_list.append(
                AnalysisFinding(
                    id=str(f.get("id", f"FIND-{len(findings_list)+1:03d}")),
                    category=str(f.get("category", "inconsistency")),
                    severity=str(f.get("severity", "medium")),
                    locations=f.get("locations", []),
                    summary=str(f.get("summary", "Inconsistencia detectada")),
                    recommendation=str(f.get("recommendation", "")),
                    status=str(f.get("status", "open")),
                )
            )

    coverage_list: list[AnalysisCoverageItem] = []
    for c in coverage_data:
        if isinstance(c, dict):
            status_val = str(c.get("status", "covered")).lower().strip()
            if status_val not in ("covered", "partial", "uncovered"):
                status_val = "covered"

            raw_tasks = c.get("mapped_tasks")
            if isinstance(raw_tasks, list):
                mapped_tasks = [str(t) for t in raw_tasks if t]
            elif c.get("task_id"):
                mapped_tasks = [str(c["task_id"])]
            else:
                mapped_tasks = []

            raw_designs = c.get("mapped_designs")
            if isinstance(raw_designs, list):
                mapped_designs = [str(d) for d in raw_designs if d]
            elif c.get("design_section"):
                mapped_designs = [str(c["design_section"])]
            else:
                mapped_designs = []

            req_id = str(c.get("requirement_id") or f"REQ-{len(coverage_list)+1:02d}")
            req_text = str(
                c.get("requirement_text")
                or c.get("requirement_title")
                or c.get("text")
                or c.get("title")
                or req_id
            )

            coverage_list.append(
                AnalysisCoverageItem(
                    requirement_id=req_id,
                    requirement_text=req_text,
                    mapped_tasks=mapped_tasks,
                    mapped_designs=mapped_designs,
                    status=status_val,
                )
            )

    if metrics_data and isinstance(metrics_data, dict):
        metrics_obj = AnalysisMetrics(
            requirements_count=_safe_int(metrics_data.get("requirements_count"), len(coverage_list)),
            tasks_count=_safe_int(metrics_data.get("tasks_count"), _count_markdown_tasks(ctx.tasks)),
            coverage_percentage=_safe_float(metrics_data.get("coverage_percentage"), 100.0),
            critical_issues=_safe_int(metrics_data.get("critical_issues"), 0),
            high_issues=_safe_int(metrics_data.get("high_issues"), 0),
            medium_issues=_safe_int(metrics_data.get("medium_issues"), 0),
            low_issues=_safe_int(metrics_data.get("low_issues"), 0),
            unmapped_tasks=_safe_int(metrics_data.get("unmapped_tasks"), 0),
            ambiguities=_safe_int(metrics_data.get("ambiguities"), 0),
            inconsistencies=_safe_int(metrics_data.get("inconsistencies"), 0),
        )
    else:
        crit_count = sum(1 for f in findings_list if f.severity == "critical")
        high_count = sum(1 for f in findings_list if f.severity == "high")
        med_count = sum(1 for f in findings_list if f.severity == "medium")
        low_count = sum(1 for f in findings_list if f.severity == "low")
        cov_pct = (
            (sum(1 for c in coverage_list if c.status == "covered") / len(coverage_list) * 100.0)
            if coverage_list
            else 100.0
        )
        metrics_obj = AnalysisMetrics(
            requirements_count=len(coverage_list),
            tasks_count=_count_markdown_tasks(ctx.tasks),
            coverage_percentage=round(cov_pct, 1),
            critical_issues=crit_count,
            high_issues=high_count,
            medium_issues=med_count,
            low_issues=low_count,
            unmapped_tasks=sum(1 for c in coverage_list if not c.mapped_tasks),
            ambiguities=sum(1 for f in findings_list if f.category == "ambiguity"),
            inconsistencies=sum(1 for f in findings_list if f.category == "inconsistency"),
        )

    real_doc_key = normalize_qg_doc_key(doc_key)
    p_uuid = uuid.UUID(project_id)
    s_uuid = uuid.UUID(spec_id) if spec_id else None

    # Save to Database using SQLAlchemy sync session
    with get_sync_session() as session:
        rep = AnalysisReport(
            project_id=p_uuid,
            spec_id=s_uuid,
            doc_key=real_doc_key,
            findings=[f.model_dump() for f in findings_list],
            metrics=metrics_obj.model_dump(),
            coverage_map=[c.model_dump() for c in coverage_list],
        )
        session.add(rep)
        session.flush()
        report_id = str(rep.id)
        created_at_str = str(rep.created_at)
        updated_at_str = str(rep.updated_at)

    return AnalysisReportResponse(
        id=report_id,
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        scope=scope,
        findings=findings_list,
        metrics=metrics_obj,
        coverage_map=coverage_list,
        created_at=created_at_str,
        updated_at=updated_at_str,
    )


def get_latest_analysis_report(
    access_token: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> AnalysisReportResponse | None:
    """Retrieves the most recent analysis report for the specified phase / spec."""
    real_doc_key = normalize_qg_doc_key(doc_key)
    p_uuid = uuid.UUID(project_id)
    s_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        stmt = select(AnalysisReport).where(
            AnalysisReport.project_id == p_uuid,
            AnalysisReport.doc_key.in_([doc_key, real_doc_key]),
        )
        if s_uuid:
            stmt = stmt.where(AnalysisReport.spec_id == s_uuid)
        else:
            stmt = stmt.where(AnalysisReport.spec_id.is_(None))

        stmt = stmt.order_by(desc(AnalysisReport.created_at)).limit(1)
        row = session.execute(stmt).scalar_one_or_none()
        if not row:
            return None

        findings = [AnalysisFinding(**f) for f in (row.findings or [])]
        metrics = AnalysisMetrics(**(row.metrics or {}))
        coverage = [AnalysisCoverageItem(**c) for c in (row.coverage_map or [])]

        return AnalysisReportResponse(
            id=str(row.id),
            project_id=project_id,
            spec_id=str(row.spec_id) if row.spec_id else None,
            doc_key=row.doc_key or doc_key,
            findings=findings,
            metrics=metrics,
            coverage_map=coverage,
            created_at=str(row.created_at),
            updated_at=str(row.updated_at),
        )


def update_finding_status(
    access_token: str,
    finding_id: str,
    new_status: str,
    user_id: str | None = None,
) -> bool:
    """Updates the status of a specific finding across analysis reports belonging to the user."""
    from app.db.models import Project

    with get_sync_session() as session:
        stmt = select(AnalysisReport).order_by(desc(AnalysisReport.created_at)).limit(50)
        if user_id:
            stmt = (
                select(AnalysisReport)
                .join(Project, AnalysisReport.project_id == Project.id)
                .where(Project.owner_id == uuid.UUID(user_id))
                .order_by(desc(AnalysisReport.created_at))
                .limit(50)
            )
        reports = list(session.execute(stmt).scalars().all())
        for r in reports:
            findings = r.findings or []
            updated = False
            for f in findings:
                if f.get("id") == finding_id:
                    f["status"] = new_status
                    updated = True
                    break
            if updated:
                r.findings = list(findings)
                r.metrics = _recalculate_analysis_metrics(findings, r.metrics or {}).model_dump()
                r.updated_at = datetime.now(UTC)
                session.flush()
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
    real_doc_key = normalize_qg_doc_key(doc_key)
    p_uuid = uuid.UUID(project_id)
    s_uuid = uuid.UUID(spec_id) if spec_id else None
    rep_uuid = uuid.UUID(report_id)

    with get_sync_session() as session:
        # 1. Fetch report
        rep_data = session.scalar(
            select(AnalysisReport).where(
                AnalysisReport.id == rep_uuid,
                AnalysisReport.project_id == p_uuid,
                AnalysisReport.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if not rep_data or rep_data.spec_id != s_uuid:
            raise HTTPException(status_code=404, detail="Reporte de análisis no encontrado")

        raw_findings = rep_data.findings or []
        if (rep_data.metrics or {}).get("translation_stale"):
            raise HTTPException(status_code=409, detail="translation_source_changed")
        allowed_ids = set(accepted_finding_ids) if accepted_finding_ids is not None else None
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
        doc_stmt = select(Document).where(
            Document.project_id == p_uuid,
            Document.doc_key == real_doc_key,
        )
        if s_uuid:
            doc_stmt = doc_stmt.where(Document.spec_id == s_uuid)
        else:
            doc_stmt = doc_stmt.where(Document.spec_id.is_(None))

        doc_res = session.execute(doc_stmt).scalar_one_or_none()
        current_content = doc_res.content if doc_res and doc_res.content else ""
        original_content = current_content
        coverage_map_data = rep_data.coverage_map or []
        old_metrics = rep_data.metrics or {}

    # 3. LLM refinement if there are approved findings
    if approved_findings and real_doc_key in ("specs", "design"):
        raise HTTPException(status_code=400, detail="analyze_remediation_unsupported_doc_key")

    if approved_findings and current_content and real_doc_key not in ("specs", "design"):
        ctx = build_quality_gates_context(access_token, project_id, doc_key, spec_id)
        decisions_summary_lines = []
        for f in approved_findings:
            f_id = f.get("id")
            cat = f.get("category", "General").upper()
            sumry = f.get("summary")
            rec = f.get("recommendation")
            decisions_summary_lines.append(
                f"- [Resolución {f_id}] Categoría: {cat} | Problema: {sumry} -> Solución adoptada: {rec}"
            )
        decisions_block = "\n".join(decisions_summary_lines)

        system_instruction = get_canonical_integration_prompt("analyze", real_doc_key)
        user_integration_prompt = (
            f"Tienes el siguiente documento actual de la fase '{ctx.target_doc_label}':\n\n"
            f"```markdown\n{current_content}\n```\n\n"
            f"A continuación se detallan las REMEDIACIONES Y AJUSTES APROBADOS tras la auditoría:\n"
            f"{decisions_block}\n\n"
            "INTEGRA estos cambios de manera precisa y orgánica en el cuerpo del documento. Devuelve únicamente el documento markdown completo."
        )

        try:
            model = project_document_model(
                _resolve_model(provider, model_name, api_key), project_id, ctx.doc_key, language=ctx.content_language
            )
            messages = [
                SystemMessage(content=system_instruction),
                HumanMessage(content=user_integration_prompt),
            ]
            res = model.invoke(messages)

            if user_id:
                _log_chat_token_usage(
                    project_id=project_id,
                    user_id=user_id,
                    access_token=access_token,
                    provider=provider,
                    model_name=model_name,
                    stage=f"Analyze-Integration:{real_doc_key}",
                    prompt_text=user_integration_prompt,
                    res_ai_message=res,
                    agent_role="Auditar (Remediación)",
                )

            raw_res = extract_response_text(res)
            cleaned_text = clean_integrated_document(raw_res, real_doc_key, current_content)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=502,
                detail="analyze_integration_failed",
            ) from e

        if not cleaned_text or len(cleaned_text) <= 50:
            raise HTTPException(
                status_code=502,
                detail="analyze_integration_failed",
            )
        current_content = cleaned_text

    # 4. Save to Database via SQLAlchemy
    with get_sync_session() as session:
        if approved_findings and real_doc_key != "specs":
            doc_stmt = select(Document).where(
                Document.project_id == p_uuid,
                Document.doc_key == real_doc_key,
            )
            if s_uuid:
                doc_stmt = doc_stmt.where(Document.spec_id == s_uuid)
            else:
                doc_stmt = doc_stmt.where(Document.spec_id.is_(None))

            doc_entity = session.execute(doc_stmt).scalar_one_or_none()
            if doc_entity and doc_entity.content != original_content:
                raise HTTPException(status_code=409, detail="document_changed")
            if doc_entity:
                doc_entity.content = current_content
                doc_entity.generated = True
                doc_entity.updated_at = datetime.now(UTC)
            else:
                doc_entity = Document(
                    project_id=p_uuid,
                    spec_id=s_uuid,
                    doc_key=real_doc_key,
                    content=current_content,
                    generated=True,
                )
                session.add(doc_entity)

        # 5. Update report findings status & recalculate metrics
        metrics = _recalculate_analysis_metrics(updated_findings, old_metrics)

        rep_entity = session.scalar(
            select(AnalysisReport).where(
                AnalysisReport.id == rep_uuid,
                AnalysisReport.project_id == p_uuid,
                AnalysisReport.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if rep_entity and rep_entity.spec_id == s_uuid:
            rep_entity.findings = updated_findings
            rep_entity.metrics = metrics.model_dump()
            rep_entity.updated_at = datetime.now(UTC)
            session.flush()
            rep_created_at = str(rep_entity.created_at)
            rep_updated_at = str(rep_entity.updated_at)
        else:
            rep_created_at = str(datetime.now(UTC))
            rep_updated_at = str(datetime.now(UTC))

    parsed_findings = [AnalysisFinding(**f) for f in updated_findings]
    coverage = [AnalysisCoverageItem(**c) for c in coverage_map_data]

    return AnalysisReportResponse(
        id=str(report_id),
        project_id=project_id,
        spec_id=spec_id,
        doc_key=doc_key,
        scope="pre_task",
        findings=parsed_findings,
        metrics=metrics,
        coverage_map=coverage,
        updated_content=current_content,
        created_at=rep_created_at,
        updated_at=rep_updated_at,
    )
