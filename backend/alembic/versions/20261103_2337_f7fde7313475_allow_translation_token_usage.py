"""allow translation token usage

Revision ID: f7fde7313475
Revises: e47d4983df49
Create Date: 2026-11-03 23:37:52.279215+00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f7fde7313475'
down_revision: str | None = 'e47d4983df49'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Alembic autogenerate does not compare CHECK expressions.
    op.drop_constraint('token_usage_logs_feature_check', 'token_usage_logs', type_='check')
    op.create_check_constraint('token_usage_logs_feature_check', 'token_usage_logs',
        "feature IN ('phase_generation', 'chat_assistant', 'code_generation', 'ai_repair', 'translation')")


def downgrade() -> None:
    # Preserve accounting history within the previously supported chat category.
    logs = sa.table('token_usage_logs', sa.column('feature', sa.Text()))
    op.execute(logs.update().where(logs.c.feature == 'translation').values(feature='chat_assistant'))
    op.drop_constraint('token_usage_logs_feature_check', 'token_usage_logs', type_='check')
    op.create_check_constraint('token_usage_logs_feature_check', 'token_usage_logs',
        "feature IN ('phase_generation', 'chat_assistant', 'code_generation', 'ai_repair')")
