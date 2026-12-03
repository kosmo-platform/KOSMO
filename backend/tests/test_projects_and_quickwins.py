"""Regression tests for project validation/metadata lock, steering read-only, GitHub repo regex, and catalog URLs."""

from __future__ import annotations

import contextlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import JSON, create_engine
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401
from app.modules.github.schemas import GitRepoCreateRequest
from app.modules.projects.models import Document, Project, Spec
from app.modules.projects.router import update_document
from app.modules.projects.schemas import (
    DocumentUpdateRequest,
    ProjectCreateRequest,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService


@pytest.fixture
def isolated_project_db(monkeypatch):
    for column in (Project.__table__.c.tags, Spec.__table__.c.localized_names):
        monkeypatch.setattr(column, "type", column.type.with_variant(JSON(), "sqlite"))
    engine = create_engine("sqlite://")
    Project.__table__.create(engine)
    Spec.__table__.create(engine)
    Document.__table__.create(engine)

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
    monkeypatch.setattr("app.modules.projects.translation_lock.assert_translation_idle", lambda _: None)
    try:
        yield sessions
    finally:
        engine.dispose()


def test_project_name_strips_whitespace_and_rejects_short_names():
    req = ProjectCreateRequest(name="  Mi App  ", description="  Desc  ")
    assert req.name == "Mi App"
    assert req.description == "Desc"

    with pytest.raises(ValidationError):
        ProjectCreateRequest(name="   ", description="Ok")

    with pytest.raises(ValidationError):
        ProjectCreateRequest(name=" a ", description="Ok")

    with pytest.raises(ValidationError):
        ProjectUpdateRequest(name="  ")

    too_long = "x" * 2001
    with pytest.raises(ValidationError):
        ProjectCreateRequest(name="Mi App", description=too_long)

    with pytest.raises(ValidationError):
        ProjectUpdateRequest(description=too_long)

    # Whitespace-padded 2000-char string should strip and validate cleanly
    padded_ok = f"  {'x' * 2000}  "
    assert len(ProjectCreateRequest(name="Mi App", description=padded_ok).description) == 2000


def test_metadata_locked_after_generated_document_blocks_name_and_description_only(isolated_project_db):
    user = SimpleNamespace(id=str(uuid.uuid4()))
    svc = ProjectService()
    created = svc.create_project(
        ProjectCreateRequest(name="Proyecto Alpha", description="Versión inicial", tags=["mvp"]),
        user,
    )
    assert created.metadata_locked is False

    # Editable before any generated document exists
    updated = svc.update_project(
        created.id,
        ProjectUpdateRequest(name="Proyecto Beta", description="Nueva desc", tags=["beta"]),
        user,
    )
    assert updated.name == "Proyecto Beta"
    assert updated.metadata_locked is False

    # Insert generated document -> metadata_locked flips True
    with isolated_project_db() as session:
        session.add(
            Document(
                project_id=uuid.UUID(created.id),
                doc_key="brief",
                content="# Brief generado",
                generated=True,
            )
        )

    fetched = svc.get_project(created.id, user)
    assert fetched.metadata_locked is True
    assert svc.list_projects(user)[0].metadata_locked is True

    # Changing name or description raises 409 project_metadata_locked
    with pytest.raises(HTTPException) as exc_name:
        svc.update_project(created.id, ProjectUpdateRequest(name="Otro Nombre"), user)
    assert exc_name.value.status_code == 409
    assert exc_name.value.detail == "project_metadata_locked"

    with pytest.raises(HTTPException) as exc_desc:
        svc.update_project(created.id, ProjectUpdateRequest(description="Cambiada"), user)
    assert exc_desc.value.status_code == 409
    assert exc_desc.value.detail == "project_metadata_locked"

    # Tags and same values remain writable
    tags_updated = svc.update_project(
        created.id,
        ProjectUpdateRequest(name="Proyecto Beta", tags=["finanzas", "erp"]),
        user,
    )
    assert tags_updated.tags == ["finanzas", "erp"]
    assert tags_updated.metadata_locked is True


def test_update_document_blocks_user_writes_to_steering():
    proj = SimpleNamespace(id=uuid.uuid4())
    user = SimpleNamespace(id=str(uuid.uuid4()), access_token="tok")
    with pytest.raises(HTTPException) as exc:
        update_document(
            project_id=str(proj.id),
            doc_key="steering",
            payload=DocumentUpdateRequest(content="# Nuevo"),
            request=None,
            project=proj,
            current_user=user,
        )
    assert exc.value.status_code == 403
    assert exc.value.detail == "steering_read_only"


def test_github_repo_create_validates_slug_and_anthropic_catalog_url():
    assert GitRepoCreateRequest(name="kosmo-app_01.mvp").name == "kosmo-app_01.mvp"
    with pytest.raises(ValidationError):
        GitRepoCreateRequest(name="invalid repo name")
    with pytest.raises(ValidationError):
        GitRepoCreateRequest(name="owner/repo")

    catalog_path = Path(__file__).resolve().parents[1] / "app" / "core" / "catalog" / "default_catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert catalog["anthropic"]["key_url"] == "https://platform.claude.com/settings/keys"
