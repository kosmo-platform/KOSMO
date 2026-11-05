"""add_spec_localized_names

Revision ID: ad91eed00af6
Revises: f7fde7313475
Create Date: 2026-11-05 03:11:05.913749+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ad91eed00af6"
down_revision: str | None = "f7fde7313475"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Generated from Spec metadata. Exclude unrelated pre-existing schema drift.
    op.add_column(
        "specs",
        sa.Column(
            "localized_names",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("specs", "localized_names")
