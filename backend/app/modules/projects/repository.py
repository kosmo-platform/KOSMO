"""
Repositories for the projects module (ProjectRepository, DocumentRepository, SpecRepository).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.projects.models import Document, Project, Spec, SpecDependency


class ProjectRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(
        self,
        project_id: uuid.UUID,
        owner_id: uuid.UUID | None = None,
        load_specs: bool = False,
        load_documents: bool = False,
        load_deployment: bool = False,
    ) -> Project | None:
        stmt = select(Project).where(Project.id == project_id)
        if owner_id:
            stmt = stmt.where(Project.owner_id == owner_id)
        stmt = stmt.where(Project.deleted_at.is_(None))

        if load_specs:
            stmt = stmt.options(selectinload(Project.specs).selectinload(Spec.dependencies))
        if load_documents:
            stmt = stmt.options(selectinload(Project.documents))
        if load_deployment:
            stmt = stmt.options(selectinload(Project.deployment))

        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(
        self,
        owner_id: uuid.UUID,
        include_deleted: bool = False,
        status: str | None = None,
    ) -> list[Project]:
        stmt = select(Project).where(Project.owner_id == owner_id)
        if not include_deleted:
            stmt = stmt.where(Project.deleted_at.is_(None))
        if status:
            stmt = stmt.where(Project.status == status)

        stmt = stmt.order_by(desc(Project.updated_at))
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self,
        owner_id: uuid.UUID,
        name: str,
        description: str = "",
        tags: list[str] | None = None,
        github_repo_name: str | None = None,
        github_branch: str = "main",
    ) -> Project:
        project = Project(
            owner_id=owner_id,
            name=name,
            description=description,
            tags=tags or [],
            github_repo_name=github_repo_name,
            github_branch=github_branch,
        )
        self.session.add(project)
        await self.session.flush()
        return project

    async def update(
        self,
        project_id: uuid.UUID,
        owner_id: uuid.UUID,
        **fields,
    ) -> Project | None:
        project = await self.get_by_id(project_id, owner_id=owner_id)
        if not project:
            return None

        for key, value in fields.items():
            if hasattr(project, key):
                setattr(project, key, value)

        project.updated_at = datetime.now(UTC)
        await self.session.flush()
        return project

    async def soft_delete(self, project_id: uuid.UUID, owner_id: uuid.UUID) -> bool:
        project = await self.get_by_id(project_id, owner_id=owner_id)
        if not project:
            return False

        project.deleted_at = datetime.now(UTC)
        project.status = "archived"
        await self.session.flush()
        return True


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_key(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        spec_id: uuid.UUID | None = None,
    ) -> Document | None:
        stmt = select(Document).where(
            Document.project_id == project_id,
            Document.doc_key == doc_key,
        )
        if spec_id:
            stmt = stmt.where(Document.spec_id == spec_id)
        else:
            stmt = stmt.where(Document.spec_id.is_(None))

        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_project(
        self,
        project_id: uuid.UUID,
        spec_id: uuid.UUID | None = None,
    ) -> list[Document]:
        stmt = select(Document).where(Document.project_id == project_id)
        if spec_id is not None:
            stmt = stmt.where(Document.spec_id == spec_id)
        stmt = stmt.order_by(Document.created_at)

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def upsert(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        content: str,
        spec_id: uuid.UUID | None = None,
        generated: bool = True,
        tokens_used: int = 0,
    ) -> Document:
        """Atomic upsert: updates existing document if already present, otherwise inserts."""
        existing = await self.get_by_key(project_id, doc_key, spec_id=spec_id)
        if existing:
            existing.content = content
            existing.generated = generated
            if tokens_used:
                existing.tokens_used += tokens_used
            existing.updated_at = datetime.now(UTC)
            await self.session.flush()
            return existing

        doc = Document(
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            content=content,
            generated=generated,
            tokens_used=tokens_used,
        )
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def delete_by_spec(self, spec_id: uuid.UUID) -> int:
        stmt = delete(Document).where(Document.spec_id == spec_id)
        res = await self.session.execute(stmt)
        return res.rowcount or 0


class SpecRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_project(self, project_id: uuid.UUID) -> list[Spec]:
        stmt = (
            select(Spec)
            .where(Spec.project_id == project_id)
            .options(selectinload(Spec.dependencies))
            .order_by(Spec.position)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, spec_id: uuid.UUID) -> Spec | None:
        stmt = (
            select(Spec)
            .where(Spec.id == spec_id)
            .options(selectinload(Spec.dependencies))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(
        self,
        project_id: uuid.UUID,
        name: str,
        description: str = "",
        position: int = 0,
    ) -> Spec:
        spec = Spec(
            project_id=project_id,
            name=name,
            description=description,
            position=position,
        )
        project = await self.session.get(Project, project_id)
        if project:
            spec.remember_name(project.content_language)
        self.session.add(spec)
        await self.session.flush()
        return spec

    async def set_dependencies(
        self,
        spec_id: uuid.UUID,
        depends_on_spec_ids: list[uuid.UUID],
    ) -> None:
        """Synchronizes N:M dependencies in spec_dependencies junction table."""
        # 1. Clear existing dependencies
        await self.session.execute(
            delete(SpecDependency).where(SpecDependency.spec_id == spec_id)
        )

        # 2. Insert new dependencies
        for dep_id in depends_on_spec_ids:
            if dep_id != spec_id:
                self.session.add(
                    SpecDependency(spec_id=spec_id, depends_on_spec_id=dep_id)
                )

        await self.session.flush()

    async def reorder(
        self,
        project_id: uuid.UUID,
        ordered_spec_ids: list[uuid.UUID],
    ) -> None:
        for idx, spec_id in enumerate(ordered_spec_ids):
            await self.session.execute(
                update(Spec)
                .where(Spec.id == spec_id, Spec.project_id == project_id)
                .values(position=idx, updated_at=datetime.now(UTC))
            )
        await self.session.flush()

    async def delete(self, spec_id: uuid.UUID) -> bool:
        spec = await self.get_by_id(spec_id)
        if not spec:
            return False
        await self.session.delete(spec)
        await self.session.flush()
        return True
