from types import SimpleNamespace
from unittest.mock import patch

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from app.core.pricing import PricingCatalogService
from app.core.provider_catalog import LLM_PROVIDERS, catalog_public
from app.modules.agents.token_tracking_service import (
    TokenUsageLoggerCallback,
    calculate_token_cost,
    extract_message_usage,
)


@pytest.fixture(autouse=True)
def _clean_pricing_cache():
    PricingCatalogService.reset_cache()
    yield
    PricingCatalogService.reset_cache()


def test_catalog_structure_and_model_details():
    catalog = catalog_public()
    for provider in LLM_PROVIDERS:
        assert provider in catalog
        entry = catalog[provider]
        assert isinstance(entry.get("models"), list)
        assert isinstance(entry.get("model_details"), dict)
        assert set(entry.get("models", [])) == set(entry.get("model_details", {}).keys())


def test_deepseek_legacy_alias_uses_new_rates():
    old = calculate_token_cost("deepseek", "deepseek-v4-flash", 1_000_000, 1_000_000)
    assert old == calculate_token_cost("deepseek", "deepseek-flash", 1_000_000, 1_000_000)
    assert old["total_cost"] == 1.50


def test_cached_tokens_are_charged_once_at_discounted_rate():
    cost = calculate_token_cost("openai", "gpt-4o", 1_000_000, 100_000, cached_input_tokens=600_000)
    assert cost["input_cost"] == 1.75
    assert cost["total_cost"] == 2.75


def test_gemini_long_context_boundary_changes_entire_request_rate():
    assert calculate_token_cost("google", "gemini-2.5-pro", 200_000, 100_000)["total_cost"] == 1.25
    assert calculate_token_cost("google_genai", "gemini-2.5-pro", 200_001, 100_000)["total_cost"] == pytest.approx(2.0000025, abs=0.000001)


def test_usage_metadata_and_response_metadata_are_alternatives():
    message = AIMessage(content="Result", usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}, response_metadata={"token_usage": {"prompt_tokens": 100, "completion_tokens": 20}})
    result = LLMResult(generations=[[ChatGeneration(message=message)]])
    with patch("app.modules.agents.token_tracking_service.record_token_usage") as record:
        TokenUsageLoggerCallback("project", "user", provider="openai", model="gpt-4o").on_llm_end(result)
        assert record.call_count == 1
        assert record.call_args.kwargs["input_tokens"] == 100
        assert record.call_args.kwargs["output_tokens"] == 20


def test_raw_anthropic_cache_tokens_and_normalized_usage_agree():
    raw = SimpleNamespace(response_metadata={"usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 40, "cache_creation_input_tokens": 60}})
    normalized = SimpleNamespace(usage_metadata={"input_tokens": 200, "output_tokens": 20, "input_token_details": {"cache_read": 40, "cache_creation": 60}})
    assert extract_message_usage(raw) == extract_message_usage(normalized)


def test_unknown_provider_is_never_billed_at_another_providers_rate():
    assert calculate_token_cost("unknown", "unknown", 1_000_000, 1_000_000)["total_cost"] == 0
    assert calculate_token_cost("openai", "not-in-catalog", 1_000_000, 1_000_000)["total_cost"] == 0


def test_invalid_token_counts_cannot_create_negative_cost():
    assert calculate_token_cost("openai", "gpt-4o", -10, -20)["total_cost"] == 0
