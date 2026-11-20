"""Adaptador offline garantizado a partir de `app.core.model_metadata.MODEL_METADATA`."""
from __future__ import annotations

from app.core.model_metadata import MODEL_METADATA, PRICING_SOURCES, PRICING_VERIFIED_AT
from app.core.pricing.base_source import BasePricingSource
from app.core.pricing.schemas import CostTier, ModelRate, PricingFetchResult


class StaticFallbackSource(BasePricingSource):
    """Expone las tarifas verificadas embebidas como último respaldo sin conectividad."""

    source_name = "static"

    def fetch(self, *, etag: str | None = None, timeout: float = 10.0) -> PricingFetchResult:
        del etag, timeout
        rates: dict[str, dict[str, ModelRate]] = {}
        for provider, models in MODEL_METADATA.items():
            p_map: dict[str, ModelRate] = {}
            source_url = PRICING_SOURCES.get(provider, "")
            for model_id, item in models.items():
                if not isinstance(item, dict):
                    continue
                inp = float(item.get("input_price", 0.0))
                out = float(item.get("output_price", 0.0))
                cached = float(item.get("cached_input_price", inp))
                cache_write = round(inp * 1.25, 6) if provider == "anthropic" else inp
                tiers: tuple[CostTier, ...] = ()
                threshold = item.get("long_context_threshold")
                if isinstance(threshold, int) and threshold > 0:
                    l_in = float(item.get("long_input_price", inp))
                    l_out = float(item.get("long_output_price", out))
                    l_cached = float(item.get("long_cached_input_price", cached))
                    l_write = round(l_in * 1.25, 6) if provider == "anthropic" else l_in
                    tiers = (
                        CostTier(
                            min_input_tokens=threshold,
                            input_price=l_in,
                            output_price=l_out,
                            cached_input_price=l_cached,
                            cache_write_price=l_write,
                        ),
                    )
                p_map[model_id] = ModelRate(
                    provider=provider,
                    model_id=model_id,
                    input_price=inp,
                    output_price=out,
                    cached_input_price=cached,
                    cache_write_price=cache_write,
                    context_tiers=tiers,
                    source="static",
                    source_url=source_url,
                    verified_at=str(item.get("verified_at") or PRICING_VERIFIED_AT),
                    alias_for=item.get("alias_for"),
                )
            rates[provider] = p_map
        return PricingFetchResult(rates=rates, verified_at=PRICING_VERIFIED_AT)
