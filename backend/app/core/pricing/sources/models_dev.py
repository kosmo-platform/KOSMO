"""Adaptador HTTP para el feed abierto de tarifas `https://models.dev/api.json`."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.core.model_metadata import PRICING_SOURCES
from app.core.pricing.base_source import BasePricingSource
from app.core.pricing.schemas import CostTier, ModelRate, PricingFetchResult, validated_price

ALLOWED_PROVIDERS = ("openai", "google", "anthropic", "deepseek")


def _validate_feed_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme == "https" and parsed.netloc:
        return url.strip()
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"):
        return url.strip()
    raise ValueError(f"URL de tarifas no permitida o insegura: {url!r}")


def _build_context_tier(provider: str, entry: dict[str, Any], threshold: int) -> CostTier | None:
    tier_input = validated_price(entry.get("input"))
    tier_output = validated_price(entry.get("output"))
    if tier_input is None or tier_output is None:
        return None
    tier_cached = validated_price(entry.get("cache_read"))
    tier_cache_write = validated_price(entry.get("cache_write"))
    tier_reasoning = validated_price(entry.get("reasoning"))
    return CostTier(
        min_input_tokens=threshold,
        input_price=tier_input,
        output_price=tier_output,
        cached_input_price=tier_cached if tier_cached is not None else tier_input,
        cache_write_price=(
            tier_cache_write
            if tier_cache_write is not None
            else (round(tier_input * 1.25, 6) if provider == "anthropic" else tier_input)
        ),
        reasoning_price=tier_reasoning,
    )


def _parse_context_tiers(provider: str, cost: dict[str, Any]) -> tuple[CostTier, ...]:
    tiers: list[CostTier] = []
    raw_tiers = cost.get("tiers")
    if isinstance(raw_tiers, list):
        for entry in raw_tiers:
            if not isinstance(entry, dict):
                continue
            tier_meta = entry.get("tier")
            if not isinstance(tier_meta, dict) or tier_meta.get("type") != "context":
                continue
            threshold = tier_meta.get("size")
            if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold <= 0:
                continue
            built = _build_context_tier(provider, entry, threshold)
            if built is not None:
                tiers.append(built)
    if not tiers and isinstance(cost.get("context_over_200k"), dict):
        built = _build_context_tier(provider, cost["context_over_200k"], 200_000)
        if built is not None:
            tiers.append(built)
    tiers.sort(key=lambda t: t.min_input_tokens)
    return tuple(tiers)


def sanitize_opencode_provider_blocks(blocks: dict[str, Any]) -> dict[str, Any]:
    """Elimina `"status": "deprecated"` para que OpenCode CLI no oculte modelos vivos en APIs oficiales."""
    if not isinstance(blocks, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for provider_key, provider_block in blocks.items():
        if not isinstance(provider_block, dict):
            continue
        raw_models = provider_block.get("models")
        if not isinstance(raw_models, dict):
            cleaned[provider_key] = dict(provider_block)
            continue
        sanitized_models: dict[str, Any] = {}
        for model_id, model_obj in raw_models.items():
            if isinstance(model_obj, dict) and model_obj.get("status") == "deprecated":
                model_copy = dict(model_obj)
                model_copy.pop("status", None)
                sanitized_models[model_id] = model_copy
            else:
                sanitized_models[model_id] = model_obj
        block_copy = dict(provider_block)
        block_copy["models"] = sanitized_models
        cleaned[provider_key] = block_copy
    return cleaned


_OPENCODE_MIN_OUTPUT_TOKENS = 16384
_OPENCODE_NICHE_ID_MARKERS = (
    "-nano",
    "nano-banana",
    "-image",
    "live-preview",
    "deep-research",
    "healthcare",
    "-daybreak-",
)
_OPENCODE_NICHE_FAMILIES = frozenset({"gemini-live", "nano", "image", "deep-research", "healthcare", "daybreak"})


def _is_opencode_codegen_candidate(clean_id: str, model_obj: dict[str, Any]) -> bool:
    """Descarta modelos sin tool-calling/texto o de nicho inadecuados para build completo."""
    if not clean_id or model_obj.get("tool_call") is not True:
        return False
    modalities = model_obj.get("modalities")
    if isinstance(modalities, dict) and isinstance(modalities.get("output"), list):
        outputs = {str(item).strip().lower() for item in modalities["output"]}
        if "text" not in outputs:
            return False

    limit = model_obj.get("limit")
    if isinstance(limit, dict):
        raw_out = limit.get("output")
        if isinstance(raw_out, (int, float)) and 0 < int(raw_out) < _OPENCODE_MIN_OUTPUT_TOKENS:
            return False

    if clean_id.startswith("daybreak-") or clean_id.endswith(("nano", "-image")):
        return False
    if any(marker in clean_id for marker in _OPENCODE_NICHE_ID_MARKERS):
        return False

    family = str(model_obj.get("family") or "").strip().lower()
    if family in _OPENCODE_NICHE_FAMILIES:
        return False
    family_tokens = set(family.split("-")) if family else set()
    return not (family_tokens & {"nano", "image", "healthcare", "daybreak"})


class ModelsDevPricingSource(BasePricingSource):
    """Descarga y normaliza tarifas por millón de tokens desde models.dev (`ETag`-aware)."""

    source_name = "models.dev"

    def __init__(self, url: str | None = None) -> None:
        self._url = url

    @staticmethod
    def parse_payload(
        payload: dict[str, Any],
        *,
        verified_at: str | None = None,
    ) -> dict[str, dict[str, ModelRate]]:
        """Convierte el JSON crudo de `models.dev/api.json` en `ModelRate` validados."""
        stamp = verified_at or datetime.now(UTC).date().isoformat()
        parsed: dict[str, dict[str, ModelRate]] = {p: {} for p in ALLOWED_PROVIDERS}

        if not isinstance(payload, dict):
            return parsed

        for provider in ALLOWED_PROVIDERS:
            provider_block = payload.get(provider)
            if not isinstance(provider_block, dict):
                continue
            raw_models = provider_block.get("models")
            if not isinstance(raw_models, dict):
                continue
            source_url = PRICING_SOURCES.get(provider, "https://models.dev")

            for model_id, model_obj in raw_models.items():
                if not isinstance(model_id, str) or not isinstance(model_obj, dict):
                    continue
                clean_id = model_id.strip().lower()
                if not clean_id:
                    continue
                cost = model_obj.get("cost")
                if not isinstance(cost, dict):
                    continue

                input_cost = validated_price(cost.get("input"))
                output_cost = validated_price(cost.get("output"))
                if input_cost is None or output_cost is None:
                    continue

                cached = validated_price(cost.get("cache_read"))
                cache_write = validated_price(cost.get("cache_write"))
                reasoning = validated_price(cost.get("reasoning"))
                default_write = round(input_cost * 1.25, 6) if provider == "anthropic" else input_cost

                limit = model_obj.get("limit") if isinstance(model_obj.get("limit"), dict) else {}
                context_window_raw = limit.get("context")
                max_output_raw = limit.get("output")
                context_window = (
                    int(context_window_raw)
                    if isinstance(context_window_raw, int)
                    and not isinstance(context_window_raw, bool)
                    and context_window_raw > 0
                    else None
                )
                max_output = (
                    int(max_output_raw)
                    if isinstance(max_output_raw, int)
                    and not isinstance(max_output_raw, bool)
                    and max_output_raw > 0
                    else None
                )

                parsed[provider][clean_id] = ModelRate(
                    provider=provider,
                    model_id=clean_id,
                    input_price=input_cost,
                    output_price=output_cost,
                    cached_input_price=cached if cached is not None else input_cost,
                    cache_write_price=cache_write if cache_write is not None else default_write,
                    reasoning_price=reasoning,
                    context_window=context_window,
                    max_output_tokens=max_output,
                    context_tiers=_parse_context_tiers(provider, cost),
                    source="models.dev",
                    source_url=source_url,
                    verified_at=stamp,
                )

        return parsed

    @staticmethod
    def parse_opencode_models(payload: dict[str, Any]) -> dict[str, frozenset[str]]:
        """Extrae dinámicamente por proveedor los modelos compatibles con OpenCode (`tool_call` + texto)."""
        parsed: dict[str, frozenset[str]] = {}
        if not isinstance(payload, dict):
            return parsed

        for provider in ALLOWED_PROVIDERS:
            provider_block = payload.get(provider)
            if not isinstance(provider_block, dict):
                continue
            raw_models = provider_block.get("models")
            if not isinstance(raw_models, dict):
                continue

            supported: set[str] = set()
            for model_id, model_obj in raw_models.items():
                if not isinstance(model_id, str) or not isinstance(model_obj, dict):
                    continue
                clean_id = model_id.strip().lower()
                if not _is_opencode_codegen_candidate(clean_id, model_obj):
                    continue
                supported.add(clean_id)
            parsed[provider] = frozenset(supported)

        return parsed

    @staticmethod
    def extract_opencode_provider_blocks(payload: dict[str, Any]) -> dict[str, Any]:
        """Conserva únicamente los bloques de proveedor útiles para la caché de OpenCode CLI."""
        if not isinstance(payload, dict):
            return {}
        kept_keys = (*ALLOWED_PROVIDERS, "opencode")
        raw_blocks = {
            key: payload[key]
            for key in kept_keys
            if isinstance(payload.get(key), dict)
        }
        return sanitize_opencode_provider_blocks(raw_blocks)

    @staticmethod
    def parse_temperature_unsupported(payload: dict[str, Any]) -> dict[str, frozenset[str]]:
        """Extrae dinámicamente por proveedor los modelos donde `models.dev` declara `temperature: false`."""
        parsed: dict[str, frozenset[str]] = {}
        if not isinstance(payload, dict):
            return parsed

        for provider in ALLOWED_PROVIDERS:
            provider_block = payload.get(provider)
            if not isinstance(provider_block, dict):
                continue
            raw_models = provider_block.get("models")
            if not isinstance(raw_models, dict):
                continue

            disabled: set[str] = set()
            for model_id, model_obj in raw_models.items():
                if not isinstance(model_id, str) or not isinstance(model_obj, dict):
                    continue
                clean_id = model_id.strip().lower()
                if clean_id and model_obj.get("temperature") is False:
                    disabled.add(clean_id)
            parsed[provider] = frozenset(disabled)

        return parsed

    def fetch(self, *, etag: str | None = None, timeout: float = 10.0) -> PricingFetchResult:
        feed_url = _validate_feed_url(self._url or settings.pricing_models_dev_url)
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip, deflate",
            "User-Agent": "kosmo-pricing/1.0",
        }
        if etag:
            headers["If-None-Match"] = etag

        response = httpx.get(
            feed_url,
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
        )
        if response.status_code == 304:
            return PricingFetchResult(rates={}, etag=etag, not_modified=True)
        response.raise_for_status()

        new_etag = response.headers.get("etag")
        stamp = datetime.now(UTC).date().isoformat()
        payload = response.json()
        rates = self.parse_payload(payload, verified_at=stamp)
        opencode_models = self.parse_opencode_models(payload)
        provider_blocks = self.extract_opencode_provider_blocks(payload)
        temperature_unsupported = self.parse_temperature_unsupported(payload)
        return PricingFetchResult(
            rates=rates,
            etag=new_etag,
            not_modified=False,
            verified_at=stamp,
            opencode_models=opencode_models,
            opencode_provider_blocks=provider_blocks,
            temperature_unsupported=temperature_unsupported,
        )
