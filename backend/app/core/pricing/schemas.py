"""DTOs inmutables y validación estricta de tarifas LLM (USD por millón de tokens)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

MAX_PRICE_PER_MILLION = 10_000.0


def validated_price(value: Any) -> float | None:
    """Valida una tarifa numérica no booleana, finita y acotada por millón de tokens."""
    if value is None or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric) or numeric < 0.0 or numeric > MAX_PRICE_PER_MILLION:
        return None
    return round(numeric, 6)


@dataclass(frozen=True)
class CostTier:
    """Tramo de tarifa por contexto largo (cuando la entrada supera `min_input_tokens`)."""

    min_input_tokens: int
    input_price: float
    output_price: float
    cached_input_price: float
    cache_write_price: float
    reasoning_price: float | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "min_input_tokens": self.min_input_tokens,
            "input_price": self.input_price,
            "output_price": self.output_price,
            "cached_input_price": self.cached_input_price,
            "cache_write_price": self.cache_write_price,
        }
        if self.reasoning_price is not None:
            data["reasoning_price"] = self.reasoning_price
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CostTier | None:
        threshold = raw.get("min_input_tokens")
        if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold <= 0:
            return None
        input_cost = validated_price(raw.get("input_price"))
        output_cost = validated_price(raw.get("output_price"))
        if input_cost is None or output_cost is None:
            return None
        cached = validated_price(raw.get("cached_input_price"))
        cache_write = validated_price(raw.get("cache_write_price"))
        reasoning = validated_price(raw.get("reasoning_price"))
        return cls(
            min_input_tokens=threshold,
            input_price=input_cost,
            output_price=output_cost,
            cached_input_price=cached if cached is not None else input_cost,
            cache_write_price=cache_write if cache_write is not None else input_cost,
            reasoning_price=reasoning,
        )


@dataclass(frozen=True)
class ModelRate:
    """Tarifa normalizada en USD por millón de tokens para un modelo LLM."""

    provider: str
    model_id: str
    input_price: float
    output_price: float
    cached_input_price: float
    cache_write_price: float
    reasoning_price: float | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    context_tiers: tuple[CostTier, ...] = ()
    source: str = "models.dev"
    source_url: str = ""
    verified_at: str = ""
    alias_for: str | None = None

    @property
    def first_long_tier(self) -> CostTier | None:
        return self.context_tiers[0] if self.context_tiers else None

    def to_model_details(self) -> dict[str, Any]:
        """Serializa los campos compatibles con `ModelDetails` del frontend."""
        details: dict[str, Any] = {
            "input_price": self.input_price,
            "output_price": self.output_price,
            "cached_input_price": self.cached_input_price,
            "cache_write_price": self.cache_write_price,
            "pricing_source": self.source,
        }
        if self.reasoning_price is not None:
            details["reasoning_price"] = self.reasoning_price
        if self.verified_at:
            details["verified_at"] = self.verified_at
        if self.source_url:
            details["source_url"] = self.source_url
        if self.alias_for:
            details["alias_for"] = self.alias_for
        first_tier = self.first_long_tier
        if first_tier is not None:
            details["long_context_threshold"] = first_tier.min_input_tokens
            details["long_input_price"] = first_tier.input_price
            details["long_output_price"] = first_tier.output_price
        return details


@dataclass(frozen=True)
class PricingFetchResult:
    """Resultado de una consulta a un origen externo de tarifas."""

    rates: dict[str, dict[str, ModelRate]]
    etag: str | None = None
    not_modified: bool = False
    verified_at: str = ""
    opencode_models: dict[str, frozenset[str]] | None = None
    opencode_provider_blocks: dict[str, Any] | None = None
    temperature_unsupported: dict[str, frozenset[str]] | None = None
