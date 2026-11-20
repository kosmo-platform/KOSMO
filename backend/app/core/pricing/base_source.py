"""Interfaz abstracta (Patrón Strategy) para orígenes de tarifas LLM."""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.core.pricing.schemas import PricingFetchResult


class BasePricingSource(ABC):
    """Contrato común para fuentes externas o locales de tarifas por token."""

    source_name: str

    @abstractmethod
    def fetch(self, *, etag: str | None = None, timeout: float = 10.0) -> PricingFetchResult:
        """Obtiene el mapa `{provider: {model_id: ModelRate}}` o indica `304 Not Modified`."""
