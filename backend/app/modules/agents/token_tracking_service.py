"""
Token Tracking Service for KOSMO.

Provides real-time calculation of LLM API costs based on token usage metadata
and logs entries into the `token_usage_logs` table in Supabase.
Includes a LangChain BaseCallbackHandler to intercept model execution steps automatically.
"""

import logging
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

logger = logging.getLogger(__name__)

# Prices per 1 Million (1,000,000) tokens in USD (current catalog only)
MODEL_PRICING: dict[str, dict[str, dict[str, float]]] = {
    "deepseek": {
        "deepseek-v4-flash": {"in": 0.14, "out": 0.28},
        "deepseek-v4-pro": {"in": 0.435, "out": 0.87},
        "_default": {"in": 0.14, "out": 0.28},
    },
    "google": {
        "gemini-2.5-pro": {"in": 1.25, "out": 10.00},
        "gemini-2.5-flash": {"in": 0.30, "out": 2.50},
        "gemini-2.5-flash-lite": {"in": 0.10, "out": 0.40},
        "gemini-3.1-flash-lite": {"in": 0.25, "out": 1.50},
        "_default": {"in": 0.30, "out": 2.50},
    },
    "google_genai": {
        "gemini-2.5-pro": {"in": 1.25, "out": 10.00},
        "gemini-2.5-flash": {"in": 0.30, "out": 2.50},
        "gemini-2.5-flash-lite": {"in": 0.10, "out": 0.40},
        "gemini-3.1-flash-lite": {"in": 0.25, "out": 1.50},
        "_default": {"in": 0.30, "out": 2.50},
    },
    "openai": {
        "gpt-4o": {"in": 2.50, "out": 10.00},
        "gpt-4o-mini": {"in": 0.15, "out": 0.60},
        "o3": {"in": 2.00, "out": 8.00},
        "gpt-5-mini": {"in": 0.25, "out": 2.00},
        "_default": {"in": 2.50, "out": 10.00},
    },
    "anthropic": {
        "claude-sonnet-4-5": {"in": 3.00, "out": 15.00},
        "claude-haiku-4-5": {"in": 1.00, "out": 5.00},
        "claude-opus-4-5": {"in": 5.00, "out": 25.00},
        "claude-sonnet-5": {"in": 2.00, "out": 10.00},
        "_default": {"in": 3.00, "out": 15.00},
    },
}


