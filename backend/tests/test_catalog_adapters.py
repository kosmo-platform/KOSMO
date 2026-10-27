from unittest.mock import MagicMock, patch

from app.core.catalog import (
    ProviderCatalogService,
    get_model_adapter,
)
from app.core.catalog.adapters import (
    AnthropicModelAdapter,
    DeepSeekModelAdapter,
    GoogleModelAdapter,
    OpenAIModelAdapter,
)


def test_openai_adapter_filtering():
    adapter = OpenAIModelAdapter()
    sample_payload = {
        "object": "list",
        "data": [
            {"id": "gpt-4o", "created": 123},
            {"id": "gpt-4o-mini", "created": 124},
            {"id": "o3-mini", "created": 125},
            {"id": "text-embedding-3-small", "created": 126},
            {"id": "tts-1", "created": 127},
            {"id": "whisper-1", "created": 128},
            {"id": "dall-e-3", "created": 129},
            {"id": "gpt-4o-transcribe", "created": 130},
            {"id": "gpt-4o-transcribe-diarize", "created": 131},
            {"id": "chatgpt-image-latest", "created": 132},
            {"id": "gpt-4-0314", "created": 133},
        ],
    }
    models = adapter.parse_models(sample_payload)
    ids = [m.id for m in models]
    assert "gpt-4o" in ids
    assert "gpt-4o-mini" in ids
    assert "o3-mini" in ids
    assert "text-embedding-3-small" not in ids
    assert "tts-1" not in ids
    assert "whisper-1" not in ids
    assert "dall-e-3" not in ids
    assert "gpt-4o-transcribe" not in ids
    assert "gpt-4o-transcribe-diarize" not in ids
    assert "chatgpt-image-latest" not in ids
    assert "gpt-4-0314" not in ids


def test_google_adapter_filtering():
    adapter = GoogleModelAdapter()
    sample_payload = {
        "models": [
            {
                "name": "models/gemini-2.0-flash",
                "displayName": "Gemini 2.0 Flash",
                "supportedGenerationMethods": ["generateContent", "countTokens"],
            },
            {
                "name": "models/text-embedding-004",
                "displayName": "Embedding 004",
                "supportedGenerationMethods": ["embedContent"],
            },
            {
                "name": "models/imagen-3.0",
                "displayName": "Imagen 3",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-1.0-pro",
                "displayName": "Gemini 1.0 Pro",
                "supportedGenerationMethods": ["generateContent"],
            },
            {
                "name": "models/gemini-1.5-flash-001",
                "displayName": "Gemini 1.5 Flash 001",
                "supportedGenerationMethods": ["generateContent"],
            },
        ]
    }
    models = adapter.parse_models(sample_payload)
    ids = [m.id for m in models]
    assert "gemini-2.0-flash" in ids
    assert "text-embedding-004" not in ids
    assert "imagen-3.0" not in ids
    assert "gemini-1.0-pro" not in ids
    assert "gemini-1.5-flash-001" not in ids


def test_anthropic_adapter_filtering():
    adapter = AnthropicModelAdapter()
    sample_payload = {
        "data": [
            {"id": "claude-3-7-sonnet-20250219", "display_name": "Claude 3.7 Sonnet"},
            {"id": "claude-3-5-haiku-20241022", "display_name": "Claude 3.5 Haiku"},
            {"id": "other-model", "display_name": "Other"},
        ]
    }
    models = adapter.parse_models(sample_payload)
    ids = [m.id for m in models]
    assert "claude-3-7-sonnet-20250219" in ids
    assert "claude-3-5-haiku-20241022" in ids
    assert "other-model" not in ids


def test_deepseek_adapter_filtering():
    adapter = DeepSeekModelAdapter()
    sample_payload = {
        "data": [
            {"id": "deepseek-chat"},
            {"id": "deepseek-reasoner"},
            {"id": "gpt-fake"},
        ]
    }
    models = adapter.parse_models(sample_payload)
    ids = [m.id for m in models]
    assert "deepseek-chat" in ids
    assert "deepseek-reasoner" in ids
    assert "gpt-fake" not in ids


def test_adapter_registry():
    assert get_model_adapter("openai") is not None
    assert get_model_adapter("google") is not None
    assert get_model_adapter("anthropic") is not None
    assert get_model_adapter("deepseek") is not None
    assert get_model_adapter("unknown_provider") is None


def test_provider_catalog_service_dynamic():
    fake_model = MagicMock(
        provider="openai",
        model_id="gpt-4o",
        display_name="gpt-4o",
        context_window=128000,
        is_reasoning=False,
        is_active=True,
    )
    mock_session = MagicMock()
    mock_session.scalars.return_value.all.return_value = [fake_model]

    with patch("app.core.catalog.service.get_sync_session") as mock_ctx:
        mock_ctx.return_value.__enter__.return_value = mock_session
        catalog = ProviderCatalogService.get_catalog()
        assert "openai" in catalog
        assert "gpt-4o" in catalog["openai"]["models"]
        assert ProviderCatalogService.resolve_model("openai", "") == "gpt-4o"
        assert ProviderCatalogService.resolve_model("openai", "custom-model") == "custom-model"
