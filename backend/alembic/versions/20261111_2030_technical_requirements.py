"""Admitir el contrato técnico oculto en documentos.

Revision ID: 20261111_2030
Revises: f8d7007fb0cb
Create Date: 2026-11-11 20:30:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261111_2030"
down_revision: str | None = "f8d7007fb0cb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Snapshot of the installed keys before this migration.
LEGACY_KEYS = (
    "brief",
    "roadmap",
    "overview",
    "requirements",
    "design",
    "design_routes",
    "design_api",
    "design_files",
    "design_doc",
    "design_json",
    "design_research",
    "design_review",
    "steering",
    "tasks",
    "code",
    "specs",
)
NEW_KEYS = (*LEGACY_KEYS, "technical_requirements")
CONSTRAINT = "documents_doc_key_check"


def _replace_constraint(keys: tuple[str, ...]) -> None:
    if op.get_context().as_sql or any(
        constraint["name"] == CONSTRAINT
        for constraint in sa.inspect(op.get_bind()).get_check_constraints("documents")
    ):
        op.drop_constraint(CONSTRAINT, "documents", type_="check")
    op.create_check_constraint(CONSTRAINT, "documents", sa.column("doc_key").in_(keys))


def upgrade() -> None:
    _replace_constraint(NEW_KEYS)


def downgrade() -> None:
    if not op.get_context().as_sql:
        documents = sa.table("documents", sa.column("doc_key"))
        has_internal = op.get_bind().scalar(
            sa.select(sa.literal(1))
            .select_from(documents)
            .where(documents.c.doc_key == "technical_requirements")
            .limit(1)
        )
        if has_internal:
            raise RuntimeError("Cannot downgrade while technical requirement documents exist.")
    _replace_constraint(LEGACY_KEYS)
