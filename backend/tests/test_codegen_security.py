from __future__ import annotations

import os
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
from app.modules.codegen.templates import write_deploy_files
from app.modules.codegen.verification import SandboxVerifier, sandbox_environment_names
from app.modules.github.service import _git_environment, _sanitize_git_workspace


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


def test_cancel_with_path_traversal_is_rejected_before_purge():
    user_id = str(uuid.uuid4())
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    try:
        with patch("app.modules.codegen.router.CodegenService.reset_project_code") as reset:
            response = TestClient(app).post(
                "/api/v1/codegen/projects/%2E%2E/cancel",
                json={"run_id": "missing"},
            )
        assert response.status_code == 404
        reset.assert_not_called()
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


def test_verifier_merges_ephemeral_database_environment(tmp_path):
    task = _task(tmp_path, {"openai": "sk-test"})
    verifier = SandboxVerifier(
        task,
        [],
        extra_environment={"DATABASE_URL": "postgresql://postgres:test@db:5432/test"},
    )
    environment = verifier.container_environment()
    assert environment["DATABASE_URL"] == "postgresql://postgres:test@db:5432/test"
    assert set(verifier._environment()) == sandbox_environment_names()


def test_symlink_is_not_followed_by_deploy_writer(tmp_path):
    target = tmp_path / "outside.py"
    target.write_text("ORIGINAL")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    try:
        (workspace / "render.yaml").symlink_to(target)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows requires symlink privileges for this test")
        raise
    task = _task(workspace, {"openai": "sk-test"})
    write_deploy_files(workspace, task)
    assert target.read_text() == "ORIGINAL"
    assert not (workspace / "render.yaml").is_symlink()


def test_sandbox_verification_fails_closed_without_docker(tmp_path, monkeypatch):
    (tmp_path / "src" / "backend").mkdir(parents=True)
    task = _task(tmp_path, {"openai": "sk-test"})
    verifier = SandboxVerifier(task, [])
    monkeypatch.setattr(
        "app.modules.codegen.verification.RuntimeEnvironment.get_docker_client",
        lambda: (_ for _ in ()).throw(RuntimeError("daemon down")),
    )
    ok, message = verifier.run_check("import app", "src/backend", ["python3", "-c", "print('ok')"])
    assert ok is False
    assert "sandbox_unavailable" in message


def test_git_environment_excludes_backend_secrets(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("JWT_SECRET_KEY", "secret-jwt")
    env = _git_environment()
    assert "DATABASE_URL" not in env
    assert "JWT_SECRET_KEY" not in env
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull


def test_git_hooks_are_removed_before_backend_git(tmp_path):
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    hook = tmp_path / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    _sanitize_git_workspace(tmp_path)
    assert not hook.exists()


def test_workspace_git_safe_env_excludes_secrets(monkeypatch):
    from app.modules.codegen.workspace_git import git_safe_env

    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("JWT_SECRET_KEY", "secret-jwt")
    env = git_safe_env()
    assert "DATABASE_URL" not in env
    assert "JWT_SECRET_KEY" not in env
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_CONFIG_KEY_0"] == "safe.directory"
    assert env["GIT_CONFIG_VALUE_0"] == "*"


def test_workspace_git_head_sha_sanitizes_hooks(tmp_path):
    import subprocess

    from app.modules.codegen.workspace_git import git_head_sha

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    hook = tmp_path / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    git_head_sha(tmp_path)
    assert not hook.exists()


def test_traceability_junit_rejects_doctype_and_parses_cases(tmp_path):
    from app.modules.codegen.traceability import parse_executed_tests

    kosmo_dir = tmp_path / ".kosmo"
    kosmo_dir.mkdir(parents=True)
    report = kosmo_dir / "pytest-report.xml"

    report.write_text(
        '<!DOCTYPE foo [<!ENTITY xxe "boom">]><testsuite><testcase name="test_xxe"/></testsuite>',
        encoding="utf-8",
    )
    passed, failed, has_pytest, _ = parse_executed_tests(tmp_path)
    assert has_pytest is False
    assert passed == set() and failed == set()

    report.write_text(
        "<testsuite>"
        '<testcase name="test_ok[1]"/>'
        '<testcase name="test_fail"><failure message="err">trace</failure></testcase>'
        '<testcase name="test_skip"><skipped/></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )
    passed, failed, has_pytest, _ = parse_executed_tests(tmp_path)
    assert has_pytest is True
    assert passed == {"test_ok"}
    assert failed == {"test_fail"}


def test_locked_error_to_http_exception_maps_423_and_409():
    from app.modules.codegen.lock import LockedError, locked_error_to_http_exception

    exc_423 = locked_error_to_http_exception(LockedError("project_blocked_generating", "blocked"))
    exc_409 = locked_error_to_http_exception(LockedError("spec_locked_generating", "conflict"))
    assert exc_423.status_code == 423
    assert exc_409.status_code == 409
