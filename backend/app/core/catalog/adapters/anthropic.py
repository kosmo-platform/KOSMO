from __future__ import annotations

from typing import Any

from app.core.catalog.base_adapter import BaseModelAdapter
from app.core.catalog.schemas import DiscoveredModel, RequestConfig


class AnthropicModelAdapter(BaseModelAdapter):
    provider = "anthropic"

    def build_request(self, api_key: str) -> RequestConfig:
        return RequestConfig(
            url="https://api.anthropic.com/v1/models",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
            params={"limit": 100},
        )

    def parse_models(self, payload: dict[str, Any]) -> list[DiscoveredModel]:
        raw_data = payload.get("data", [])
        if not isinstance(raw_data, list):
            return []

        models: list[DiscoveredModel] = []
        for item in raw_data:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            if not model_id.startswith("claude-"):
                continue

            display_name = str(item.get("display_name") or model_id)
            is_reasoning = "3-7" in model_id or "opus" in model_id

            models.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=display_name,
                    context_window=200000,
                    is_reasoning=is_reasoning,
                )
            )

        return sorted(models, key=lambda m: m.id)
