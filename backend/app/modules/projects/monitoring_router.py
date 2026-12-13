"""
Monitoring API Router for KOSMO Projects.

Provides endpoints to query real token consumption, cost metrics,
14-day daily trend analysis, cost share per stage, and detailed agent breakdown.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import desc, select

from app.core.limiter import rate_limit
from app.db.session import get_sync_session
from app.modules.agents.models import TokenUsageLog
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.guards import get_authorized_project
from app.modules.projects.models import Project

router = APIRouter(tags=["monitoring"])

CANONICAL_STAGE_COLOR_MAP: dict[str, str] = {
    "discovery": "#4f46e5",
    "roadmap": "#0284c7",
    "specs": "#9333ea",
    "overview": "#f97316",
    "requirements": "#06b6d4",
    "design": "#10b981",
    "tasks": "#f59e0b",
    "code": "#ec4899",
    "technical_requirements": "#6366f1",
    "transversal": "#8b5cf6",
}

CANONICAL_ROLE_COLOR_MAP: dict[str, str] = {
    "clarify_questions": "#8b5cf6",
    "clarify_apply": "#7c3aed",
    "audit_analysis": "#f59e0b",
    "audit_remediation": "#d97706",
    "checklist_evaluation": "#10b981",
    "checklist_remediation": "#059669",
    "copilot": "#6366f1",
}

CANONICAL_STAGE_ID_BY_ALIAS: dict[str, str] = {
    "brief": "discovery",
    "discovery": "discovery",
    "descubrimiento": "discovery",
    "roadmap": "roadmap",
    "specs": "specs",
    "especificaciones": "specs",
    "overview": "overview",
    "requirements": "requirements",
    "requisitos": "requirements",
    "requerimientos": "requirements",
    "design": "design",
    "diseño": "design",
    "diseno": "design",
    "tasks": "tasks",
    "tareas": "tasks",
    "code": "code",
    "código": "code",
    "codigo": "code",
    "contratotecnico": "technical_requirements",
    "technical_requirements": "technical_requirements",
    "transversal": "transversal",
}

CANONICAL_STAGE_DISPLAY_LABELS: dict[str, str] = {
    "discovery": "Discovery",
    "roadmap": "Roadmap",
    "specs": "Especificaciones",
    "overview": "Overview",
    "requirements": "Requisitos",
    "design": "Diseño",
    "tasks": "Tareas",
    "code": "Código",
    "technical_requirements": "ContratoTecnico",
    "transversal": "Transversal",
}

CANONICAL_ROLE_DISPLAY_LABELS: dict[str, str] = {
    "creator": "Agente Creador",
    "reviewer": "Agente Revisor",
    "copilot": "Co-piloto Chat",
    "checklist_evaluation": "Checklist (Evaluación)",
    "checklist_remediation": "Checklist (Remediación)",
    "audit_analysis": "Auditar (Análisis)",
    "audit_remediation": "Auditar (Remediación)",
    "clarify_questions": "Aclarar (Preguntas)",
    "clarify_apply": "Aclarar (Aplicar)",
}


@dataclass(frozen=True)
class TelemetryDescriptor:
    canonical_stage_id: str
    canonical_role_id: str
    display_stage: str
    display_role: str
    combined_label: str
    color_hex: str


def _resolve_canonical_stage_id(raw_stage_token: str) -> str:
    cleaned = (raw_stage_token or "transversal").strip().lower()
    return CANONICAL_STAGE_ID_BY_ALIAS.get(cleaned, cleaned or "transversal")


def resolve_telemetry_descriptors(raw_stage: str, raw_role: str) -> TelemetryDescriptor:
    """Resolve raw telemetry stage/role into canonical IDs plus fallback display strings."""
    raw_stage_text = (raw_stage or "Transversal").strip()
    raw_role_text = (raw_role or "").strip()

    if ":" in raw_stage_text:
        parts = [part.strip() for part in raw_stage_text.split(":")]
        skill = parts[0].lower()
        subaction = parts[1].lower() if len(parts) > 2 else ""
        stage_token = parts[-1].lower()
        canonical_stage_id = _resolve_canonical_stage_id(stage_token)
        display_stage = CANONICAL_STAGE_DISPLAY_LABELS.get(
            canonical_stage_id, stage_token.capitalize()
        )

        if "checklist" in skill:
            canonical_role_id = (
                "checklist_remediation"
                if "remediate" in subaction or "remediar" in subaction
                else "checklist_evaluation"
            )
            prefix = (
                "Checklist (Remediar)"
                if canonical_role_id == "checklist_remediation"
                else "Checklist"
            )
        elif "analyze" in skill or "auditar" in skill or "audit" in skill:
            canonical_role_id = (
                "audit_remediation"
                if "apply" in subaction or "remediate" in subaction or "remediar" in subaction
                else "audit_analysis"
            )
            prefix = (
                "Auditar (Remediar)"
                if canonical_role_id == "audit_remediation"
                else "Auditar"
            )
        elif "clarify" in skill or "aclarar" in skill:
            canonical_role_id = (
                "clarify_apply"
                if "apply" in subaction or "remediate" in subaction or "remediar" in subaction
                else "clarify_questions"
            )
            prefix = (
                "Aclarar (Aplicar)"
                if canonical_role_id == "clarify_apply"
                else "Aclarar"
            )
        else:
            canonical_role_id = skill
            prefix = (
                f"{parts[0].title()} ({parts[1].title()})" if len(parts) > 2 else parts[0].title()
            )

        display_role = CANONICAL_ROLE_DISPLAY_LABELS.get(canonical_role_id, prefix)
        color_hex = CANONICAL_ROLE_COLOR_MAP.get(canonical_role_id, "#6366f1")
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=display_role,
            combined_label=f"{prefix} · {display_stage}",
            color_hex=color_hex,
        )

    canonical_stage_id = _resolve_canonical_stage_id(raw_stage_text)
    display_stage = CANONICAL_STAGE_DISPLAY_LABELS.get(canonical_stage_id, raw_stage_text)
    base_color = CANONICAL_STAGE_COLOR_MAP.get(canonical_stage_id, "#4f46e5")
    role_lower = raw_role_text.lower()

    if "checklist" in role_lower:
        canonical_role_id = (
            "checklist_remediation" if "remed" in role_lower else "checklist_evaluation"
        )
        prefix = (
            "Checklist (Remediar)"
            if canonical_role_id == "checklist_remediation"
            else "Checklist"
        )
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=CANONICAL_ROLE_DISPLAY_LABELS[canonical_role_id],
            combined_label=f"{prefix} · {display_stage}",
            color_hex=CANONICAL_ROLE_COLOR_MAP[canonical_role_id],
        )

    if "audit" in role_lower or "anal" in role_lower:
        canonical_role_id = (
            "audit_remediation"
            if "remed" in role_lower or "apply" in role_lower
            else "audit_analysis"
        )
        prefix = "Auditar (Remediar)" if canonical_role_id == "audit_remediation" else "Auditar"
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=CANONICAL_ROLE_DISPLAY_LABELS[canonical_role_id],
            combined_label=f"{prefix} · {display_stage}",
            color_hex=CANONICAL_ROLE_COLOR_MAP[canonical_role_id],
        )

    if "aclarar" in role_lower or "clarif" in role_lower:
        canonical_role_id = (
            "clarify_apply"
            if "aplica" in role_lower or "apply" in role_lower
            else "clarify_questions"
        )
        prefix = "Aclarar (Aplicar)" if canonical_role_id == "clarify_apply" else "Aclarar"
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=CANONICAL_ROLE_DISPLAY_LABELS[canonical_role_id],
            combined_label=f"{prefix} · {display_stage}",
            color_hex=CANONICAL_ROLE_COLOR_MAP[canonical_role_id],
        )

    if role_lower in ("chat assistant", "chat_assistant", "assistant", "co-piloto chat"):
        canonical_role_id = "copilot"
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=CANONICAL_ROLE_DISPLAY_LABELS[canonical_role_id],
            combined_label=f"Co-piloto · {display_stage}",
            color_hex=base_color,
        )

    if role_lower in ("revisor", "reviewer"):
        canonical_role_id = "reviewer"
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=CANONICAL_ROLE_DISPLAY_LABELS[canonical_role_id],
            combined_label=f"{display_stage} (Revisor)",
            color_hex=base_color,
        )

    if not raw_role_text or role_lower in ("agente", "agent", "creador", "creator"):
        canonical_role_id = "creator"
        return TelemetryDescriptor(
            canonical_stage_id=canonical_stage_id,
            canonical_role_id=canonical_role_id,
            display_stage=display_stage,
            display_role=CANONICAL_ROLE_DISPLAY_LABELS[canonical_role_id],
            combined_label=display_stage,
            color_hex=base_color,
        )

    return TelemetryDescriptor(
        canonical_stage_id=canonical_stage_id,
        canonical_role_id=role_lower,
        display_stage=display_stage,
        display_role=raw_role_text,
        combined_label=f"{raw_role_text} · {display_stage}",
        color_hex=base_color,
    )


def normalize_telemetry_item(raw_stage: str, raw_role: str) -> tuple[str, str, str, str]:
    """Compatibilidad con formato previo `(display_stage, display_role, combined_label, color)`."""
    descriptor = resolve_telemetry_descriptors(raw_stage, raw_role)
    return (
        descriptor.display_stage,
        descriptor.display_role,
        descriptor.combined_label,
        descriptor.color_hex,
    )


class AgentUsageItem(BaseModel):
    role: str
    stage: str
    canonicalStageId: str = ""
    canonicalRoleId: str = ""
    provider: str
    model: str
    inputTokens: int
    outputTokens: int
    inputCost: float
    outputCost: float
    totalCost: float


class TrendDay(BaseModel):
    date: str
    label: str
    cost: float


class StageCostItem(BaseModel):
    stage: str
    canonicalStageId: str = ""
    canonicalRoleId: str = ""
    cost: float
    color: str


class ProjectMonitoringResponse(BaseModel):
    totalInputTokens: int
    totalOutputTokens: int
    totalCost: float
    totalCostIn: float
    totalCostOut: float
    activeAgentsCount: int
    modelsInUseCount: int
    trend14d: list[TrendDay]
    stageCosts: list[StageCostItem]
    agentUsage: list[AgentUsageItem]
    hasRealData: bool


class WorkspaceTrendDay(BaseModel):
    date: str
    cost: float
    tokens: int


class WorkspaceRoleCostItem(BaseModel):
    role: str
    cost: float
    inputTokens: int
    outputTokens: int
    color: str


class WorkspaceProviderCostItem(BaseModel):
    provider: str
    cost: float
    inputTokens: int
    outputTokens: int


class WorkspaceProjectCostItem(BaseModel):
    projectId: str
    projectName: str
    cost: float
    inputTokens: int
    outputTokens: int


class WorkspaceMonitoringResponse(BaseModel):
    totalInputTokens: int
    totalOutputTokens: int
    totalCost: float
    projectsWithUsageCount: int
    activeAgentsCount: int
    modelsInUseCount: int
    trend30d: list[WorkspaceTrendDay]
    roleCosts: list[WorkspaceRoleCostItem]
    providerCosts: list[WorkspaceProviderCostItem]
    projectCosts: list[WorkspaceProjectCostItem]
    hasRealData: bool


WORKSPACE_ROLE_COLORS: dict[str, str] = {
    "creator": "#2563eb",
    "reviewer": "#64748b",
    "clarifier": "#7c3aed",
    "clarifier_apply": "#6d28d9",
    "checklist": "#059669",
    "checklist_remediation": "#0f766e",
    "audit": "#d97706",
    "audit_remediation": "#c2410c",
    "copilot": "#4f46e5",
}


def _canonical_workspace_role(raw_stage: str, raw_role: str) -> str:
    """Return a stable role key so the client can localize telemetry itself."""
    value = f"{raw_stage or ''} {raw_role or ''}".lower()
    if "checklist" in value:
        return "checklist_remediation" if "remed" in value else "checklist"
    if "audit" in value or "anal" in value:
        return "audit_remediation" if "remed" in value or "apply" in value else "audit"
    if "clarif" in value or "aclar" in value:
        return "clarifier_apply" if "apply" in value or "aplica" in value else "clarifier"
    if "chat" in value or "co-piloto" in value or "copilot" in value:
        return "copilot"
    if "review" in value or "revisor" in value:
        return "reviewer"
    return "creator"


def _workspace_log_cost(log: dict[str, Any]) -> float:
    total = float(log.get("total_cost") or 0.0)
    if total:
        return total
    return float(log.get("input_cost") or 0.0) + float(log.get("output_cost") or 0.0)


def build_workspace_monitoring_response(
    logs: list[dict[str, Any]],
    now: datetime | None = None,
) -> WorkspaceMonitoringResponse:
    """Aggregate persisted telemetry for the workspace monitoring dashboard.

    The router filters ownership at the database boundary. This pure aggregation
    function keeps the response deterministic and straightforward to test.
    """
    now = now or datetime.now(UTC)
    window_start = (now - timedelta(days=29)).date()
    daily_costs: dict[str, float] = {}
    daily_tokens: dict[str, int] = {}
    for offset in range(30):
        day = (window_start + timedelta(days=offset)).isoformat()
        daily_costs[day] = 0.0
        daily_tokens[day] = 0

    role_totals: dict[str, dict[str, float | int]] = {}
    provider_totals: dict[str, dict[str, float | int]] = {}
    project_totals: dict[str, dict[str, str | float | int]] = {}
    models: set[str] = set()
    active_agents: set[tuple[str, str, str]] = set()
    total_input = 0
    total_output = 0
    total_cost = 0.0
    valid_logs = 0

    for log in logs:
        created_at = log.get("created_at")
        day = created_at.astimezone(UTC).date() if isinstance(created_at, datetime) else now.date()
        if day < window_start or day > now.date():
            continue

        valid_logs += 1
        day_key = day.isoformat()
        input_tokens = int(log.get("input_tokens") or 0)
        output_tokens = int(log.get("output_tokens") or 0)
        cost = _workspace_log_cost(log)
        raw_role = str(log.get("agent_role") or "")
        raw_stage = str(log.get("stage") or "Transversal")
        role = _canonical_workspace_role(raw_stage, raw_role)
        provider = str(log.get("provider") or "unknown").lower()
        model = str(log.get("model") or "")
        project_id = str(log.get("project_id") or "")
        project_name = str(log.get("project_name") or "")

        total_input += input_tokens
        total_output += output_tokens
        total_cost += cost
        daily_costs[day_key] += cost
        daily_tokens[day_key] += input_tokens + output_tokens
        if model:
            models.add(model)
        active_agents.add((role, raw_stage, model))

        role_group = role_totals.setdefault(
            role, {"cost": 0.0, "input_tokens": 0, "output_tokens": 0}
        )
        role_group["cost"] = float(role_group["cost"]) + cost
        role_group["input_tokens"] = int(role_group["input_tokens"]) + input_tokens
        role_group["output_tokens"] = int(role_group["output_tokens"]) + output_tokens

        provider_group = provider_totals.setdefault(
            provider, {"cost": 0.0, "input_tokens": 0, "output_tokens": 0}
        )
        provider_group["cost"] = float(provider_group["cost"]) + cost
        provider_group["input_tokens"] = int(provider_group["input_tokens"]) + input_tokens
        provider_group["output_tokens"] = int(provider_group["output_tokens"]) + output_tokens

        project_group = project_totals.setdefault(
            project_id,
            {
                "project_id": project_id,
                "project_name": project_name,
                "cost": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
            },
        )
        project_group["cost"] = float(project_group["cost"]) + cost
        project_group["input_tokens"] = int(project_group["input_tokens"]) + input_tokens
        project_group["output_tokens"] = int(project_group["output_tokens"]) + output_tokens

    trend = [
        WorkspaceTrendDay(date=day, cost=round(daily_costs[day], 6), tokens=daily_tokens[day])
        for day in daily_costs
    ]
    role_costs = [
        WorkspaceRoleCostItem(
            role=role,
            cost=round(float(values["cost"]), 6),
            inputTokens=int(values["input_tokens"]),
            outputTokens=int(values["output_tokens"]),
            color=WORKSPACE_ROLE_COLORS.get(role, "#4f46e5"),
        )
        for role, values in role_totals.items()
    ]
    role_costs.sort(key=lambda item: item.cost, reverse=True)
    provider_costs = [
        WorkspaceProviderCostItem(
            provider=provider,
            cost=round(float(values["cost"]), 6),
            inputTokens=int(values["input_tokens"]),
            outputTokens=int(values["output_tokens"]),
        )
        for provider, values in provider_totals.items()
    ]
    provider_costs.sort(key=lambda item: item.cost, reverse=True)
    project_costs = [
        WorkspaceProjectCostItem(
            projectId=str(values["project_id"]),
            projectName=str(values["project_name"]),
            cost=round(float(values["cost"]), 6),
            inputTokens=int(values["input_tokens"]),
            outputTokens=int(values["output_tokens"]),
        )
        for values in project_totals.values()
    ]
    project_costs.sort(key=lambda item: item.cost, reverse=True)

    return WorkspaceMonitoringResponse(
        totalInputTokens=total_input,
        totalOutputTokens=total_output,
        totalCost=round(total_cost, 6),
        projectsWithUsageCount=len(project_costs),
        activeAgentsCount=len(active_agents),
        modelsInUseCount=len(models),
        trend30d=trend,
        roleCosts=role_costs,
        providerCosts=provider_costs,
        projectCosts=project_costs,
        hasRealData=bool(valid_logs),
    )


@router.get("/monitoring", response_model=WorkspaceMonitoringResponse)
@rate_limit("60/minute")
def get_workspace_monitoring_metrics(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> WorkspaceMonitoringResponse:
    """Return real telemetry aggregated across projects owned by the current user."""
    user_id = UUID(current_user.id)
    window_start = datetime.now(UTC) - timedelta(days=29)

    with get_sync_session() as session:
        stmt = (
            select(TokenUsageLog, Project.name)
            .join(Project, TokenUsageLog.project_id == Project.id)
            .where(
                TokenUsageLog.user_id == user_id,
                Project.owner_id == user_id,
                Project.deleted_at.is_(None),
                TokenUsageLog.created_at >= window_start,
            )
            .order_by(desc(TokenUsageLog.created_at))
        )
        records = list(session.execute(stmt).all())

    logs = [
        {
            "project_id": entity.project_id,
            "project_name": project_name,
            "input_tokens": entity.input_tokens,
            "output_tokens": entity.output_tokens,
            "input_cost": float(entity.input_cost or 0),
            "output_cost": float(entity.output_cost or 0),
            "total_cost": float(entity.total_cost or 0),
            "stage": entity.stage,
            "agent_role": entity.agent_role,
            "provider": entity.provider,
            "model": entity.model,
            "created_at": entity.created_at,
        }
        for entity, project_name in records
    ]
    return build_workspace_monitoring_response(logs)


@router.get("/projects/{project_id}/monitoring", response_model=ProjectMonitoringResponse)
@rate_limit("60/minute")
def get_project_monitoring_metrics(
    project_id: str,
    request: Request,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
) -> ProjectMonitoringResponse:
    """
    Fetch real-time monitoring telemetry, token metrics, 14-day cost trend,
    and agent usage breakdown for a specific project.
    """
    p_uuid = project.id

    # 1. Fetch raw token usage logs for this project via SQLAlchemy
    with get_sync_session() as session:
        stmt = (
            select(TokenUsageLog)
            .where(TokenUsageLog.project_id == p_uuid)
            .order_by(desc(TokenUsageLog.created_at))
        )
        entities = list(session.execute(stmt).scalars().all())

    logs: list[dict[str, Any]] = [
        {
            "input_tokens": e.input_tokens,
            "output_tokens": e.output_tokens,
            "input_cost": float(e.input_cost or 0),
            "output_cost": float(e.output_cost or 0),
            "total_cost": float(e.total_cost or 0),
            "stage": e.stage,
            "agent_role": e.agent_role,
            "provider": e.provider,
            "model": e.model,
            "created_at": e.created_at,
        }
        for e in entities
    ]

    return build_project_monitoring_response(logs)


def build_project_monitoring_response(
    logs: list[dict[str, Any]],
    now: datetime | None = None,
) -> ProjectMonitoringResponse:
    """Aggregate project telemetry into KPI totals, 14-day trend, and canonical descriptors."""
    now = now or datetime.now(UTC)
    if not logs:
        trend_empty = []
        for offset in range(13, -1, -1):
            day_dt = now - timedelta(days=offset)
            trend_empty.append(
                TrendDay(
                    date=day_dt.strftime("%Y-%m-%d"),
                    label=day_dt.strftime("%d %b"),
                    cost=0.0,
                )
            )

        return ProjectMonitoringResponse(
            totalInputTokens=0,
            totalOutputTokens=0,
            totalCost=0.0,
            totalCostIn=0.0,
            totalCostOut=0.0,
            activeAgentsCount=0,
            modelsInUseCount=0,
            trend14d=trend_empty,
            stageCosts=[],
            agentUsage=[],
            hasRealData=False,
        )

    total_in = sum(int(log.get("input_tokens", 0)) for log in logs)
    total_out = sum(int(log.get("output_tokens", 0)) for log in logs)
    cost_in = sum(float(log.get("input_cost", 0.0)) for log in logs)
    cost_out = sum(float(log.get("output_cost", 0.0)) for log in logs)
    total_cost = cost_in + cost_out

    active_agents = len(
        {
            (descriptor.canonical_stage_id, descriptor.canonical_role_id)
            for log in logs
            for descriptor in (
                resolve_telemetry_descriptors(
                    log.get("stage", "Transversal"), log.get("agent_role", "")
                ),
            )
        }
    )
    models_in_use = len({log.get("model") for log in logs if log.get("model")})

    fourteen_days_ago = now - timedelta(days=13)
    today_str = now.strftime("%Y-%m-%d")
    daily_buckets: dict[str, float] = {}
    for offset in range(14):
        day_date = (fourteen_days_ago + timedelta(days=offset)).strftime("%Y-%m-%d")
        daily_buckets[day_date] = 0.0

    for log in logs:
        cost_value = float(log.get("total_cost") or 0.0)
        if cost_value == 0.0:
            cost_value = float(log.get("input_cost", 0.0)) + float(log.get("output_cost", 0.0))

        created_raw = log.get("created_at")
        date_str = str(created_raw)[:10] if created_raw else today_str
        if date_str in daily_buckets:
            daily_buckets[date_str] += cost_value

    trend_14d = [
        TrendDay(
            date=day_str,
            label=datetime.strptime(day_str, "%Y-%m-%d").strftime("%d %b"),
            cost=round(cost_val, 6),
        )
        for day_str, cost_val in sorted(daily_buckets.items())
    ]

    stage_buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for log in logs:
        descriptor = resolve_telemetry_descriptors(
            log.get("stage", "Transversal"), log.get("agent_role", "")
        )
        bucket_key = (descriptor.canonical_stage_id, descriptor.canonical_role_id)
        cost_value = float(log.get("total_cost") or 0.0)
        if cost_value == 0.0:
            cost_value = float(log.get("input_cost", 0.0)) + float(log.get("output_cost", 0.0))
        if bucket_key not in stage_buckets:
            stage_buckets[bucket_key] = {
                "stage": descriptor.combined_label,
                "canonicalStageId": descriptor.canonical_stage_id,
                "canonicalRoleId": descriptor.canonical_role_id,
                "cost": 0.0,
                "color": descriptor.color_hex,
            }
        stage_buckets[bucket_key]["cost"] += cost_value

    stage_costs = [
        StageCostItem(
            stage=bucket["stage"],
            canonicalStageId=bucket["canonicalStageId"],
            canonicalRoleId=bucket["canonicalRoleId"],
            cost=round(float(bucket["cost"]), 6),
            color=bucket["color"],
        )
        for bucket in sorted(stage_buckets.values(), key=lambda x: x["cost"], reverse=True)
    ]

    agent_grouping: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for log in logs:
        descriptor = resolve_telemetry_descriptors(
            log.get("stage", "Transversal"), log.get("agent_role", "")
        )
        provider_id = str(log.get("provider", "openai"))
        model_id = str(log.get("model", "gpt-4o"))
        group_key = (
            descriptor.canonical_role_id,
            descriptor.canonical_stage_id,
            provider_id,
            model_id,
        )
        if group_key not in agent_grouping:
            agent_grouping[group_key] = {
                "role": descriptor.display_role,
                "stage": descriptor.display_stage,
                "canonicalStageId": descriptor.canonical_stage_id,
                "canonicalRoleId": descriptor.canonical_role_id,
                "provider": provider_id,
                "model": model_id,
                "inputTokens": 0,
                "outputTokens": 0,
                "inputCost": 0.0,
                "outputCost": 0.0,
                "totalCost": 0.0,
            }

        group = agent_grouping[group_key]
        group["inputTokens"] += int(log.get("input_tokens", 0))
        group["outputTokens"] += int(log.get("output_tokens", 0))
        group["inputCost"] += float(log.get("input_cost", 0.0))
        group["outputCost"] += float(log.get("output_cost", 0.0))
        group["totalCost"] += float(log.get("total_cost", 0.0))

    agent_usage = [
        AgentUsageItem(
            role=entry["role"],
            stage=entry["stage"],
            canonicalStageId=entry["canonicalStageId"],
            canonicalRoleId=entry["canonicalRoleId"],
            provider=entry["provider"],
            model=entry["model"],
            inputTokens=entry["inputTokens"],
            outputTokens=entry["outputTokens"],
            inputCost=round(entry["inputCost"], 4),
            outputCost=round(entry["outputCost"], 4),
            totalCost=round(entry["totalCost"], 4),
        )
        for entry in agent_grouping.values()
    ]
    agent_usage.sort(key=lambda item: item.totalCost, reverse=True)

    return ProjectMonitoringResponse(
        totalInputTokens=total_in,
        totalOutputTokens=total_out,
        totalCost=round(total_cost, 4),
        totalCostIn=round(cost_in, 4),
        totalCostOut=round(cost_out, 4),
        activeAgentsCount=active_agents,
        modelsInUseCount=models_in_use,
        trend14d=trend_14d,
        stageCosts=stage_costs,
        agentUsage=agent_usage,
        hasRealData=True,
    )
