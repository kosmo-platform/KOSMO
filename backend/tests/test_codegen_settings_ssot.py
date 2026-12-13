from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


def test_codegen_settings_exposes_database_stack_concurrency_and_execution_phases():
    with (
        patch.object(settings, "codegen_db_engine", "postgres"),
        patch.object(settings, "codegen_max_concurrent_per_user", 4),
        patch.object(settings, "codegen_lock_mode", "free"),
        TestClient(app) as client,
    ):
        response = client.get("/api/v1/codegen/settings")

    assert response.status_code == 200
    payload = response.json()
    assert payload["database_engine"] == "postgres"
    assert payload["technology_stack"]["database_engine"] == "postgres"
    assert "PostgreSQL" in payload["technology_stack"]["database_runtime"]
    assert payload["max_concurrent_runs_per_user"] == 4
    assert payload["lock_mode"] == "free"
    phase_ids = [phase["phase_id"] for phase in payload["execution_phases"]]
    assert "cleaning" not in phase_ids
    assert phase_ids == ["queued", "preparing", "cloning", "running", "verifying", "pushing"]
    assert "PostgreSQL" in payload["default_steering_markdown"]
