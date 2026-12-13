from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.catalog.service import ProviderCatalogService
from app.core.provider_catalog import LLM_PROVIDERS
from app.main import app
from app.modules.agents.llm_errors import _detect_provider
from app.modules.providers.schemas import ProviderCatalogEntrySchema


def test_providers_catalog_endpoint_served_by_providers_router():
    route = next(
        (r for r in app.routes if getattr(r, "path", None) == "/api/v1/providers/catalog"),
        None,
    )
    assert route is not None
    assert route.endpoint.__module__ == "app.modules.providers.router"

    with TestClient(app) as client:
        response = client.get("/api/v1/providers/catalog")

    assert response.status_code == 200
    payload = response.json()
    for key in LLM_PROVIDERS:
        assert key in payload
        parsed = ProviderCatalogEntrySchema.model_validate(payload[key])
        assert parsed.is_llm is True
        assert parsed.billing_url.startswith("https://")
        assert parsed.key_url.startswith("https://")

    assert "github" in payload
    assert payload["github"]["is_llm"] is False


def test_llm_providers_derived_from_default_catalog():
    default_catalog = ProviderCatalogService.get_default_catalog()
    expected = tuple(
        k for k, v in default_catalog.items() if bool(v.get("is_llm", k != "github"))
    )
    assert ProviderCatalogService.get_llm_providers() == expected
    assert expected == LLM_PROVIDERS
    assert "github" not in LLM_PROVIDERS


def test_llm_errors_detects_provider_metadata_from_catalog():
    provider, label, billing_url = _detect_provider("google_genai", "")
    assert provider == "google_genai"
    assert label == "Google (Gemini)"
    assert billing_url == "https://aistudio.google.com"

    fake_catalog = {
        "customllm": {
            "label": "Custom LLM",
            "billing_url": "https://billing.customllm.test",
            "is_llm": True,
        }
    }
    with patch.object(ProviderCatalogService, "get_default_catalog", return_value=fake_catalog):
        c_provider, c_label, c_billing = _detect_provider("", "Error from customllm gateway")
    assert c_provider == "customllm"
    assert c_label == "Custom LLM"
    assert c_billing == "https://billing.customllm.test"
