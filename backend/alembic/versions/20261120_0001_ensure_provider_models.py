"""Asegura tabla provider_models y ancho suficiente para model_id (120).

Revision ID: 20261120_0001
Revises: 20261119_2330
Create Date: 2026-11-20 00:01:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261120_0001"
down_revision: str | None = "20261119_2330"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "provider_models" not in tables:
        uuid_type = (
            postgresql.UUID(as_uuid=True)
            if bind.dialect.name == "postgresql"
            else sa.String(36)
        )
        op.create_table(
            "provider_models",
            sa.Column("id", uuid_type, primary_key=True, nullable=False),
            sa.Column("provider", sa.String(50), nullable=False),
            sa.Column("model_id", sa.String(120), nullable=False),
            sa.Column("display_name", sa.String(150), nullable=True),
            sa.Column("context_window", sa.Integer(), nullable=True),
            sa.Column("is_reasoning", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("provider", "model_id", name="uq_provider_model"),
        )
        op.create_index("ix_provider_models_provider", "provider_models", ["provider"])
        op.create_index("ix_provider_models_is_active", "provider_models", ["is_active"])
        return

    cols = {c["name"]: c for c in inspector.get_columns("provider_models")}
    model_id_col = cols.get("model_id")
    current_len = getattr(getattr(model_id_col, "get", lambda *_: None)("type"), "length", None)
    if current_len is not None and current_len < 120:
        with op.batch_alter_table("provider_models") as batch_op:
            batch_op.alter_column(
                "model_id",
                existing_type=sa.String(current_len),
                type_=sa.String(120),
                existing_nullable=False,
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "provider_models" not in inspector.get_table_names():
        return
    indexes = {idx["name"] for idx in inspector.get_indexes("provider_models")}
    if "ix_provider_models_is_active" in indexes:
        op.drop_index("ix_provider_models_is_active", table_name="provider_models")
    if "ix_provider_models_provider" in indexes:
        op.drop_index("ix_provider_models_provider", table_name="provider_models")
    op.drop_table("provider_models")