def calculate_token_cost(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> dict[str, float]:
    """Calculate input, output, and total costs based on model provider pricing."""
    p_rates = MODEL_PRICING.get(provider.lower())
    if not p_rates:
        # Fallback to OpenAI default rates if provider is unknown
        p_rates = MODEL_PRICING["openai"]

    m_rates = p_rates.get(model.lower()) or p_rates.get("_default") or {"in": 2.50, "out": 10.00}

    input_cost = round((input_tokens / 1_000_000.0) * m_rates["in"], 6)
    output_cost = round((output_tokens / 1_000_000.0) * m_rates["out"], 6)
    total_cost = round(input_cost + output_cost, 6)

    return {
        "input_cost": input_cost,
        "output_cost": output_cost,
        "total_cost": total_cost,
    }


def record_token_usage(
    project_id: str,
    user_id: str,
    feature: str,
    stage: str,
    agent_role: str,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    access_token: str | None = None,
) -> dict[str, Any]:
    """
    Log token usage entry into public.token_usage_logs.
    Triggers automatic accumulation on public.projects table.
    """
    if not project_id or not user_id:
        logger.warning("Cannot log token usage: missing project_id or user_id")
        return {}

    costs = calculate_token_cost(provider, model, input_tokens, output_tokens)

    log_entry = {
        "project_id": project_id,
        "user_id": user_id,
        "feature": feature,
        "stage": stage,
        "agent_role": agent_role,
        "provider": provider.lower(),
        "model": model,
        "input_tokens": max(0, int(input_tokens)),
        "output_tokens": max(0, int(output_tokens)),
        "input_cost": costs["input_cost"],
        "output_cost": costs["output_cost"],
        "total_cost": costs["total_cost"],
    }

    try:
        import uuid

        from app.db.session import get_sync_session
        from app.modules.agents.models import TokenUsageLog

        with get_sync_session() as session:
            p_uuid = uuid.UUID(project_id)
            u_uuid = uuid.UUID(user_id)
            log = TokenUsageLog(
                project_id=p_uuid,
                user_id=u_uuid,
                feature=feature,
                stage=stage,
                agent_role=agent_role,
                provider=provider.lower(),
                model=model,
                input_tokens=max(0, int(input_tokens)),
                output_tokens=max(0, int(output_tokens)),
                input_cost=costs["input_cost"],
                output_cost=costs["output_cost"],
                total_cost=costs["total_cost"],
            )
            session.add(log)
            session.flush()
            session.refresh(log)
            return {
                "id": str(log.id),
                "project_id": str(log.project_id),
                "user_id": str(log.user_id),
                "feature": log.feature,
                "stage": log.stage,
                "agent_role": log.agent_role,
                "provider": log.provider,
                "model": log.model,
                "input_tokens": log.input_tokens,
                "output_tokens": log.output_tokens,
                "input_cost": float(log.input_cost),
                "output_cost": float(log.output_cost),
                "total_cost": float(log.total_cost),
            }
    except Exception as e:
        logger.error(f"Failed to record token usage to database: {e}")
        return log_entry


class TokenUsageLoggerCallback(BaseCallbackHandler):
    """
    LangChain Callback Handler that records token usage on LLM execution completion.
    Automatically captures prompt (input) and completion (output) tokens across agent steps.
    """

    def __init__(
        self,
        project_id: str,
        user_id: str,
        feature: str = "phase_generation",
        stage: str = "Transversal",
        agent_role: str = "Creador",
        provider: str = "openai",
        model: str = "gpt-4o",
        access_token: str | None = None,
    ):
        super().__init__()
        self.project_id = project_id
        self.user_id = user_id
        self.feature = feature
        self.stage = stage
        self.agent_role = agent_role
        self.provider = provider
        self.model = model
        self.access_token = access_token

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        """Called when an LLM finishes execution."""
        try:
            in_tokens = 0
            out_tokens = 0

            # 1. Try retrieving usage metadata from response.llm_output (standard LangChain dictionary)
            if response.llm_output and isinstance(response.llm_output, dict):
                token_usage = response.llm_output.get("token_usage") or response.llm_output.get(
                    "usage"
                )
                if isinstance(token_usage, dict):
                    in_tokens = token_usage.get("prompt_tokens") or token_usage.get(
                        "input_tokens", 0
                    )
                    out_tokens = token_usage.get("completion_tokens") or token_usage.get(
                        "output_tokens", 0
                    )

            # 2. If not found in llm_output, inspect individual generations
            if not in_tokens and not out_tokens and response.generations:
                for gen_list in response.generations:
                    for gen in gen_list:
                        msg = getattr(gen, "message", None)
                        if msg:
                            usage_meta = getattr(msg, "usage_metadata", None)
                            if usage_meta and isinstance(usage_meta, dict):
                                in_tokens += usage_meta.get("input_tokens", 0)
                                out_tokens += usage_meta.get("output_tokens", 0)

                            resp_meta = getattr(msg, "response_metadata", None)
                            if resp_meta and isinstance(resp_meta, dict):
                                tu = resp_meta.get("token_usage") or resp_meta.get("usage")
                                if isinstance(tu, dict):
                                    in_tokens += tu.get("prompt_tokens") or tu.get(
                                        "input_tokens", 0
                                    )
                                    out_tokens += tu.get("completion_tokens") or tu.get(
                                        "output_tokens", 0
                                    )

            # 3. Fallback character heuristic estimation if provider did not return token metadata
            if in_tokens == 0 and out_tokens == 0:
                # Estimate output tokens from generated text
                out_chars = 0
                if response.generations:
                    for gen_list in response.generations:
                        for gen in gen_list:
                            txt = getattr(gen, "text", "") or ""
                            msg = getattr(gen, "message", None)
                            if msg and hasattr(msg, "content"):
                                txt = msg.content if isinstance(msg.content, str) else str(msg.content)
                            out_chars += len(txt)
                out_tokens = max(10, out_chars // 4)
                in_tokens = max(50, out_tokens * 2)

            if in_tokens > 0 or out_tokens > 0:
                record_token_usage(
                    project_id=self.project_id,
                    user_id=self.user_id,
                    feature=self.feature,
                    stage=self.stage,
                    agent_role=self.agent_role,
                    provider=self.provider,
                    model=self.model,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    access_token=self.access_token,
                )
        except Exception as e:
            logger.error(f"Error in TokenUsageLoggerCallback on_llm_end: {e}")
