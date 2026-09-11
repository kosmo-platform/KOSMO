"""
Repositories for the agents module (TelemetryRepository, ChatRepository, AgentConfigRepository).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.agents.models import AgentConfig, ChatMessage, TokenUsageLog


class TelemetryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def log_usage(
        self,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        feature: str,
        stage: str,
        agent_role: str,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        input_cost: Decimal,
        output_cost: Decimal,
        total_cost: Decimal,
    ) -> TokenUsageLog:
        log = TokenUsageLog(
            project_id=project_id,
            user_id=user_id,
            feature=feature,
            stage=stage,
            agent_role=agent_role,
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_cost=input_cost,
            output_cost=output_cost,
            total_cost=total_cost,
        )
        self.session.add(log)
        await self.session.flush()
        return log

    async def list_for_project(
        self,
        project_id: uuid.UUID,
        limit: int = 100,
    ) -> list[TokenUsageLog]:
        stmt = (
            select(TokenUsageLog)
            .where(TokenUsageLog.project_id == project_id)
            .order_by(desc(TokenUsageLog.created_at))
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class ChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_messages(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        spec_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[ChatMessage]:
        stmt = select(ChatMessage).where(
            ChatMessage.project_id == project_id,
            ChatMessage.doc_key == doc_key,
        )
        if spec_id:
            stmt = stmt.where(ChatMessage.spec_id == spec_id)
        else:
            stmt = stmt.where(ChatMessage.spec_id.is_(None))

        stmt = stmt.order_by(ChatMessage.created_at).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def add_message(
        self,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        message_text: str,
        doc_key: str = "brief",
        spec_id: uuid.UUID | None = None,
        agent_name: str | None = None,
        proposal_json: dict[str, Any] | None = None,
    ) -> ChatMessage:
        msg = ChatMessage(
            project_id=project_id,
            user_id=user_id,
            doc_key=doc_key,
            spec_id=spec_id,
            role=role,
            agent_name=agent_name,
            message_text=message_text,
            proposal_json=proposal_json,
        )
        self.session.add(msg)
        await self.session.flush()
        return msg


class AgentConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_for_user(
        self,
        user_id: uuid.UUID,
        slot_key: str,
    ) -> AgentConfig | None:
        stmt = select(AgentConfig).where(
            AgentConfig.user_id == user_id,
            AgentConfig.slot_key == slot_key,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[AgentConfig]:
        stmt = select(AgentConfig).where(AgentConfig.user_id == user_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def upsert(
        self,
        user_id: uuid.UUID,
        slot_key: str,
        provider: str,
        model: str,
        system_prompt: str = "",
    ) -> AgentConfig:
        existing = await self.get_for_user(user_id, slot_key)
        if existing:
            existing.provider = provider
            existing.model = model
            existing.system_prompt = system_prompt
            existing.updated_at = datetime.now(UTC)
            await self.session.flush()
            return existing

        config = AgentConfig(
            user_id=user_id,
            slot_key=slot_key,
            provider=provider,
            model=model,
            system_prompt=system_prompt,
        )
        self.session.add(config)
        await self.session.flush()
        return config
