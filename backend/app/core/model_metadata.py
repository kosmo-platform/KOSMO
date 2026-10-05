"""Text API rates in USD per million tokens, checked against first-party docs.

Capability tiers are KOSMO guidance for task selection, not benchmark rankings.
DeepSeek uses peak prices as a conservative estimate; off-peak and cache rates
are shown separately. Historical usage rows retain their recorded costs.
"""

PRICING_VERIFIED_AT = "2026-10-04"
PRICING_SOURCES = {
    "openai": "https://developers.openai.com/api/docs/pricing",
    "google": "https://ai.google.dev/gemini-api/docs/pricing",
    "anthropic": "https://platform.claude.com/docs/en/about-claude/pricing",
    "deepseek": "https://api-docs.deepseek.com/quick_start/pricing",
}


def _model(tier: str, input_price: float, output_price: float, cached: float, **extra) -> dict:
    return {
        "tier": tier,
        "input_price": input_price,
        "output_price": output_price,
        "cached_input_price": cached,
        "verified_at": PRICING_VERIFIED_AT,
        **extra,
    }


MODEL_METADATA = {
    "openai": {
        "gpt-4o": _model("balanced", 2.50, 10.00, 1.25),
        "gpt-4o-mini": _model("basic", 0.15, 0.60, 0.075),
        "o3": _model("advanced", 2.00, 8.00, 0.50),
        "gpt-5-mini": _model("balanced", 0.25, 2.00, 0.025),
    },
    "google": {
        "gemini-2.5-pro": _model(
            "advanced", 1.25, 10.00, 0.125,
            long_context_threshold=200_000, long_input_price=2.50,
            long_output_price=15.00, long_cached_input_price=0.25,
        ),
        "gemini-2.5-flash": _model("balanced", 0.30, 2.50, 0.03),
        "gemini-2.5-flash-lite": _model("basic", 0.10, 0.40, 0.01),
        "gemini-3.1-flash-lite": _model("basic", 0.25, 1.50, 0.025),
    },
    "anthropic": {
        "claude-sonnet-4-5": _model("balanced", 3.00, 15.00, 0.30),
        "claude-haiku-4-5": _model("basic", 1.00, 5.00, 0.10),
        "claude-opus-4-5": _model("advanced", 5.00, 25.00, 0.50),
        "claude-sonnet-5": _model("advanced", 2.00, 10.00, 0.20),
    },
    "deepseek": {
        "deepseek-flash": _model(
            "balanced", 0.30, 1.20, 0.006,
            off_peak_input_price=0.15, off_peak_output_price=0.60,
            off_peak_cached_input_price=0.003,
        ),
        "deepseek-v4-pro": _model(
            "advanced", 1.32, 3.96, 0.044,
            off_peak_input_price=0.66, off_peak_output_price=1.98,
            off_peak_cached_input_price=0.022,
        ),
    },
}
# Official compatibility alias: do not invalidate existing user selections.
MODEL_METADATA["deepseek"]["deepseek-v4-flash"] = {
    **MODEL_METADATA["deepseek"]["deepseek-flash"], "alias_for": "deepseek-flash",
}


def model_metadata_for(provider: str) -> dict[str, dict]:
    return {
        model: {**details, "source_url": PRICING_SOURCES[provider]}
        for model, details in MODEL_METADATA.get(provider, {}).items()
    }
