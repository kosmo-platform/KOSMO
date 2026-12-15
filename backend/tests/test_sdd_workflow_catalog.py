from fastapi.testclient import TestClient

from app.main import app
from app.modules.agents.config_service import DEFAULT_CONFIGS
from app.modules.agents.sdd_workflow_catalog import (
    AGENT_SLOT_DEFINITIONS,
    SDD_PHASE_DEFINITIONS,
    get_required_workspace_readiness_slot_keys,
    get_translatable_markdown_document_keys,
)
from app.modules.projects.models import DOCUMENT_KEYS


def test_sdd_workflow_catalog_invariants():
    for phase in SDD_PHASE_DEFINITIONS:
        assert phase.document_key in DOCUMENT_KEYS

    for slot in AGENT_SLOT_DEFINITIONS:
        assert slot.slot_key in DEFAULT_CONFIGS

    readiness_slots = set(get_required_workspace_readiness_slot_keys())
    assert "translator" not in readiness_slots
    assert "design.creator" not in readiness_slots
    assert "tasks.creator" not in readiness_slots
    assert "discovery.creator" in readiness_slots
    assert "requirements.reviewer" in readiness_slots
    assert "code" in readiness_slots

    assert get_translatable_markdown_document_keys() == {
        "brief",
        "roadmap",
        "overview",
        "requirements",
        "steering",
    }


def test_sdd_workflow_catalog_endpoint_public():
    with TestClient(app) as client:
        response = client.get("/api/v1/agents/sdd-workflow")

    assert response.status_code == 200
    payload = response.json()
    visible_phase_ids = [
        phase["phase_id"]
        for phase in payload["phases"]
        if phase["visibility"] == "user_facing"
    ]
    assert visible_phase_ids == [
        "discovery",
        "roadmap",
        "specs",
        "overview",
        "requirements",
        "code",
    ]


def test_sdd_workflow_catalog_omits_removed_fields():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        response = client.get("/api/v1/agents/sdd-workflow")
    assert response.status_code == 200
    payload = response.json()

    removed_phase_fields = {"supports_ai_generation", "depends_on_phase_ids", "supports_chat"}
    removed_slot_fields = {"slot_role", "visibility", "uses_opencode_catalog"}

    for phase in payload["phases"]:
        assert removed_phase_fields.isdisjoint(phase.keys())
    for slot in payload["agent_slots"]:
        assert removed_slot_fields.isdisjoint(slot.keys())
        assert set(slot.keys()) == {
            "slot_key",
            "phase_id",
            "required_for_workspace_readiness",
        }


def test_validate_phase_scope_rules():
    import pytest
    from fastapi import HTTPException

    from app.modules.agents.sdd_workflow_catalog import validate_phase_scope

    # Global phases allow missing spec_id and reject non-empty spec_id
    validate_phase_scope("brief", None)
    validate_phase_scope("discovery", "")
    validate_phase_scope("roadmap", None)
    validate_phase_scope("specs", None)
    with pytest.raises(HTTPException) as exc_global:
        validate_phase_scope("brief", "spec-1")
    assert exc_global.value.status_code == 400
    assert exc_global.value.detail == "invalid_phase_scope"

    with pytest.raises(HTTPException) as exc_roadmap:
        validate_phase_scope("roadmap", "spec-1")
    assert exc_roadmap.value.status_code == 400
    assert exc_roadmap.value.detail == "invalid_phase_scope"

    # Per-specification phases require spec_id
    validate_phase_scope("overview", "spec-1")
    validate_phase_scope("requirements", "spec-1")
    for missing in (None, "", "   "):
        with pytest.raises(HTTPException) as exc_spec:
            validate_phase_scope("overview", missing)
        assert exc_spec.value.status_code == 400
        assert exc_spec.value.detail == "invalid_phase_scope"

    # Auxiliary artifacts outside catalog remain unrestricted
    validate_phase_scope("steering", None)
    validate_phase_scope("steering", "spec-1")


def test_endpoints_enforce_phase_scope():
    import uuid
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.auth.dependencies import CurrentUser, get_current_user
    from app.modules.projects.guards import get_authorized_project

    user_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    mock_project = MagicMock(id=uuid.UUID(project_id), owner_id=uuid.UUID(user_id))

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    app.dependency_overrides[get_authorized_project] = lambda: mock_project
    try:
        client = TestClient(app)

        resp_get_global = client.get(
            f"/api/v1/projects/{project_id}/documents/brief?spec_id=spec-1"
        )
        assert resp_get_global.status_code == 400
        assert resp_get_global.json()["detail"] == "invalid_phase_scope"

        resp_get_spec = client.get(
            f"/api/v1/projects/{project_id}/documents/overview"
        )
        assert resp_get_spec.status_code == 400
        assert resp_get_spec.json()["detail"] == "invalid_phase_scope"

        resp_put_global = client.put(
            f"/api/v1/projects/{project_id}/documents/roadmap",
            json={"content": "# Roadmap", "spec_id": "spec-1"},
        )
        assert resp_put_global.status_code == 400
        assert resp_put_global.json()["detail"] == "invalid_phase_scope"

        resp_gen_spec = client.post(
            f"/api/v1/agents/projects/{project_id}/generate/stream",
            json={"doc_key": "requirements"},
        )
        assert resp_gen_spec.status_code == 400
        assert resp_gen_spec.json()["detail"] == "invalid_phase_scope"

        resp_chat_global = client.post(
            f"/api/v1/agents/projects/{project_id}/chat",
            json={"doc_key": "brief", "spec_id": "spec-1", "message": "Hola"},
        )
        assert resp_chat_global.status_code == 400
        assert resp_chat_global.json()["detail"] == "invalid_phase_scope"
    finally:
        app.dependency_overrides.clear()
