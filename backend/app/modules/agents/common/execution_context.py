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

    @classmethod
    def create_or_resolve(
        cls,
        context_or_project_id: Any = None,
        user_id: str = "",
        access_token: str = "",
        api_key: str = "",
        provider: str = "openai",
        model_name: str = "gpt-4o",
        custom_template: str | None = None,
        evaluation_listener: object = None,
        status_listener: object = None,
        spec_id: str | None = None,
        cancelled: Any = None,
        deadline: float | None = None,
        *,
        project_id: str | None = None,
        event_callback: object = None,
        **kwargs: Any,
    ) -> "PhaseExecutionContext":
        if isinstance(context_or_project_id, cls):
            return context_or_project_id
        resolved_pid = project_id if project_id is not None else context_or_project_id
        listener = status_listener or kwargs.get("on_status") or event_callback
        eval_listener = (
            evaluation_listener
            or kwargs.get("on_evaluation")
            or kwargs.get("on_eval")
            or event_callback
        )
        template = custom_template or kwargs.get("system_prompt")
        resolved_cancelled = cancelled if cancelled is not None else kwargs.get("cancelled")
        resolved_deadline = deadline if deadline is not None else kwargs.get("deadline")
        return cls(
            project_id=str(resolved_pid or ""),
            user_id=user_id,
            access_token=access_token,
            api_key=api_key,
            provider=provider,
            model_name=model_name,
            custom_template=template,
            evaluation_listener=eval_listener,
            status_listener=listener,
            spec_id=spec_id,
            cancelled=resolved_cancelled,
            deadline=resolved_deadline,
        )


def create_phase_token_tracker(
    context: PhaseExecutionContext,
    stage: str,
    agent_role: str = "Creador",
) -> TokenUsageLoggerCallback:
    return TokenUsageLoggerCallback(
        project_id=context.project_id,
        user_id=context.user_id,
        feature="phase_generation",
        stage=stage,
        agent_role=agent_role,
        provider=context.provider,
        model=context.model_name,
        access_token=context.access_token,
    )
