"""
ORM models for the agents module (AgentConfig, ChatMessage, TokenUsageLog).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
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


class AgentConfig(Base):
    __tablename__ = "agent_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    slot_key: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    __table_args__ = (
        Index(
            "uq_agent_configs_global_user_slot",
            "user_id",
            "slot_key",
            unique=True,
            postgresql_where=text("project_id IS NULL"),
            sqlite_where=text("project_id IS NULL"),
        ),
        Index(
            "uq_agent_configs_project_user_slot",
            "user_id",
            "project_id",
            "slot_key",
            unique=True,
            postgresql_where=text("project_id IS NOT NULL"),
            sqlite_where=text("project_id IS NOT NULL"),
        ),
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    doc_key: Mapped[str] = mapped_column(Text, default="brief")
    spec_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    agent_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    proposal_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    proposal_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )

    project: Mapped[Project] = relationship("Project", back_populates="chat_messages")

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_id", "project_id"],
            ["specs.id", "specs.project_id"],
            name="fk_chat_messages_spec_project_specs",
            ondelete="CASCADE",
        ),
        CheckConstraint("role IN ('user', 'agent')", name="chat_messages_role_check"),
        CheckConstraint(column("doc_key").in_(GATE_AND_CHAT_DOCUMENT_KEYS), name="ck_chat_messages_doc_key"),
        CheckConstraint(
            "proposal_status IS NULL OR proposal_status IN ('pending', 'applied', 'discarded')",
            name="ck_chat_messages_proposal_status",
        ),
        Index("idx_chat_messages_lookup", "project_id", "doc_key", "spec_id", "created_at"),
        Index(
            "ix_chat_messages_pending_proposals",
            "project_id",
            "doc_key",
            "spec_id",
            postgresql_where=text("proposal_status = 'pending'"),
            sqlite_where=text("proposal_status = 'pending'"),
        ),
    )


class TokenUsageLog(Base):
    __tablename__ = "token_usage_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    feature: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    agent_role: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cached_input_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    cache_creation_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reasoning_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    input_cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    output_cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )

    project: Mapped[Project] = relationship("Project", back_populates="token_usage_logs")

    __table_args__ = (
        CheckConstraint(
            "feature IN ('phase_generation', 'chat_assistant', 'code_generation', 'ai_repair', 'translation', 'propagation')",
            name="token_usage_logs_feature_check",
        ),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cached_input_tokens >= 0 "
            "AND cache_creation_tokens >= 0 AND reasoning_tokens >= 0 "
            "AND input_cost >= 0 AND output_cost >= 0 AND total_cost >= 0",
            name="ck_token_usage_logs_non_negative",
        ),
        Index("idx_token_usage_logs_project_lookup", "project_id", "created_at"),
        Index("idx_token_usage_logs_user_lookup", "user_id", "created_at"),
        Index("idx_token_usage_logs_stage_role", "project_id", "stage", "agent_role"),
    )
