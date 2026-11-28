"""
Token Tracking Service for KOSMO.

Provides real-time calculation of LLM API costs based on token usage metadata
and logs entries into the `token_usage_logs` table in PostgreSQL.
Includes a LangChain BaseCallbackHandler to intercept model execution steps automatically.
"""

import logging
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from app.core.model_metadata import MODEL_METADATA
from app.core.pricing import PricingCatalogService

logger = logging.getLogger(__name__)

_STATIC_DEFAULT_MODELS = {
    "openai": "gpt-4o",
    "google": "gemini-2.5-flash",
    "anthropic": "claude-sonnet-4-5",
    "deepseek": "deepseek-flash",
}


def _resolve_default_pricing(provider: str, models: dict) -> dict[str, float]:
    dm = _STATIC_DEFAULT_MODELS.get(provider, "")
    if dm in models and isinstance(models[dm], dict):
        return {
            "in": float(models[dm].get("input_price", 0.0)),
            "out": float(models[dm].get("output_price", 0.0)),
        }
    for item in models.values():
        if isinstance(item, dict) and "input_price" in item:
            return {
                "in": float(item.get("input_price", 0.0)),
                "out": float(item.get("output_price", 0.0)),
            }
    return {"in": 0.0, "out": 0.0}

# Compatibility export; rates and selector metadata share one source of truth.
MODEL_PRICING = {
    provider: {
        **{
            model: {
                "in": float(item.get("input_price", 0.0)),
                "out": float(item.get("output_price", 0.0)),
            }
            for model, item in models.items()
            if isinstance(item, dict)
        },
        "_default": _resolve_default_pricing(provider, models),
    }
    for provider, models in MODEL_METADATA.items()
}
MODEL_PRICING["google_genai"] = MODEL_PRICING["google"]


def calculate_token_cost(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    cached_input_tokens: int = 0,
    cache_creation_tokens: int = 0,
    reasoning_tokens: int = 0,
    allow_miss_refresh: bool = True,
    round_result: bool = True,
) -> dict[str, float]:
    """Calcula el costo USD usando `PricingCatalogService` (`models.dev` + fallback estático)."""
    rate = PricingCatalogService.get_rate(provider, model, allow_miss_refresh=allow_miss_refresh)
    if rate is None:
        logger.warning("No verified token tariff available for %s/%s", provider, model)
        return {"input_cost": 0.0, "output_cost": 0.0, "total_cost": 0.0}

    tokens_in = max(0, int(input_tokens))
    tokens_out = max(0, int(output_tokens))
    tokens_reasoning = max(0, int(reasoning_tokens))
    cached = min(tokens_in, max(0, int(cached_input_tokens)))
    created = min(tokens_in - cached, max(0, int(cache_creation_tokens)))

    in_rate = rate.input_price
    out_rate = rate.output_price
    cache_rate = rate.cached_input_price
    create_rate = rate.cache_write_price
    reason_rate = rate.reasoning_price if rate.reasoning_price is not None else out_rate

    for tier in rate.context_tiers:
        if tokens_in > tier.min_input_tokens:
            in_rate = tier.input_price
            out_rate = tier.output_price
            cache_rate = tier.cached_input_price
            create_rate = tier.cache_write_price
            reason_rate = tier.reasoning_price if tier.reasoning_price is not None else out_rate

    uncached_in = tokens_in - cached - created
    raw_input_cost = (uncached_in * in_rate + cached * cache_rate + created * create_rate) / 1_000_000
    raw_output_cost = (tokens_out * out_rate + tokens_reasoning * reason_rate) / 1_000_000
    if not round_result:
        return {
            "input_cost": raw_input_cost,
            "output_cost": raw_output_cost,
            "total_cost": raw_input_cost + raw_output_cost,
        }
    input_cost = round(raw_input_cost, 6)
    output_cost = round(raw_output_cost, 6)
    return {
        "input_cost": input_cost,
        "output_cost": output_cost,
        "total_cost": round(input_cost + output_cost, 6),
    }


