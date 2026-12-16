from dataclasses import dataclass
from typing import Any

from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback


@dataclass(frozen=True)
class PhaseExecutionContext:
    project_id: str
    user_id: str
    access_token: str
    api_key: str
    provider: str
    model_name: str
    custom_template: str | None = None
    evaluation_listener: object = None
    status_listener: object = None
    spec_id: str | None = None
    cancelled: Any = None
    deadline: float | None = None
    reviewer_provider: str | None = None
    reviewer_model: str | None = None
    reviewer_api_key: str | None = None
    reviewer_rubric: str | None = None
    max_iterations: int = 3
    content_language: str = "es"


def create_phase_token_tracker(
    context: PhaseExecutionContext,
    stage: str,
    agent_role: str = "Creador",
) -> TokenUsageLoggerCallback:
    prov = (
        context.reviewer_provider
        if agent_role == "Revisor" and context.reviewer_provider
        else context.provider
    )
    mod = (
        context.reviewer_model
        if agent_role == "Revisor" and context.reviewer_model
        else context.model_name
    )
    return TokenUsageLoggerCallback(
        project_id=context.project_id,
        user_id=context.user_id,
        feature="phase_generation",
        stage=stage,
        agent_role=agent_role,
        provider=prov,
        model=mod,
    )
