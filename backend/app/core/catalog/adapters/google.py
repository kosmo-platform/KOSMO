from __future__ import annotations

from typing import Any

from app.core.catalog.base_adapter import BaseModelAdapter
from app.core.catalog.schemas import DiscoveredModel, RequestConfig


class GoogleModelAdapter(BaseModelAdapter):
    provider = "google"

    def build_request(self, api_key: str) -> RequestConfig:
        return RequestConfig(
            url="https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            params={"pageSize": 100},
        )

    def parse_models(self, payload: dict[str, Any]) -> list[DiscoveredModel]:
        raw_models = payload.get("models", [])
        if not isinstance(raw_models, list):
            return []

        models: list[DiscoveredModel] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods", [])
            if not isinstance(methods, list) or "generateContent" not in methods:
                continue

            raw_name = str(item.get("name") or "").strip()
            clean_id = raw_name.removeprefix("models/").strip()
            clean_lower = clean_id.lower()
            if (
                not clean_id
                or clean_lower.startswith(("imagen-", "gemini-1.0", "lyria-", "veo-", "deep-research-"))
                or clean_lower.endswith(("-001", "-image", "-tts"))
                or "-image-" in clean_lower
                or "-tts-" in clean_lower
            ):
                continue

            display_name = str(item.get("displayName") or clean_id)
            input_limit = item.get("inputTokenLimit")
            context = int(input_limit) if isinstance(input_limit, int | float) else 1048576
            is_reasoning = "pro" in clean_lower or "thinking" in clean_lower

            models.append(
                DiscoveredModel(
                    id=clean_id,
                    display_name=display_name,
                    context_window=context,
                    is_reasoning=is_reasoning,
                )
            )

        return sorted(models, key=lambda m: m.id)

    def next_page_params(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        token = str(payload.get("nextPageToken") or "").strip() if isinstance(payload, dict) else ""
        if not token:
            return None
        return {"pageSize": 100, "pageToken": token}
