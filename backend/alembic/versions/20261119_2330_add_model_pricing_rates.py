"""Tabla de caché persistente de tarifas LLM (model_pricing_rates).

Revision ID: 20261119_2330
Revises: 20261111_2030
Create Date: 2026-11-19 23:30:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261119_2330"
down_revision: str | None = "20261111_2030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "model_pricing_rates" in inspector.get_table_names():
        return

    uuid_type = (
        postgresql.UUID(as_uuid=True)
        if bind.dialect.name == "postgresql"
        else sa.String(36)
    )
    op.create_table(
        "model_pricing_rates",
        sa.Column("id", uuid_type, primary_key=True, nullable=False),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("model_id", sa.String(120), nullable=False),
        sa.Column("input_price", sa.Numeric(12, 6), nullable=False),
        sa.Column("output_price", sa.Numeric(12, 6), nullable=False),
        sa.Column("cached_input_price", sa.Numeric(12, 6), nullable=False),
        sa.Column("cache_write_price", sa.Numeric(12, 6), nullable=False),
        sa.Column("reasoning_price", sa.Numeric(12, 6), nullable=True),
        sa.Column("context_window", sa.Integer(), nullable=True),
        sa.Column("max_output_tokens", sa.Integer(), nullable=True),
        sa.Column("context_tiers_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("source", sa.String(64), nullable=False, server_default="models.dev"),
        sa.Column("source_url", sa.String(255), nullable=False, server_default=""),
        sa.Column("etag", sa.String(255), nullable=True),
        sa.Column("verified_at", sa.String(32), nullable=False, server_default=""),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("provider", "model_id", name="uq_model_pricing_rate"),
    )
    op.create_index(
        "ix_model_pricing_rates_provider",
        "model_pricing_rates",
        ["provider"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "model_pricing_rates" not in inspector.get_table_names():
        return
    op.drop_index("ix_model_pricing_rates_provider", table_name="model_pricing_rates")
    op.drop_table("model_pricing_rates")
