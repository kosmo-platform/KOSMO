"""Tests unitarios de regresión para utilidades centralizadas e invariantes refactorizadas."""
from __future__ import annotations

import ast
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.core.external_services import is_empty_dependency_label
from app.core.json_parsing import parse_repaired_json_object, strip_markdown_fences
from app.modules.agents.common.fast_path_evaluators import (
    build_design_verification_summary,
    build_phase_verification_summary,
    build_specs_verification_summary,
)
from app.modules.codegen import static_gates
from app.modules.deployments.schemas import DeploymentStatus
from app.modules.deployments.service import DeploymentService
from app.modules.projects.models import Document
from app.modules.quality_gates.integration_persistence import (
    save_integrated_document_if_unchanged,
)


def test_static_gates_stays_stdlib_only_and_collect_generated_test_sources_works(tmp_path: Path):
    source_path = Path(static_gates.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    top_level_roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_level_roots.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_level_roots.add(node.module.split(".", 1)[0])
    assert "app" not in top_level_roots

    standalone_help = subprocess.run(
        [sys.executable, str(source_path), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert standalone_help.returncode == 0

    test_file = tmp_path / "src" / "backend" / "tests" / "test_sample.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    ignored = tmp_path / "src" / "frontend" / "src" / "node_modules" / "skip.ts"
    ignored.parent.mkdir(parents=True)
    ignored.write_text("export const x = 1;\n", encoding="utf-8")

    collected = static_gates.collect_generated_test_sources(tmp_path)
    assert test_file.as_posix() in collected
    assert ignored.as_posix() not in collected
    assert static_gates.collect_generated_test_sources(None) == {}


def test_json_parsing_and_empty_dependency_markers():
    fenced = '```json\n{"reply_text": "Listo", "count": 2,}\n```'
    assert strip_markdown_fences(fenced).startswith("{")
    parsed = parse_repaired_json_object(fenced, required_keys=("reply_text",))
    assert parsed is not None
    assert parsed["reply_text"] == "Listo"
    assert parse_repaired_json_object('{"other": 1}', required_keys=("reply_text",)) is None

    assert is_empty_dependency_label(None) is True
    assert is_empty_dependency_label("Ninguna.") is True
    assert is_empty_dependency_label("[]") is True
    assert is_empty_dependency_label("Modulo Usuarios") is False


def test_phase_verification_summary_builders():
    custom = build_phase_verification_summary("OK", ("Criterio A", "Criterio B"))
    assert custom["result"] == "satisfied"
    assert [item["name"] for item in custom["criteria"]] == ["Criterio A", "Criterio B"]
    assert build_specs_verification_summary()["result"] == "satisfied"
    assert build_design_verification_summary()["result"] == "satisfied"


def test_save_integrated_document_if_unchanged_raises_409_on_concurrent_edit():
    project_uuid = uuid.uuid4()
    session = MagicMock()
    existing_document = Document(
        project_id=project_uuid,
        spec_id=None,
        doc_key="brief",
        content="contenido concurrente nuevo",
        generated=True,
    )
    session.execute.return_value.scalar_one_or_none.return_value = existing_document

    with pytest.raises(HTTPException) as conflict:
        save_integrated_document_if_unchanged(
            session,
            project_uuid=project_uuid,
            spec_uuid=None,
            normalized_doc_key="brief",
            original_content="contenido original anterior",
            updated_content="contenido integrado por llm",
        )
    assert conflict.value.status_code == 409
    assert conflict.value.detail == "document_changed"

    save_integrated_document_if_unchanged(
        session,
        project_uuid=project_uuid,
        spec_uuid=None,
        normalized_doc_key="brief",
        original_content="contenido concurrente nuevo",
        updated_content="contenido integrado por llm",
    )
    assert existing_document.content == "contenido integrado por llm"
    assert existing_document.generated is True


def test_resolve_project_deployment_state_handles_bound_transient_error(monkeypatch):
    project_id = uuid.uuid4()
    owner_id = uuid.uuid4()
    project = MagicMock(
        id=project_id,
        owner_id=owner_id,
        github_repo_name="acme/app",
        github_branch="main",
    )
    persisted = DeploymentStatus(
        provider="render_automatic",
        status="live",
        urls={"web": "https://app-web.onrender.com", "api": "https://app-api.onrender.com"},
        slug="app",
        render_binding={
            "id": "exs-1",
            "repo": "https://github.com/acme/app",
            "branch": "main",
            "slug": "app",
            "dashboard_url": "https://dashboard.render.com/bp/exs-1",
        },
    )

    service = DeploymentService()
    monkeypatch.setattr(service, "get_state", lambda _uid, _pid: (persisted, "https://render.com/deploy", {}))

    automation = MagicMock()
    automation.key.return_value = "rnd-key"
    automation.keys.get_key.return_value = "gh-key"
    automation.status.return_value = DeploymentStatus(
        provider="render_automatic",
        status="failed",
        error="render_rate_limited",
        dashboard_url="https://dashboard.render.com/bp/exs-1",
    )

    response = service.resolve_project_deployment_state(
        str(owner_id), project, automation=automation
    )
    assert response.deployment is not None
    assert response.deployment.status == "live"
    assert response.deployment.warning == "render_rate_limited"
    assert response.deployment.urls["web"] == "https://app-web.onrender.com"
    assert response.render_connected is True


def test_github_service_repository_file_helpers():
    from app.modules.github.service import GitHubService

    fake_response = MagicMock(
        status_code=200,
        content=b"hello\r\n",
        text="hello\r\n",
        headers={"Content-Type": "text/plain"},
    )
    gh = GitHubService()
    text = gh.fetch_repository_text_file(
        "acme/app", "main", "render.yaml", http_get=lambda *_a, **_kw: fake_response
    )
    assert text == "hello"

    sha_response = MagicMock(is_success=True, text=("a" * 40) + "\n")
    assert (
        gh.fetch_branch_head_commit_sha(
            "https://github.com/acme/app", "main", "gh-tok", http_get=lambda *_a, **_kw: sha_response
        )
        == "a" * 40
    )
