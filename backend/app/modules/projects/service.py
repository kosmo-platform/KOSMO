"""ProjectService — Business logic for projects management using SQLAlchemy ORM."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, inspect
from sqlalchemy.exc import IntegrityError

from app.core.errors import http_error
from app.db.session import get_sync_session
from app.modules.agents.config_service import AgentConfigService
from app.modules.auth.dependencies import CurrentUser
from app.modules.projects.models import INTERNAL_DOCUMENT_KEYS, Document, Project, Spec
from app.modules.projects.schemas import ProjectCreateRequest, ProjectResponse, ProjectUpdateRequest


def _to_response(
    project: Project, specs_count: int = 0, metadata_locked: bool = False
) -> ProjectResponse:
    return ProjectResponse(
        id=str(project.id),
        owner_id=str(project.owner_id),
        name=project.name,
        description=project.description or "",
        content_language=project.content_language or "es",
        status=project.status,
        tags=project.tags or [],
        cost=project.cost if project.cost is not None else Decimal("0"),
        tokens=project.tokens or 0,
        specs_count=specs_count,
        metadata_locked=metadata_locked,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _spec_count(session, project_id: uuid.UUID) -> int:
    return int(session.query(func.count(Spec.id)).filter(Spec.project_id == project_id).scalar() or 0)


def _has_generated_documents(session, project_id: uuid.UUID) -> bool:
    if not inspect(session.get_bind()).has_table(Document.__tablename__):
        return False
    return (
        session.query(Document.id)
        .filter(
            Document.project_id == project_id,
            Document.generated.is_(True),
            ~Document.doc_key.in_(INTERNAL_DOCUMENT_KEYS),
        )
        .first()
        is not None
    )


class ProjectService:
    def list_projects(self, current_user: CurrentUser) -> list[ProjectResponse]:
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            projects = (
                session.query(Project)
                .filter(Project.owner_id == user_uuid, Project.deleted_at.is_(None))
                .order_by(Project.updated_at.desc())
                .all()
            )
            counts = dict(
                session.query(Spec.project_id, func.count(Spec.id))
                .filter(Spec.project_id.in_([project.id for project in projects]))
                .group_by(Spec.project_id)
                .all()
            ) if projects else {}
            locked_ids: set[uuid.UUID] = set()
            if projects and inspect(session.get_bind()).has_table(Document.__tablename__):
                locked_ids = {
                    row[0]
                    for row in session.query(Document.project_id)
                    .filter(
                        Document.project_id.in_([project.id for project in projects]),
                        Document.generated.is_(True),
                        ~Document.doc_key.in_(INTERNAL_DOCUMENT_KEYS),
                    )
                    .distinct()
                    .all()
                }
            return [
                _to_response(project, int(counts.get(project.id, 0)), project.id in locked_ids)
                for project in projects
            ]

    def get_project(self, project_id: str, current_user: CurrentUser) -> ProjectResponse:
        project_uuid = uuid.UUID(project_id)
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            project = (
                session.query(Project)
                .filter(
                    Project.id == project_uuid,
                    Project.owner_id == user_uuid,
                    Project.deleted_at.is_(None),
                )
                .first()
            )
            if not project:
                raise http_error("project_not_found", status_code=404)
            return _to_response(
                project,
                _spec_count(session, project_uuid),
                _has_generated_documents(session, project_uuid),
            )

    def create_project(
        self, payload: ProjectCreateRequest, current_user: CurrentUser
    ) -> ProjectResponse:
        user_uuid = uuid.UUID(current_user.id)
        name_clean = payload.name.strip()
        with get_sync_session() as session:
            existing = (
                session.query(Project)
                .filter(
                    Project.owner_id == user_uuid,
                    Project.deleted_at.is_(None),
                    func.lower(func.trim(Project.name)) == name_clean.lower(),
                )
                .first()
            )
            if existing:
                raise http_error(
                    f"Ya tienes un proyecto activo con el nombre '{name_clean}'. Elige un nombre diferente.",
                    status_code=409,
                )

            project = Project(
                owner_id=user_uuid,
                name=name_clean,
                description=payload.description.strip(),
                content_language=payload.content_language,
                tags=self._normalize_tags(payload.tags),
            )
            session.add(project)
            try:
                session.flush()
            except IntegrityError as err:
                session.rollback()
                raise http_error(
                    f"Ya tienes un proyecto activo con el nombre '{name_clean}'. Elige un nombre diferente.",
                    status_code=409,
                ) from err
            session.refresh(project)
            AgentConfigService.snapshot_project_configs_in_session(session, user_uuid, str(project.id))
            return _to_response(project)

    def update_project(
        self,
        project_id: str,
        payload: ProjectUpdateRequest,
        current_user: CurrentUser,
    ) -> ProjectResponse:
        project_uuid = uuid.UUID(project_id)
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            project = session.query(Project).filter(
                Project.id == project_uuid,
                Project.owner_id == user_uuid,
                Project.deleted_at.is_(None),
            ).first()
            if not project:
                raise http_error("project_not_found", status_code=404)

            from app.modules.projects.translation_lock import assert_translation_idle
            assert_translation_idle(project_id)

            metadata_locked = _has_generated_documents(session, project_uuid)
            patch = payload.model_dump(exclude_unset=True)
            if metadata_locked:
                name_changed = (
                    "name" in patch
                    and patch["name"] is not None
                    and patch["name"].strip() != project.name.strip()
                )
                desc_changed = (
                    "description" in patch
                    and patch["description"] is not None
                    and patch["description"].strip() != (project.description or "").strip()
                )
                if name_changed or desc_changed:
                    raise http_error("project_metadata_locked", status_code=409)
            if "name" in patch and patch["name"] is not None:
                new_name = patch["name"].strip()
                if new_name.lower() != project.name.strip().lower():
                    existing = (
                        session.query(Project)
                        .filter(
                            Project.owner_id == user_uuid,
                            Project.deleted_at.is_(None),
                            Project.id != project_uuid,
                            func.lower(func.trim(Project.name)) == new_name.lower(),
                        )
                        .first()
                    )
                    if existing:
                        raise http_error(
                            f"Ya tienes un proyecto activo con el nombre '{new_name}'. Elige un nombre diferente.",
                            status_code=409,
                        )
                project.name = new_name
            if "description" in patch and patch["description"] is not None:
                project.description = patch["description"].strip()
            if "tags" in patch and patch["tags"] is not None:
                project.tags = self._normalize_tags(patch["tags"])
            if patch.get("content_language") is not None:
                # Generation preference only. Existing documents are not translated here.
                project.content_language = patch["content_language"]

            project.updated_at = datetime.now(UTC)
            try:
                session.flush()
            except IntegrityError as err:
                session.rollback()
                raise http_error(
                    f"Ya tienes un proyecto activo con el nombre '{project.name}'. Elige un nombre diferente.",
                    status_code=409,
                ) from err
            session.refresh(project)
            return _to_response(project, _spec_count(session, project_uuid), metadata_locked)

    def delete_project(self, project_id: str, current_user: CurrentUser) -> None:
        project_uuid = uuid.UUID(project_id)
        user_uuid = uuid.UUID(current_user.id)
        with get_sync_session() as session:
            project = session.query(Project).filter(
                Project.id == project_uuid,
                Project.owner_id == user_uuid,
            ).first()
            if not project:
                raise http_error("project_not_found", status_code=404)

            from app.modules.projects.translation_lock import assert_translation_idle
            assert_translation_idle(project_id)
            project.deleted_at = datetime.now(UTC)
            project.status = "archived"
            session.flush()

        self._cleanup_after_delete(project_id, current_user)

    @staticmethod
    def _cleanup_after_delete(project_id: str, current_user: CurrentUser) -> None:
        """Limpieza integral tras borrar un proyecto.

        1. Cancela cualquier run de codegen activo del proyecto (mata el proceso opencode).
        2. Borra el workspace local ({GENERATED_CODE_ROOT}/{user_id}/{project_id}).
        3. Cascadas automáticas de DB limpian documentos y specs.
        """
        import contextlib
        import shutil

        from app.core.workspace import project_workspace
        from app.modules.codegen.service import CodegenService

        # 1. Run de codegen activo → cancelar; el pipeline limpia su workspace.
        run = CodegenService.get_active_generation(project_id)
        if run is not None:
            with contextlib.suppress(Exception):
                CodegenService().cancel_generation(run.run_id)
            CodegenService.release_project_concurrency_lock(project_id)
            return
        CodegenService.release_project_concurrency_lock(project_id)

        # 2. Sin run activo, purgar el workspace validado.
        workspace = project_workspace(current_user.id, project_id)
        if workspace.exists():
            shutil.rmtree(workspace, ignore_errors=True)

    @staticmethod
    def _normalize_tags(tags: list[str]) -> list[str]:
        normalized: list[str] = []
        for tag in tags:
            clean = tag.strip().lower().replace(" ", "-")
            if clean and clean not in normalized:
                normalized.append(clean)
        return normalized[:12]
