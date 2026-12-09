"""Persist the connection to a remotely managed Render Blueprint."""
import sqlalchemy as sa

from alembic import op

revision = "20261208_0001"
down_revision = "20261120_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("deployments", sa.Column("render_blueprint", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("deployments", "render_blueprint")
