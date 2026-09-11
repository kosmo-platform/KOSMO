"""
Repository for the deployments module (DeploymentRepository).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.deployments.models import Deployment


class DeploymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_project_id(self, project_id: uuid.UUID) -> Deployment | None:
        stmt = select(Deployment).where(Deployment.project_id == project_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(
        self,
        project_id: uuid.UUID,
        status: str,
        provider: str = "render_blueprint",
        web_url: str | None = None,
        api_url: str | None = None,
        slug: str | None = None,
    ) -> Deployment:
        deployment = await self.get_by_project_id(project_id)
        if deployment:
            deployment.status = status
            deployment.provider = provider
            if web_url is not None:
                deployment.web_url = web_url
            if api_url is not None:
                deployment.api_url = api_url
            if slug is not None:
                deployment.slug = slug
            deployment.updated_at = datetime.now(UTC)
        else:
            deployment = Deployment(
                project_id=project_id,
                status=status,
                provider=provider,
                web_url=web_url,
                api_url=api_url,
                slug=slug,
            )
            self.session.add(deployment)

        await self.session.flush()
        return deployment
