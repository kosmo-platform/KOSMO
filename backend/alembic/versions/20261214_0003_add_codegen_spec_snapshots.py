"""Add codegen_spec_snapshots table for incremental regeneration baseline tracking.

Revision ID: 20261214_0003
Revises: 20261214_0002
Create Date: 2026-12-14 01:45:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261214_0003"
down_revision: str | None = "20261214_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "codegen_spec_snapshots" not in set(inspector.get_table_names()):
        op.create_table(
            "codegen_spec_snapshots",
            sa.Column("id", sa.UUID(), nullable=False),
            sa.Column("project_id", sa.UUID(), nullable=False),
            sa.Column("spec_id", sa.UUID(), nullable=False),
            sa.Column("overview_hash", sa.Text(), nullable=False, server_default=""),
            sa.Column("overview_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("requirements_hash", sa.Text(), nullable=False, server_default=""),
            sa.Column("requirements_text", sa.Text(), nullable=False, server_default=""),
            sa.Column(
                "technical_requirements_json",
                sa.Text(),
                nullable=False,
                server_default="",
            ),
            sa.Column("tasks_markdown", sa.Text(), nullable=False, server_default=""),
            sa.Column("commit_sha", sa.Text(), nullable=True),
            sa.Column(
                "compiled_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["spec_id", "project_id"],
                ["specs.id", "specs.project_id"],
                name="fk_codegen_spec_snapshots_spec_project_specs",
                ondelete="CASCADE",
            ),
            sa.UniqueConstraint(
                "project_id",
                "spec_id",
                name="uq_codegen_spec_snapshots_project_spec",
            ),
        )
        op.create_index(
            "ix_codegen_spec_snapshots_project_id",
            "codegen_spec_snapshots",
            ["project_id"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "codegen_spec_snapshots" in set(inspector.get_table_names()):
        op.drop_index(
            "ix_codegen_spec_snapshots_project_id",
            table_name="codegen_spec_snapshots",
        )
        op.drop_table("codegen_spec_snapshots")
