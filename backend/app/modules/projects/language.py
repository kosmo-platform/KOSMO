"""Project-owned document language, independent of the UI locale."""

import uuid
from typing import Literal

from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.projects.models import Project

ContentLanguage = Literal["es", "en"]


def get_project_language(project_id: str) -> ContentLanguage:
    """Read once at the start of an authorized operation, never from browser locale."""
    with get_sync_session() as session:
        language = session.execute(
            select(Project.content_language).where(
                Project.id == uuid.UUID(project_id), Project.deleted_at.is_(None)
            )
        ).scalar_one_or_none()
    if language not in ("es", "en"):
        raise ValueError("Project language is unavailable")
    return language
