"""
ORM models for the quality_gates module (Checklist, AnalysisReport, ClarifySession).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    column,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.modules.projects.models import GATE_AND_CHAT_DOCUMENT_KEYS

if TYPE_CHECKING:
    from app.modules.projects.models import Project


class Checklist(Base):
    __tablename__ = "checklists"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    doc_key: Mapped[str] = mapped_column(Text, nullable=False)
    focus: Mapped[str] = mapped_column(Text, default="general")
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    project: Mapped[Project] = relationship("Project", back_populates="checklists")

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "project_id"],
            ["specs.id", "specs.project_id"],
            name="fk_checklists_spec_project_specs",
            ondelete="CASCADE",
        ),
        CheckConstraint(column("doc_key").in_(GATE_AND_CHAT_DOCUMENT_KEYS), name="ck_checklists_doc_key"),
        Index("idx_checklists_lookup", "project_id", "doc_key", "spec_id", "updated_at"),
    )


class AnalysisReport(Base):
    __tablename__ = "analysis_reports"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    doc_key: Mapped[str] = mapped_column(Text, nullable=False)
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    coverage_map: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    project: Mapped[Project] = relationship("Project", back_populates="analysis_reports")

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "project_id"],
            ["specs.id", "specs.project_id"],
            name="fk_analysis_reports_spec_project_specs",
            ondelete="CASCADE",
        ),
        CheckConstraint(column("doc_key").in_(GATE_AND_CHAT_DOCUMENT_KEYS), name="ck_analysis_reports_doc_key"),
        Index("idx_analysis_reports_lookup", "project_id", "doc_key", "spec_id", "created_at"),
    )


class ClarifySession(Base):
    __tablename__ = "clarify_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    doc_key: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, default="active")
    questions_asked: Mapped[int] = mapped_column(Integer, default=0)
    max_questions: Mapped[int] = mapped_column(Integer, default=5)
    coverage_map: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    current_question: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    project: Mapped[Project] = relationship("Project", back_populates="clarify_sessions")

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "project_id"],
            ["specs.id", "specs.project_id"],
            name="fk_clarify_sessions_spec_project_specs",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name="clarify_sessions_status_check",
        ),
        CheckConstraint(column("doc_key").in_(GATE_AND_CHAT_DOCUMENT_KEYS), name="ck_clarify_sessions_doc_key"),
        Index("idx_clarify_sessions_lookup", "project_id", "doc_key", "spec_id", "status", "updated_at"),
        Index("idx_clarify_sessions_single_active_root", "project_id", "doc_key", unique=True, postgresql_where="spec_id IS NULL AND status = 'active'", sqlite_where=text("spec_id IS NULL AND status = 'active'")),
        Index("idx_clarify_sessions_single_active_spec", "project_id", "spec_id", "doc_key", unique=True, postgresql_where="spec_id IS NOT NULL AND status = 'active'", sqlite_where=text("spec_id IS NOT NULL AND status = 'active'")),
    )
