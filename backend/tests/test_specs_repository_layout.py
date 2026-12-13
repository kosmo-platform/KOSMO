import json
import uuid
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.db.models  # noqa: F401
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.router import router as github_router
from app.modules.projects.guards import get_authorized_project
from app.modules.projects.models import Project
from app.modules.projects.specs_repository_layout import (
    PROJECT_ROOT_SPEC_FILES,
    SPEC_DIRECTORY_FILES,
    build_project_specs_files,
    resolve_document_from_repo_path,
)


def test_specs_repository_layout_roundtrip_and_manifest():
    spec_id = str(uuid.uuid4())
    dep_id = str(uuid.uuid4())
    documents = [
        {"doc_key": "brief", "spec_id": None, "content": "# Brief", "generated": True},
        {"doc_key": "roadmap", "spec_id": None, "content": "# Roadmap", "generated": True},
        {"doc_key": "overview", "spec_id": spec_id, "content": "# Overview", "generated": True},
        {"doc_key": "requirements", "spec_id": spec_id, "content": "# Req", "generated": True},
        {"doc_key": "code", "spec_id": spec_id, "content": "done", "generated": True},
        {"doc_key": "technical_requirements", "spec_id": spec_id, "content": "hidden", "generated": True},
    ]
    specs = [{"id": spec_id, "name": "Catalog", "position": 0, "dependencies": [dep_id]}]

    files = build_project_specs_files(documents, specs)
    paths = [entry["path"] for entry in files]

    assert PROJECT_ROOT_SPEC_FILES["brief"] in paths
    assert f"specs/{spec_id}/{SPEC_DIRECTORY_FILES['overview']}" in paths
    assert "specs/project/manifest.json" in paths

    manifest_entry = next(entry for entry in files if entry["path"] == "specs/project/manifest.json")
    manifest = json.loads(manifest_entry["content"])
    assert manifest["specs"][0]["implemented"] is True
    assert manifest["specs"][0]["dependencies"] == [dep_id]

    target_brief = resolve_document_from_repo_path("specs/project/brief.md")
    assert target_brief is not None
    assert target_brief.document_key == "brief"
    assert target_brief.specification_id is None

    target_overview = resolve_document_from_repo_path(f"specs/{spec_id}/overview.md")
    assert target_overview is not None
    assert target_overview.document_key == "overview"
    assert target_overview.specification_id == spec_id

    assert resolve_document_from_repo_path("specs/project/manifest.json") is None
    assert resolve_document_from_repo_path("src/backend/main.py") is None


def test_github_project_specs_files_endpoint_returns_canonical_layout():
    test_app = FastAPI()
    test_app.include_router(github_router, prefix="/api/v1")
    fake_project = Project(
        id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
        name="Demo",
        github_repo_name="owner/demo",
        github_branch="main",
    )
    test_app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=str(fake_project.owner_id), email="dev@kosmo.test", access_token="tok"
    )
    test_app.dependency_overrides[get_authorized_project] = lambda: fake_project

    expected = [{"path": "specs/project/brief.md", "content": "# Hello"}]
    with (
        patch(
            "app.modules.github.router.service.list_project_specs_files",
            return_value=expected,
        ),
        TestClient(test_app) as client,
    ):
        response = client.get(f"/api/v1/github/projects/{fake_project.id}/specs/files")

    assert response.status_code == 200
    assert response.json() == expected
