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
from app.modules.quality_gates.models import AnalysisReport
from app.modules.quality_gates.prompts import get_analyze_system_prompt
from app.modules.quality_gates.schemas import (
    AnalysisCoverageItem,
    AnalysisFinding,
    AnalysisMetrics,
    AnalysisReportResponse,
)
from app.modules.quality_gates.utils import (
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
        critical_issues=sum(1 for finding in active_findings if finding.get("severity") == "critical"),
        high_issues=sum(1 for finding in active_findings if finding.get("severity") == "high"),
        medium_issues=sum(1 for finding in active_findings if finding.get("severity") == "medium"),
        low_issues=sum(1 for finding in active_findings if finding.get("severity") == "low"),
        unmapped_tasks=_safe_int(prev.get("unmapped_tasks"), 0),
        ambiguities=sum(1 for finding in active_findings if finding.get("category") == "ambiguity"),
        inconsistencies=sum(1 for finding in active_findings if finding.get("category") == "inconsistency"),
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
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> list[dict]:
    """Retrieves all previously resolved findings for this phase to prevent loop reproposals."""
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None
    real_d_key = normalize_qg_doc_key(doc_key)

    with get_sync_session() as session:
        stmt = (
            select(AnalysisReport.findings)
            .where(
                AnalysisReport.project_id == project_uuid,
                AnalysisReport.doc_key.in_([doc_key, real_d_key]),
            )
        )
        if spec_uuid:
            stmt = stmt.where(AnalysisReport.spec_id == spec_uuid)
        else:
            stmt = stmt.where(AnalysisReport.spec_id.is_(None))

        stmt = stmt.order_by(desc(AnalysisReport.created_at)).limit(5)
        rows = list(session.execute(stmt).scalars().all())

    resolved_list: list[dict] = []
    seen_ids: set[str] = set()
    for findings in rows:
        for finding in findings or []:
            finding_id = finding.get("id")
            if finding.get("status") == "resolved" and finding_id not in seen_ids:
                seen_ids.add(finding_id)
                resolved_list.append(finding)
    return resolved_list


def run_cross_artifact_analysis(
    user_id: str,
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    provider: str = "openai",
    model_name: str = "gpt-4o",
    api_key: str = "",
) -> AnalysisReportResponse:
    """Executes a comprehensive, read-only cross-artifact consistency analysis."""
    ctx = build_quality_gates_context(project_id, doc_key, spec_id)
    formatted_context = ctx.to_formatted_context(skill_type="analyze")

    resolved_history = _get_historical_resolved_findings(project_id, doc_key, spec_id)
    resolved_history_sec = ""
    if resolved_history:
        history_lines = [
            f"- [{finding.get('id')}] ({finding.get('category', '').upper()}): "
            f"{finding.get('summary')} -> Remediación aplicada: {finding.get('recommendation')}"
            for finding in resolved_history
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
    model_response = model.invoke(messages)

    if user_id:
        _log_chat_token_usage(
            project_id=project_id,
            user_id=user_id,
            provider=provider,
            model_name=model_name,
            stage=f"Analyze:{doc_key}",
            prompt_text=user_prompt,
            res_ai_message=model_response,
            agent_role="Auditor de Consistencia",
        )

    raw_content = extract_response_text(model_response)
    parsed = parse_quality_gates_json(raw_content)
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=502, detail="analyze_invalid_response")

    findings_data = parsed.get("findings")
    findings_data = findings_data if isinstance(findings_data, list) else []
    coverage_data = parsed.get("coverage_map")
    coverage_data = coverage_data if isinstance(coverage_data, list) else []
    metrics_data = parsed.get("metrics")

    findings_list: list[AnalysisFinding] = []
    for finding_entry in findings_data:
        if isinstance(finding_entry, dict):
            findings_list.append(
                AnalysisFinding(
                    id=str(finding_entry.get("id", f"FIND-{len(findings_list)+1:03d}")),
                    category=str(finding_entry.get("category", "inconsistency")),
                    severity=str(finding_entry.get("severity", "medium")),
                    locations=finding_entry.get("locations", []),
                    summary=str(finding_entry.get("summary", "Inconsistencia detectada")),
                    recommendation=str(finding_entry.get("recommendation", "")),
                    status=str(finding_entry.get("status", "open")),
                )
            )

    coverage_list: list[AnalysisCoverageItem] = []
    for coverage_entry in coverage_data:
        if isinstance(coverage_entry, dict):
            status_val = str(coverage_entry.get("status", "covered")).lower().strip()
            if status_val not in ("covered", "partial", "uncovered"):
                status_val = "covered"

            raw_tasks = coverage_entry.get("mapped_tasks")
            if isinstance(raw_tasks, list):
                mapped_tasks = [str(task_ref) for task_ref in raw_tasks if task_ref]
            elif coverage_entry.get("task_id"):
                mapped_tasks = [str(coverage_entry["task_id"])]
            else:
                mapped_tasks = []

            raw_designs = coverage_entry.get("mapped_designs")
            if isinstance(raw_designs, list):
                mapped_designs = [str(design_ref) for design_ref in raw_designs if design_ref]
            elif coverage_entry.get("design_section"):
                mapped_designs = [str(coverage_entry["design_section"])]
            else:
                mapped_designs = []

            req_id = str(coverage_entry.get("requirement_id") or f"REQ-{len(coverage_list)+1:02d}")
            req_text = str(
                coverage_entry.get("requirement_text")
                or coverage_entry.get("requirement_title")
                or coverage_entry.get("text")
                or coverage_entry.get("title")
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
        crit_count = sum(1 for finding in findings_list if finding.severity == "critical")
        high_count = sum(1 for finding in findings_list if finding.severity == "high")
        med_count = sum(1 for finding in findings_list if finding.severity == "medium")
        low_count = sum(1 for finding in findings_list if finding.severity == "low")
        cov_pct = (
            (sum(1 for coverage_item in coverage_list if coverage_item.status == "covered") / len(coverage_list) * 100.0)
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
            unmapped_tasks=sum(1 for coverage_item in coverage_list if not coverage_item.mapped_tasks),
            ambiguities=sum(1 for finding in findings_list if finding.category == "ambiguity"),
            inconsistencies=sum(1 for finding in findings_list if finding.category == "inconsistency"),
        )

    real_doc_key = normalize_qg_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    # Save to Database using SQLAlchemy sync session
    with get_sync_session() as session:
        report = AnalysisReport(
            project_id=project_uuid,
            spec_id=spec_uuid,
            doc_key=real_doc_key,
            findings=[finding.model_dump() for finding in findings_list],
            metrics=metrics_obj.model_dump(),
            coverage_map=[coverage_item.model_dump() for coverage_item in coverage_list],
        )
        session.add(report)
        session.flush()
        report_id = str(report.id)
        created_at_str = str(report.created_at)
        updated_at_str = str(report.updated_at)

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
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> AnalysisReportResponse | None:
    """Retrieves the most recent analysis report for the specified phase / spec."""
    real_doc_key = normalize_qg_doc_key(doc_key)
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        stmt = select(AnalysisReport).where(
            AnalysisReport.project_id == project_uuid,
            AnalysisReport.doc_key.in_([doc_key, real_doc_key]),
        )
        if spec_uuid:
            stmt = stmt.where(AnalysisReport.spec_id == spec_uuid)
        else:
            stmt = stmt.where(AnalysisReport.spec_id.is_(None))

        stmt = stmt.order_by(desc(AnalysisReport.created_at)).limit(1)
        row = session.execute(stmt).scalar_one_or_none()
        if not row:
            return None

        findings = [AnalysisFinding(**finding) for finding in (row.findings or [])]
        metrics = AnalysisMetrics(**(row.metrics or {}))
        coverage = [AnalysisCoverageItem(**coverage_item) for coverage_item in (row.coverage_map or [])]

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
        for report in reports:
            findings = report.findings or []
            updated = False
            for finding in findings:
                if finding.get("id") == finding_id:
                    finding["status"] = new_status
                    updated = True
                    break
            if updated:
                report.findings = list(findings)
                report.metrics = _recalculate_analysis_metrics(findings, report.metrics or {}).model_dump()
                report.updated_at = datetime.now(UTC)
                session.flush()
                return True
    return False


def apply_analyze_remediations(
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
    project_uuid = uuid.UUID(project_id)
    spec_uuid = uuid.UUID(spec_id) if spec_id else None
    report_uuid = uuid.UUID(report_id)

    with get_sync_session() as session:
        # 1. Fetch report
        report_record = session.scalar(
            select(AnalysisReport).where(
                AnalysisReport.id == report_uuid,
                AnalysisReport.project_id == project_uuid,
                AnalysisReport.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if not report_record or report_record.spec_id != spec_uuid:
            raise HTTPException(status_code=404, detail="Reporte de análisis no encontrado")

        raw_findings = report_record.findings or []
        if (report_record.metrics or {}).get("translation_stale"):
            raise HTTPException(status_code=409, detail="translation_source_changed")
        allowed_ids = set(accepted_finding_ids) if accepted_finding_ids is not None else None
        remediations_by_id = remediations_map or {}

        approved_findings = []
        updated_findings = []

        for finding in raw_findings:
            finding_id = finding.get("id")
            should_apply = allowed_ids is None or finding_id in allowed_ids
            if should_apply:
                finding_copy = dict(finding)
                custom_remediation = remediations_by_id.get(finding_id) or finding.get("recommendation", "")
                finding_copy["recommendation"] = custom_remediation
                finding_copy["status"] = "resolved"
                approved_findings.append(finding_copy)
                updated_findings.append(finding_copy)
            else:
                updated_findings.append(finding)

        # 2. Read current document
        doc_stmt = select(Document).where(
            Document.project_id == project_uuid,
            Document.doc_key == real_doc_key,
        )
        if spec_uuid:
            doc_stmt = doc_stmt.where(Document.spec_id == spec_uuid)
        else:
            doc_stmt = doc_stmt.where(Document.spec_id.is_(None))

        doc_record = session.execute(doc_stmt).scalar_one_or_none()
        current_content = doc_record.content if doc_record and doc_record.content else ""
        original_content = current_content
        coverage_map_data = report_record.coverage_map or []
        old_metrics = report_record.metrics or {}

    # 3. LLM refinement if there are approved findings
    if approved_findings and real_doc_key in ("specs", "design"):
        raise HTTPException(status_code=400, detail="analyze_remediation_unsupported_doc_key")

    if approved_findings and current_content and real_doc_key not in ("specs", "design"):
        ctx = build_quality_gates_context(project_id, doc_key, spec_id)
        decisions_summary_lines = []
        for finding in approved_findings:
            finding_id = finding.get("id")
            category = finding.get("category", "General").upper()
            summary = finding.get("summary")
            recommendation = finding.get("recommendation")
            decisions_summary_lines.append(
                f"- [Resolución {finding_id}] Categoría: {category} | Problema: {summary} -> Solución adoptada: {recommendation}"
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
            telemetry_stage=f"Analyze-Integration:{real_doc_key}",
            agent_role="Auditar (Remediación)",
            current_content=current_content,
            failure_detail="analyze_integration_failed",
            resolve_model_fn=_resolve_model,
            wrap_model_for_language_fn=project_document_model,
            log_token_usage_fn=_log_chat_token_usage,
            use_named_usage_args=True,
        )

    # 4. Save to Database via SQLAlchemy
    with get_sync_session() as session:
        if approved_findings and real_doc_key != "specs":
            save_integrated_document_if_unchanged(
                session,
                project_uuid=project_uuid,
                spec_uuid=spec_uuid,
                normalized_doc_key=real_doc_key,
                original_content=original_content,
                updated_content=current_content,
            )

        # 5. Update report findings status & recalculate metrics
        metrics = _recalculate_analysis_metrics(updated_findings, old_metrics)

        report_entity = session.scalar(
            select(AnalysisReport).where(
                AnalysisReport.id == report_uuid,
                AnalysisReport.project_id == project_uuid,
                AnalysisReport.doc_key.in_([doc_key, real_doc_key]),
            )
        )
        if report_entity and report_entity.spec_id == spec_uuid:
            report_entity.findings = updated_findings
            report_entity.metrics = metrics.model_dump()
            report_entity.updated_at = datetime.now(UTC)
            session.flush()
            rep_created_at = str(report_entity.created_at)
            rep_updated_at = str(report_entity.updated_at)
        else:
            rep_created_at = str(datetime.now(UTC))
            rep_updated_at = str(datetime.now(UTC))

    parsed_findings = [AnalysisFinding(**finding) for finding in updated_findings]
    coverage = [AnalysisCoverageItem(**coverage_item) for coverage_item in coverage_map_data]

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
