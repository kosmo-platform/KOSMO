"""ORM models for the codegen module (CodegenSpecSnapshot)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.modules.projects.models import Project, Spec


class CodegenSpecSnapshot(Base):
    """Snapshot de la última compilación exitosa por spec para análisis de cambios y SSOT."""

    __tablename__ = "codegen_spec_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    spec_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    overview_hash: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    overview_text: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    requirements_hash: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    requirements_text: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    technical_requirements_json: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    tasks_markdown: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    commit_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    compiled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )

    project: Mapped[Project] = relationship(
        "Project",
        back_populates="codegen_spec_snapshots",
        overlaps="codegen_spec_snapshots",
    )
    spec: Mapped[Spec] = relationship(
        "Spec",
        back_populates="codegen_spec_snapshot",
        overlaps="codegen_spec_snapshots,project",
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "project_id"],
            ["specs.id", "specs.project_id"],
            name="fk_codegen_spec_snapshots_spec_project_specs",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "project_id",
            "spec_id",
            name="uq_codegen_spec_snapshots_project_spec",
        ),
        Index("ix_codegen_spec_snapshots_project_id", "project_id"),
    )
