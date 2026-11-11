from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.workspace import project_workspace
from app.main import app
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.strategies._container_runtime import build_container_config
from app.modules.codegen.verification import SandboxVerifier, sandbox_environment_names


def _task(tmp_path: Path, api_keys: dict[str, str]) -> CodegenTask:
    return CodegenTask(
        user_id="user-1",
        access_token="token",
        project_id="project-1",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Módulo",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="openai",
        model="gpt-4o",
        api_keys=api_keys,
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
    )


def test_project_workspace_rejects_traversal():
    with pytest.raises(ValueError):
        project_workspace("user-1", "..")
    with pytest.raises(ValueError):
        project_workspace("..", str(uuid.uuid4()))


def test_cancel_with_path_traversal_is_rejected_before_rmtree():
    user_id = str(uuid.uuid4())
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    try:
        with patch("app.modules.codegen.router.shutil.rmtree") as rmtree:
            response = TestClient(app).post(
                "/api/v1/codegen/projects/%2E%2E/cancel",
                json={"run_id": "missing"},
            )
        assert response.status_code == 404
        rmtree.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_container_runner_does_not_receive_github_token(tmp_path):
    task = _task(tmp_path, {"openai": "sk-test", "github": "gh-test"})
    config = build_container_config(
        task=task,
        image="runner:test",
        cpus=1.0,
        memory="1g",
        workspace_dir=tmp_path,
    )
    assert config["environment"]["OPENAI_API_KEY"] == "sk-test"
    assert "github" not in config["environment"]
    assert "gh-test" not in config["environment"].values()


def test_verifier_container_environment_has_no_backend_secrets(tmp_path):
    task = _task(tmp_path, {"openai": "sk-test"})
    verifier = SandboxVerifier(task, [])
    environment = verifier._environment()
    assert set(environment) == sandbox_environment_names()
    assert "JWT_SECRET_KEY" not in environment
    assert "ENCRYPTION_KEY" not in environment
    assert "DOCKER_HOST" not in environment
    assert "OPENAI_API_KEY" not in environment
    assert "github" not in environment