def extract_message_usage(message: Any) -> dict[str, int]:
    """Read one authoritative metadata representation, never add duplicate copies."""
    usage = getattr(message, "usage_metadata", None)
    if isinstance(usage, dict) and ("input_tokens" in usage or "output_tokens" in usage):
        details = usage.get("input_token_details") or {}
        out_details = usage.get("output_token_details") or {}
        return {
            "input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "cached_input_tokens": int(details.get("cache_read") or 0),
            "cache_creation_tokens": int(details.get("cache_creation") or 0),
            "reasoning_tokens": int(out_details.get("reasoning") or 0),
        }
    metadata = getattr(message, "response_metadata", None) or {}
    usage = metadata.get("token_usage") or metadata.get("usage") or {}
    return extract_raw_usage(usage)


def extract_raw_usage(usage: dict) -> dict[str, int]:
    cached = usage.get("prompt_cache_hit_tokens") or usage.get("cache_read_input_tokens") or (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    created = usage.get("cache_creation_input_tokens") or 0
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    inputs = usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0
    # Anthropic raw input_tokens excludes cached reads and cache writes.
    if "cache_read_input_tokens" in usage or "cache_creation_input_tokens" in usage:
        inputs += cached + created
    return {
        "input_tokens": int(inputs),
        "output_tokens": int(usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0),
        "cached_input_tokens": int(cached),
        "cache_creation_tokens": int(created),
        "reasoning_tokens": int(reasoning),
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
    *,
    cached_input_tokens: int = 0,
    cache_creation_tokens: int = 0,
    reasoning_tokens: int = 0,
    precalculated_costs: dict[str, float] | None = None,
) -> dict[str, Any]:
    """
    Log token usage entry into public.token_usage_logs.
    Triggers automatic accumulation on public.projects table.
    """
    if not project_id or not user_id:
        logger.warning("Cannot log token usage: missing project_id or user_id")
        return {}

    if precalculated_costs is not None:
        in_c = round(max(0.0, float(precalculated_costs.get("input_cost") or 0.0)), 6)
        out_c = round(max(0.0, float(precalculated_costs.get("output_cost") or 0.0)), 6)
        tot_c = round(max(in_c + out_c, float(precalculated_costs.get("total_cost") or 0.0)), 6)
        costs = {"input_cost": in_c, "output_cost": out_c, "total_cost": tot_c}
    else:
        non_reasoning_out = max(0, int(output_tokens) - max(0, int(reasoning_tokens))) if reasoning_tokens else int(output_tokens)
        costs = calculate_token_cost(
            provider,
            model,
            input_tokens,
            non_reasoning_out,
            cached_input_tokens=cached_input_tokens,
            cache_creation_tokens=cache_creation_tokens,
            reasoning_tokens=reasoning_tokens,
        )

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
            in_tokens = out_tokens = cached = created = reasoning = 0
            raw = (response.llm_output or {}).get("token_usage") or (response.llm_output or {}).get("usage")
            if isinstance(raw, dict) and raw:
                usage = extract_raw_usage(raw)
                in_tokens, out_tokens = usage["input_tokens"], usage["output_tokens"]
                cached, created = usage["cached_input_tokens"], usage["cache_creation_tokens"]
                reasoning = usage["reasoning_tokens"]
            elif response.generations:
                for group in response.generations:
                    for generation in group:
                        message = getattr(generation, "message", None)
                        if message is not None:
                            usage = extract_message_usage(message)
                            in_tokens += usage["input_tokens"]
                            out_tokens += usage["output_tokens"]
                            cached += usage["cached_input_tokens"]
                            created += usage["cache_creation_tokens"]
                            reasoning += usage["reasoning_tokens"]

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
                    cached_input_tokens=cached,
                    cache_creation_tokens=created,
                    reasoning_tokens=reasoning,
                )
        except Exception as e:
            logger.error(f"Error in TokenUsageLoggerCallback on_llm_end: {e}")
