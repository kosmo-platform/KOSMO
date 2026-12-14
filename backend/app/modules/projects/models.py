"""
ORM models for the projects module (Project, Spec, SpecDependency, Document).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    column,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.db.base import Base, TrimText

# Keep historical phase keys valid for already saved projects.
# HIDDEN_DOCUMENT_KEYS: ocultos por completo (no se leen, no se escriben manualmente, no se traducen).
HIDDEN_DOCUMENT_KEYS = frozenset({"technical_requirements"})
# INTERNAL_DOCUMENT_KEYS: protegidos contra escritura manual (PUT) y traducción;
# `code` sí es legible vía GET para rehidratar estado de Codegen y despliegue en la UI.
INTERNAL_DOCUMENT_KEYS = frozenset({"technical_requirements", "code"})
DOCUMENT_KEYS = (
    "brief", "roadmap", "specs", "overview", "requirements", "design",
    "design_routes", "design_api", "design_files", "design_doc", "design_json",
    "design_research", "design_review", "steering", "tasks", "code",
    "technical_requirements",
)
GATE_AND_CHAT_DOCUMENT_KEYS = (*DOCUMENT_KEYS, "discovery")

if TYPE_CHECKING:
    from app.modules.agents.models import ChatMessage, TokenUsageLog
    from app.modules.codegen.models import CodegenSpecSnapshot
    from app.modules.deployments.models import Deployment
    from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession


class SpecDependency(Base):
    """Junction table for N:M spec dependencies with full FK integrity and cascade."""

    __tablename__ = "spec_dependencies"

    spec_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("specs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    depends_on_spec_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("specs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )

    __table_args__ = (
        CheckConstraint("spec_id <> depends_on_spec_id", name="spec_dependencies_no_self_ref"),
        Index("idx_spec_dependencies_depends_on", "depends_on_spec_id"),
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    content_language: Mapped[str] = mapped_column(Text, default="es", server_default="es", nullable=False)
    status: Mapped[str] = mapped_column(Text, default="active")
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    github_repo_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    github_branch: Mapped[str] = mapped_column(Text, default="main")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    # 1:N Relaciones dentro del módulo
    specs: Mapped[list[Spec]] = relationship(
        "Spec", back_populates="project", cascade="all, delete-orphan", order_by="Spec.position"
    )
    documents: Mapped[list[Document]] = relationship(
        "Document", back_populates="project", cascade="all, delete-orphan", overlaps="documents"
    )

    # Relaciones inter-módulo
    deployment: Mapped[Deployment | None] = relationship(
        "Deployment", back_populates="project", uselist=False, cascade="all, delete-orphan"
    )
    token_usage_logs: Mapped[list[TokenUsageLog]] = relationship(
        "TokenUsageLog", back_populates="project", cascade="all, delete-orphan"
    )
    chat_messages: Mapped[list[ChatMessage]] = relationship(
        "ChatMessage", back_populates="project", cascade="all, delete-orphan"
    )
    checklists: Mapped[list[Checklist]] = relationship(
        "Checklist", back_populates="project", cascade="all, delete-orphan"
    )
    analysis_reports: Mapped[list[AnalysisReport]] = relationship(
        "AnalysisReport", back_populates="project", cascade="all, delete-orphan"
    )
    clarify_sessions: Mapped[list[ClarifySession]] = relationship(
        "ClarifySession", back_populates="project", cascade="all, delete-orphan"
    )
    codegen_spec_snapshots: Mapped[list[CodegenSpecSnapshot]] = relationship(
        "CodegenSpecSnapshot",
        back_populates="project",
        cascade="all, delete-orphan",
        overlaps="codegen_spec_snapshot,spec",
    )

    __table_args__ = (
        CheckConstraint("content_language IN ('es', 'en')", name="projects_content_language_check"),
        CheckConstraint("status IN ('active', 'paused', 'archived')", name="projects_status_check"),
        Index("ix_projects_owner_updated_at", "owner_id", "updated_at"),
        Index("uq_projects_owner_name", "owner_id", func.lower(TrimText(column("name"))), unique=True),
    )


class Spec(Base):
    __tablename__ = "specs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    localized_names: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False,
    )
    description: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    # Relaciones
    project: Mapped[Project] = relationship("Project", back_populates="specs")
    documents: Mapped[list[Document]] = relationship(
        "Document", back_populates="spec", cascade="all, delete-orphan", overlaps="documents"
    )
    codegen_spec_snapshot: Mapped[CodegenSpecSnapshot | None] = relationship(
        "CodegenSpecSnapshot",
        back_populates="spec",
        uselist=False,
        cascade="all, delete-orphan",
        overlaps="codegen_spec_snapshots,project",
    )

    # Dependencias relacionales N:M
    dependencies: Mapped[list[Spec]] = relationship(
        "Spec",
        secondary="spec_dependencies",
        primaryjoin="Spec.id == SpecDependency.spec_id",
        secondaryjoin="Spec.id == SpecDependency.depends_on_spec_id",
        backref="dependents",
    )

    def display_name(self, language: str) -> str:
        return (self.localized_names or {}).get(language) or self.name

    def remember_name(self, language: str) -> None:
        """Seed the source label, without replacing an existing translated label."""
        if language in {"es", "en"}:
            self.localized_names = {language: self.name, **(self.localized_names or {})}

    @validates("name")
    def invalidate_old_labels(self, _key, value):
        # Actual specification edits may rename it. Translation never assigns name.
        if self.name is not None and self.name != value:
            self.localized_names = {}
        return value

    __table_args__ = (
        UniqueConstraint("id", "project_id", name="uq_specs_id_project"),
        Index("specs_project_position_idx", "project_id", "position"),
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    doc_key: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, default="")
    generated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    # Relaciones
    project: Mapped[Project] = relationship("Project", back_populates="documents", overlaps="documents")
    spec: Mapped[Spec | None] = relationship("Spec", back_populates="documents", overlaps="documents,project")

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "project_id"],
            ["specs.id", "specs.project_id"],
            name="fk_documents_spec_project_specs",
            ondelete="CASCADE",
        ),
        CheckConstraint(column("doc_key").in_(DOCUMENT_KEYS), name="documents_doc_key_check"),
        Index("documents_project_dockey_idx", "project_id", "doc_key"),
        Index("idx_documents_project_root_unique", "project_id", "doc_key", unique=True, postgresql_where="spec_id IS NULL", sqlite_where=text("spec_id IS NULL")),
        Index("idx_documents_project_spec_unique", "project_id", "spec_id", "doc_key", unique=True, postgresql_where="spec_id IS NOT NULL", sqlite_where=text("spec_id IS NOT NULL")),
    )
