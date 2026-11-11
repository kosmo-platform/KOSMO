"""Admitir Specs en documentos conservando las claves históricas.

Revision ID: f8d7007fb0cb
Revises: 20261111_0002
Create Date: 2026-11-11 17:41:30.886311+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f8d7007fb0cb"
down_revision: str | None = "20261111_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Snapshot of installed legacy keys, independent of future ORM changes.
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
)
CONSTRAINT = "documents_doc_key_check"


def _replace_constraint(keys: tuple[str, ...]) -> None:
    if op.get_context().as_sql or any(
        constraint["name"] == CONSTRAINT
        for constraint in sa.inspect(op.get_bind()).get_check_constraints("documents")
    ):
        op.drop_constraint(CONSTRAINT, "documents", type_="check")
    op.create_check_constraint(CONSTRAINT, "documents", sa.column("doc_key").in_(keys))


def upgrade() -> None:
    # Alembic autogenerate does not compare CHECK expressions. Replace only
    # this constraint, excluding unrelated schema drift from the generated revision.
    _replace_constraint((*LEGACY_KEYS, "specs"))


def downgrade() -> None:
    if not op.get_context().as_sql:
        documents = sa.table("documents", sa.column("doc_key"))
        has_specs = op.get_bind().scalar(
            sa.select(sa.literal(1))
            .select_from(documents)
            .where(documents.c.doc_key == "specs")
            .limit(1)
        )
        if has_specs:
            raise RuntimeError("Cannot downgrade while saved Specs documents exist.")
    _replace_constraint(LEGACY_KEYS)
