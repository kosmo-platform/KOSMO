from __future__ import annotations

from typing import Any

from app.core.catalog.base_adapter import BaseModelAdapter
from app.core.catalog.schemas import DiscoveredModel, RequestConfig


class DeepSeekModelAdapter(BaseModelAdapter):
    provider = "deepseek"

    def build_request(self, api_key: str) -> RequestConfig:
        return RequestConfig(
            url="https://api.deepseek.com/models",
            headers={"Authorization": f"Bearer {api_key}"},
            params={},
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
            if not model_id.startswith("deepseek-"):
                continue

            lowered = model_id.lower()
            is_reasoning = any(k in lowered for k in ("reasoner", "r1", "pro"))
            models.append(
                DiscoveredModel(
                    id=model_id,
                    display_name=model_id,
                    context_window=64000,
                    is_reasoning=is_reasoning,
                )
            )

        return sorted(models, key=lambda m: m.id)
