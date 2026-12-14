import contextlib
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import JSON, create_engine
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401
from app.db.base import Base
from app.modules.projects.schemas import (
    ProjectCreateRequest,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch, tmp_path):
    # This behavior test must never read or mutate an installed KOSMO database.
    # Adapt PostgreSQL-only values solely within this SQLite fixture.
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if type(col.type).__name__ in ("ARRAY", "JSONB") and "sqlite" not in getattr(
                col.type, "_variant_mapping", {}
            ):
                monkeypatch.setattr(col, "type", col.type.with_variant(JSON(), "sqlite"))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    @contextlib.contextmanager
    def sessions():
        with Session(engine, expire_on_commit=False) as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    monkeypatch.setattr("app.modules.projects.service.get_sync_session", sessions)
    monkeypatch.setattr("app.core.workspace.settings.generated_code_root", str(tmp_path))
    # No translation worker runs here; advisory locks are PostgreSQL integration behavior.
    monkeypatch.setattr("app.modules.projects.translation_lock.assert_translation_idle", lambda _: None)
    try:
        yield
    finally:
        engine.dispose()


@pytest.fixture
def mock_users():
    user_a = SimpleNamespace(id=str(uuid.uuid4()))
    user_b = SimpleNamespace(id=str(uuid.uuid4()))
    return user_a, user_b


def test_unique_project_name_per_owner(mock_users):
    user_a, user_b = mock_users
    service = ProjectService()

    # 1. Create first project for user_a
    proj1 = service.create_project(
        ProjectCreateRequest(name="Sistema Biblioteca", description="Gestión de libros"),
        user_a,
    )
    assert proj1.name == "Sistema Biblioteca"

    try:
        # 2. Creating another project with same name (different casing & spaces) for user_a must fail with 409
        with pytest.raises(HTTPException) as exc_info:
            service.create_project(
                ProjectCreateRequest(name="  sistema biblioteca  ", description="Duplicado"),
                user_a,
            )
        assert exc_info.value.status_code == 409
        assert "Ya tienes un proyecto activo" in str(exc_info.value.detail)

        # 3. User_b CAN create a project with the same name (scoped per user)
        proj_user_b = service.create_project(
            ProjectCreateRequest(name="Sistema Biblioteca", description="Biblioteca de user B"),
            user_b,
        )
        assert proj_user_b.name == "Sistema Biblioteca"

        # 4. Create another distinct project for user_a
        proj2 = service.create_project(
            ProjectCreateRequest(name="Sistema Hospitalario", description="Gestión de citas"),
            user_a,
        )

        # 5. Renaming proj2 to proj1's name must fail with 409
        with pytest.raises(HTTPException) as exc_update:
            service.update_project(
                proj2.id,
                ProjectUpdateRequest(name="sistema biblioteca"),
                user_a,
            )
        assert exc_update.value.status_code == 409

        # 6. Updating proj2 with same name or description only succeeds
        updated = service.update_project(
            proj2.id,
            ProjectUpdateRequest(description="Descripción actualizada"),
            user_a,
        )
        assert updated.description == "Descripción actualizada"

        # 7. Soft deleting proj1 allows reusing the name
        service.delete_project(proj1.id, user_a)
        reused = service.create_project(
            ProjectCreateRequest(name="Sistema Biblioteca", description="Recreado tras borrado"),
            user_a,
        )
        assert reused.name == "Sistema Biblioteca"

        # Clean up created projects
        service.delete_project(reused.id, user_a)
        service.delete_project(proj2.id, user_a)
        service.delete_project(proj_user_b.id, user_b)

    finally:
        # Ensure cleanup in case of failures
        with contextlib.suppress(Exception):
            service.delete_project(proj1.id, user_a)
