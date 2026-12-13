"""Centralized authorization guards for KOSMO projects.

Enforces Multi-Tenant Object-Level Authorization (OWASP API1:2023 - BOLA / IDOR).
All project-scoped operations MUST verify that the authenticated user owns the project
before reading or mutating documents, specs, deployments, logs, or runs.
"""
from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.errors import http_error
from app.db.session import get_sync_session
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.models import Project


def assert_project_owner(project_id: str, user_id: str, session: Session | None = None) -> Project:
    """Verifies that project_id exists, is not deleted, and is strictly owned by user_id.

    Raises HTTP 404 uniformly if the project does not exist OR belongs to another user
    (preventing project ID enumeration / discovery attacks).
    """
    try:
        project_uuid = uuid.UUID(str(project_id).strip())
        user_uuid = uuid.UUID(str(user_id).strip())
    except (ValueError, AttributeError) as exc:
        raise http_error("project_not_found", status_code=404) from exc

    def _query(db_session: Session) -> Project:
        project = db_session.get(Project, project_uuid)
        if not project or project.deleted_at is not None or project.owner_id != user_uuid:
            raise http_error("project_not_found", status_code=404)
        return project

    if session is not None:
        return _query(session)

    with get_sync_session() as new_session:
        return _query(new_session)


def get_authorized_project(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    request: Request = None,
) -> Project:
    """FastAPI Dependency for project-scoped routes.

    Ensures that current_user owns project_id before route logic executes.
    """
    project = assert_project_owner(project_id, current_user.id)
    if request is not None and request.method in {"POST", "PUT", "PATCH", "DELETE"} and not request.url.path.endswith("/translation/stream"):
        from app.modules.projects.translation_lock import assert_translation_idle
        assert_translation_idle(project_id)
    return project
