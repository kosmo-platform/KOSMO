"""
Monitoring API Router for KOSMO Projects.

Provides endpoints to query real token consumption, cost metrics,
14-day daily trend analysis, cost share per stage, and detailed agent breakdown.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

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

STAGE_COLOR_MAP: dict[str, str] = {
    "Discovery": "#4f46e5",        # Deep Indigo
    "Brief": "#4f46e5",
    "Descubrimiento": "#4f46e5",
    "Roadmap": "#0284c7",          # Bright Electric Blue
    "Specs": "#9333ea",            # Vivid Purple
    "Especificaciones": "#9333ea",
    "Overview": "#f97316",         # Warm Orange
    "Requirements": "#06b6d4",     # Turquoise Cyan
    "Requisitos": "#06b6d4",
    "Requerimientos": "#06b6d4",
    "Design": "#10b981",           # Emerald Green
    "Diseño": "#10b981",
    "Tasks": "#f59e0b",            # Amber Gold
    "Tareas": "#f59e0b",
    "Code": "#ec4899",             # Hot Pink
    "Código": "#ec4899",
    "Transversal": "#8b5cf6",      # Soft Violet
    # Quality Gates & Skills specific palettes
    "Aclarar": "#8b5cf6",             # Soft Violet
    "Aclarar (Preguntas)": "#8b5cf6",
    "Aclarar (Aplicar)": "#7c3aed",   # Deep Purple
    "Auditar": "#f59e0b",             # Amber Gold
    "Auditar (Análisis)": "#f59e0b",
    "Auditar (Remediación)": "#d97706", # Warm Dark Amber
    "Checklist": "#10b981",           # Emerald Green
    "Checklist (Evaluación)": "#10b981",
    "Checklist (Remediación)": "#059669", # Deep Emerald
    "Co-piloto Chat": "#6366f1",      # Indigo Assistant
}

DOC_KEY_TO_STAGE: dict[str, str] = {
    "brief": "Discovery",
    "discovery": "Discovery",
    "descubrimiento": "Discovery",
    "roadmap": "Roadmap",
    "specs": "Especificaciones",
    "especificaciones": "Especificaciones",
    "overview": "Overview",
    "requirements": "Requisitos",
    "requerimientos": "Requisitos",
    "design": "Diseño",
    "diseño": "Diseño",
    "tasks": "Tareas",
    "tareas": "Tareas",
    "code": "Código",
    "código": "Código",
}


def normalize_telemetry_item(raw_stage: str, raw_role: str) -> tuple[str, str, str, str]:
    """Normalizes raw stage & role into: (canonical_stage, display_role, display_label, color).

    Handles colon-delimited formats like 'Checklist:Remediate:overview',
    'Analyze:roadmap', 'Clarify:brief'.
    """
    raw_s = (raw_stage or "Transversal").strip()
    raw_r = (raw_role or "").strip()

    # Legacy colon-delimited format (e.g. Checklist:Remediate:overview)
    if ":" in raw_s:
        parts = [p.strip() for p in raw_s.split(":")]
        skill = parts[0].lower()
        subaction = parts[1].lower() if len(parts) > 2 else ""
        doc_k = parts[-1].lower()

        canonical_stage = DOC_KEY_TO_STAGE.get(doc_k, doc_k.capitalize())

        if "checklist" in skill:
            if "remediate" in subaction or "remediar" in subaction:
                display_role = "Checklist (Remediación)"
                display_label = f"Checklist (Remediar) · {canonical_stage}"
                color = "#059669"
            else:
                display_role = "Checklist (Evaluación)"
                display_label = f"Checklist · {canonical_stage}"
                color = "#10b981"
        elif "analyze" in skill or "auditar" in skill or "audit" in skill:
            if "apply" in subaction or "remediate" in subaction or "remediar" in subaction:
                display_role = "Auditar (Remediación)"
                display_label = f"Auditar (Remediar) · {canonical_stage}"
                color = "#d97706"
            else:
                display_role = "Auditar (Análisis)"
                display_label = f"Auditar · {canonical_stage}"
                color = "#f59e0b"
        elif "clarify" in skill or "aclarar" in skill:
            if "apply" in subaction or "remediate" in subaction or "remediar" in subaction:
                display_role = "Aclarar (Aplicar)"
                display_label = f"Aclarar (Aplicar) · {canonical_stage}"
                color = "#7c3aed"
            else:
                display_role = "Aclarar (Preguntas)"
                display_label = f"Aclarar · {canonical_stage}"
                color = "#8b5cf6"
        else:
            display_role = (
                f"{parts[0].title()} ({parts[1].title()})" if len(parts) > 2 else parts[0].title()
            )
            display_label = f"{display_role} · {canonical_stage}"
            color = "#6366f1"

        return canonical_stage, display_role, display_label, color

    # Standard format
    canonical_stage = DOC_KEY_TO_STAGE.get(raw_s.lower(), raw_s)
    base_color = STAGE_COLOR_MAP.get(canonical_stage, "#4f46e5")

    # If role contains quality gate indicators
    if "checklist" in raw_r.lower():
        if "remed" in raw_r.lower():
            display_role = "Checklist (Remediación)"
            display_label = f"Checklist (Remediar) · {canonical_stage}"
            color = "#059669"
        else:
            display_role = "Checklist (Evaluación)"
            display_label = f"Checklist · {canonical_stage}"
            color = "#10b981"
        return canonical_stage, display_role, display_label, color
    elif "audit" in raw_r.lower() or "anal" in raw_r.lower():
        if "remed" in raw_r.lower() or "apply" in raw_r.lower():
            display_role = "Auditar (Remediación)"
            display_label = f"Auditar (Remediar) · {canonical_stage}"
            color = "#d97706"
        else:
            display_role = "Auditar (Análisis)"
            display_label = f"Auditar · {canonical_stage}"
            color = "#f59e0b"
        return canonical_stage, display_role, display_label, color
    elif "aclarar" in raw_r.lower() or "clarif" in raw_r.lower():
        if "aplica" in raw_r.lower() or "apply" in raw_r.lower():
            display_role = "Aclarar (Aplicar)"
            display_label = f"Aclarar (Aplicar) · {canonical_stage}"
            color = "#7c3aed"
        else:
            display_role = "Aclarar (Preguntas)"
            display_label = f"Aclarar · {canonical_stage}"
            color = "#8b5cf6"
        return canonical_stage, display_role, display_label, color

    # Default creator / reviewer / chat assistant roles
    if not raw_r or raw_r.lower() in ("agente", "agent"):
        display_role = "Agente Creador"
        display_label = canonical_stage
    elif raw_r.lower() in ("chat assistant", "chat_assistant", "assistant", "co-piloto chat"):
        display_role = "Co-piloto Chat"
        display_label = f"Co-piloto · {canonical_stage}"
    elif raw_r.lower() in ("creador", "creator"):
        display_role = "Agente Creador"
        display_label = canonical_stage
    elif raw_r.lower() in ("revisor", "reviewer"):
        display_role = "Agente Revisor"
        display_label = f"{canonical_stage} (Revisor)"
    else:
        display_role = raw_r
        display_label = f"{raw_r} · {canonical_stage}"

    return canonical_stage, display_role, display_label, base_color


class AgentUsageItem(BaseModel):
    role: str
    stage: str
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

    if not logs:
        # Return structured zero state if project has no LLM usage logs yet
        today = datetime.now(UTC)
        trend_empty = []
        for i in range(13, -1, -1):
            dt = today - timedelta(days=i)
            trend_empty.append(
                TrendDay(
                    date=dt.strftime("%Y-%m-%d"),
                    label=dt.strftime("%d %b"),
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

    # 2. Compute KPI Totals
    total_in = sum(int(log.get("input_tokens", 0)) for log in logs)
    total_out = sum(int(log.get("output_tokens", 0)) for log in logs)
    cost_in = sum(float(log.get("input_cost", 0.0)) for log in logs)
    cost_out = sum(float(log.get("output_cost", 0.0)) for log in logs)
    total_cost = cost_in + cost_out

    active_agents = len(
        {
            normalize_telemetry_item(log.get("stage", "Transversal"), log.get("agent_role", ""))[0:2]
            for log in logs
        }
    )
    models_in_use = len({log.get("model") for log in logs if log.get("model")})

    # 3. Compute 14-day Trend
    now = datetime.now(UTC)
    fourteen_days_ago = now - timedelta(days=13)
    today_str = now.strftime("%Y-%m-%d")
    daily_buckets: dict[str, float] = {}

    # Initialize last 14 calendar days
    for i in range(14):
        day_date = (fourteen_days_ago + timedelta(days=i)).strftime("%Y-%m-%d")
        daily_buckets[day_date] = 0.0

    for log in logs:
        c_item = float(log.get("total_cost") or 0.0)
        if c_item == 0.0:
            c_item = float(log.get("input_cost", 0.0)) + float(log.get("output_cost", 0.0))

        created_raw = log.get("created_at")
        dt_str = str(created_raw)[:10] if created_raw else today_str

        if dt_str in daily_buckets:
            daily_buckets[dt_str] += c_item
        else:
            if today_str in daily_buckets:
                daily_buckets[today_str] += c_item

    trend_14d = [
        TrendDay(
            date=d_str,
            label=datetime.strptime(d_str, "%Y-%m-%d").strftime("%d %b"),
            cost=round(c_val, 6),
        )
        for d_str, c_val in sorted(daily_buckets.items())
    ]

    # 4. Compute Stage & Skill Costs (Donut Chart Data)
    stage_totals: dict[str, float] = {}
    stage_colors: dict[str, str] = {}
    for log in logs:
        stg_raw = log.get("stage", "Transversal")
        role_raw = log.get("agent_role", "")
        _, _, display_label, color = normalize_telemetry_item(stg_raw, role_raw)

        c_val = float(log.get("total_cost") or 0.0)
        if c_val == 0.0:
            c_val = float(log.get("input_cost", 0.0)) + float(log.get("output_cost", 0.0))
        stage_totals[display_label] = stage_totals.get(display_label, 0.0) + c_val
        stage_colors[display_label] = color

    stage_costs = [
        StageCostItem(
            stage=stg_name,
            cost=round(stg_cost, 6),
            color=stage_colors.get(stg_name, "#4f46e5"),
        )
        for stg_name, stg_cost in sorted(stage_totals.items(), key=lambda x: x[1], reverse=True)
    ]

    # 5. Compute Detailed Agent Breakdown (Table Data)
    # Group logs by (display_role, canonical_stage, provider, model)
    agent_grouping: dict[tuple, dict[str, Any]] = {}
    for log in logs:
        stg_raw = log.get("stage", "Transversal")
        role_raw = log.get("agent_role", "")
        canonical_stage, display_role, _, _ = normalize_telemetry_item(stg_raw, role_raw)

        key = (
            display_role,
            canonical_stage,
            log.get("provider", "openai"),
            log.get("model", "gpt-4o"),
        )
        if key not in agent_grouping:
            agent_grouping[key] = {
                "role": key[0],
                "stage": key[1],
                "provider": key[2],
                "model": key[3],
                "inputTokens": 0,
                "outputTokens": 0,
                "inputCost": 0.0,
                "outputCost": 0.0,
                "totalCost": 0.0,
            }

        grp = agent_grouping[key]
        grp["inputTokens"] += int(log.get("input_tokens", 0))
        grp["outputTokens"] += int(log.get("output_tokens", 0))
        grp["inputCost"] += float(log.get("input_cost", 0.0))
        grp["outputCost"] += float(log.get("output_cost", 0.0))
        grp["totalCost"] += float(log.get("total_cost", 0.0))

    agent_usage = [
        AgentUsageItem(
            role=v["role"],
            stage=v["stage"],
            provider=v["provider"],
            model=v["model"],
            inputTokens=v["inputTokens"],
            outputTokens=v["outputTokens"],
            inputCost=round(v["inputCost"], 4),
            outputCost=round(v["outputCost"], 4),
            totalCost=round(v["totalCost"], 4),
        )
        for v in agent_grouping.values()
    ]

    # Sort agent breakdown by total cost descending
    agent_usage.sort(key=lambda x: x.totalCost, reverse=True)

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
