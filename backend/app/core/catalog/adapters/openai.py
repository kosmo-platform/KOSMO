from __future__ import annotations

import re
from typing import Any

from app.core.catalog.base_adapter import BaseModelAdapter
from app.core.catalog.schemas import DiscoveredModel, RequestConfig

_OPENAI_CHAT_MODEL_RE = re.compile(r"^(?:gpt-[4-9]\d*|gpt-\d{2,}|o[1-9]\d*|chatgpt-)")
_OPENAI_REASONING_PREFIX_RE = re.compile(r"^(?:o[1-9]\d*|gpt-[5-9]\d*|gpt-\d{2,})")


class OpenAIModelAdapter(BaseModelAdapter):
    provider = "openai"

    def build_request(self, api_key: str) -> RequestConfig:
        return RequestConfig(
            url="https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
            params={},
        )

    def parse_models(self, payload: dict[str, Any]) -> list[DiscoveredModel]:
        data = payload.get("data", [])
        if not isinstance(data, list):
            return []

        excluded_substrings = (
            "embedding",
            "tts",
            "whisper",
            "dall-e",
            "moderation",
            "realtime",
            "audio",
            "babbage",
            "davinci",
            "search",
            "similarity",
            "transcribe",
            "diarize",
            "image",
            "preview-search",
            "0314",
        )
        models: list[DiscoveredModel] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            if not model_id:
                continue

            lowered = model_id.lower()
            if _OPENAI_CHAT_MODEL_RE.match(lowered) and not any(
                token in lowered for token in excluded_substrings
            ):
                is_reasoning = bool(_OPENAI_REASONING_PREFIX_RE.match(lowered)) and (
                    "chat-latest" not in lowered
                )
                context = 200000 if is_reasoning else 128000
                models.append(
                    DiscoveredModel(
                        id=model_id,
                        display_name=model_id,
                        context_window=context,
                        is_reasoning=is_reasoning,
                    )
                )

        return sorted(models, key=lambda m: m.id)
