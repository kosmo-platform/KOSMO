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


def test_sdd_workflow_catalog_invariants_and_dag():
    phase_ids = {phase.phase_id for phase in SDD_PHASE_DEFINITIONS}
    for phase in SDD_PHASE_DEFINITIONS:
        assert phase.document_key in DOCUMENT_KEYS
        for dependency_id in phase.depends_on_phase_ids:
            assert dependency_id in phase_ids
            assert dependency_id != phase.phase_id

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
