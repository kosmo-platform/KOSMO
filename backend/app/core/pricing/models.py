"""Modelo ORM persistente (caché L2 en PostgreSQL) para tarifas LLM."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import JSON, DateTime, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ModelPricingRate(Base):
    """Persiste las tarifas normalizadas por proveedor/modelo como caché L2 durable."""

    __tablename__ = "model_pricing_rates"
    __table_args__ = (
        UniqueConstraint("provider", "model_id", name="uq_model_pricing_rate"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(120), nullable=False)
    input_price: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    output_price: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    cached_input_price: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    cache_write_price: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    reasoning_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    context_tiers_json: Mapped[list] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), default=list, nullable=False
    )
    source: Mapped[str] = mapped_column(String(64), default="models.dev", nullable=False)
    source_url: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
