import contextlib
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from dotenv import load_dotenv
from fastapi import HTTPException

# Ensure backend/.env is loaded before settings/db are initialized
load_dotenv(Path(__file__).parents[1] / ".env")

import app.db.models  # noqa: E402, F401
from app.modules.projects.schemas import (  # noqa: E402
    ProjectCreateRequest,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService  # noqa: E402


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
