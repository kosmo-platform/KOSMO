"""Opt-in integration tests. Supply KOSMO_TEST_DATABASE_URL for a disposable migrated DB."""

import os
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401
from app.modules.auth.models import User
from app.modules.projects import language, service
from app.modules.projects.models import Document
from app.modules.projects.schemas import ProjectCreateRequest, ProjectUpdateRequest

pytestmark = pytest.mark.skipif(
    not os.getenv("KOSMO_TEST_DATABASE_URL"),
    reason="Requires an explicitly configured disposable DB",
)


@pytest.fixture
def project_store(monkeypatch):
    engine = create_engine(os.environ["KOSMO_TEST_DATABASE_URL"])
    with engine.connect() as connection:
        transaction = connection.begin()

        @contextmanager
        def session_scope():
            with Session(
                connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                try:
                    yield session
                    session.commit()
                except Exception:
                    session.rollback()
                    raise

        monkeypatch.setattr(service, "get_sync_session", session_scope)
        monkeypatch.setattr(language, "get_sync_session", session_scope)
        try:
            yield service.ProjectService(), session_scope
        finally:
            transaction.rollback()
    engine.dispose()


def test_language_roundtrip_and_change_only_affects_generation_preference(project_store):
    projects, sessions = project_store
    owner = SimpleNamespace(id=str(uuid.uuid4()))
    with sessions() as session:
        session.add(
            User(
                id=uuid.UUID(owner.id),
                email=f"lang-{owner.id[:8]}@kosmo.local",
                hashed_password="x",
                display_name="Owner",
                role="user",
                is_active=True,
            )
        )
    project = projects.create_project(
        ProjectCreateRequest(name="Inventory", content_language="en"), owner
    )
    assert project.content_language == "en"
    assert projects.get_project(project.id, owner).content_language == "en"
    assert projects.list_projects(owner)[0].content_language == "en"
    assert language.get_project_language(project.id) == "en"

    original = "# Requirements\nDo not modify `src/product.py` or REQ-001."
    with sessions() as session:
        session.add(
            Document(
                project_id=uuid.UUID(project.id), doc_key="brief", content=original, generated=True
            )
        )

    updated = projects.update_project(
        project.id, ProjectUpdateRequest(content_language="es"), owner
    )
    assert updated.content_language == "es"
    assert language.get_project_language(project.id) == "es"
    with sessions() as session:
        document = session.scalar(
            select(Document).where(Document.project_id == uuid.UUID(project.id))
        )
        assert document.content == original
        assert document.generated


def test_other_owner_cannot_change_project_language(project_store):
    projects, sessions = project_store
    owner = SimpleNamespace(id=str(uuid.uuid4()))
    other = SimpleNamespace(id=str(uuid.uuid4()))
    with sessions() as session:
        for actor in (owner, other):
            session.add(
                User(
                    id=uuid.UUID(actor.id),
                    email=f"lang-{actor.id[:8]}@kosmo.local",
                    hashed_password="x",
                    display_name="Actor",
                    role="user",
                    is_active=True,
                )
            )
    project = projects.create_project(
        ProjectCreateRequest(name="Private inventory", content_language="en"), owner
    )
    with pytest.raises(HTTPException) as error:
        projects.update_project(project.id, ProjectUpdateRequest(content_language="es"), other)
    assert error.value.status_code == 404
    assert language.get_project_language(project.id) == "en"
