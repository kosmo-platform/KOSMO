"""
Repository for the api_keys module (ApiKeyRepository).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.api_keys.models import ApiKey


class ApiKeyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_user_id(self, user_id: uuid.UUID) -> ApiKey | None:
        stmt = select(ApiKey).where(ApiKey.user_id == user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(self, user_id: uuid.UUID, encrypted_keys: str) -> ApiKey:
        existing = await self.get_by_user_id(user_id)
        if existing:
            existing.encrypted_keys = encrypted_keys
            existing.updated_at = datetime.now(UTC)
            await self.session.flush()
            return existing

        api_key = ApiKey(user_id=user_id, encrypted_keys=encrypted_keys)
        self.session.add(api_key)
        await self.session.flush()
        return api_key
