"""
Repository for the auth module (ProfileRepository).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import Profile


class ProfileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: uuid.UUID) -> Profile | None:
        stmt = select(Profile).where(Profile.id == user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(
        self,
        user_id: uuid.UUID,
        email: str | None = None,
        display_name: str | None = None,
        avatar_url: str | None = None,
        role: str = "user",
    ) -> Profile:
        profile = await self.get_by_id(user_id)
        if profile:
            if email is not None:
                profile.email = email
            if display_name is not None:
                profile.display_name = display_name
            if avatar_url is not None:
                profile.avatar_url = avatar_url
            if role:
                profile.role = role
            profile.updated_at = datetime.now(UTC)
        else:
            profile = Profile(
                id=user_id,
                email=email,
                display_name=display_name,
                avatar_url=avatar_url,
                role=role,
            )
            self.session.add(profile)

        await self.session.flush()
        return profile
