"""Pruebas de regresión de auditoría profunda para prompts, gates, deploy, cancelación y telemetría."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.modules.codegen import static_gates
from app.modules.codegen.alembic_templates import ALEMBIC_ENV, SCRIPT_PY_MAKO
from app.modules.codegen.events import error_event, event
from app.modules.codegen.project_context import build_project_context_from_docs
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.technical_requirements import render_markdown, with_generation_state
from app.modules.codegen.templates import (
    _slugify,
    materialize_cli_prompt,
    write_base_scaffold,
    write_kosmo_verification_assets,
)
from app.modules.deployments.service import slugify as deploy_slugify


def _task(workspace: Path, spec_id: str | None = "spec-2", spec_name: str | None = "Billing") -> CodegenTask:
    return CodegenTask(
        user_id=str(uuid.uuid4()),
        access_token="tok",
        project_id=str(uuid.uuid4()),
        project_name="Demo",
        spec_id=spec_id,
        spec_name=spec_name,
        level="static-lint",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="openai",
        model="gpt-5.4",
        api_keys={"openai": "sk-secret-value"},
        repo_name=None,
        branch="main",
        workspace_dir=workspace,
    )


def test_code_summary_is_prioritized_and_prompt_materialized_to_file(tmp_path: Path) -> None:
    backend_mod = tmp_path / "src" / "backend" / "backend" / "auth"
    backend_mod.mkdir(parents=True)
    (backend_mod / "models.py").write_text("class Account(Base):\n    pass\n", encoding="utf-8")

    huge_contract = json.dumps({"module": "auth", "requirements": [{"id": "REQ-1", "business_goal": "A" * 8000}]})
    docs = {"spec-1": {"technical_requirements": huge_contract}}
    specs = [
        {"id": "spec-1", "name": "Auth"},
        {"id": "spec-2", "name": "Billing"},
    ]
    ctx = build_project_context_from_docs(docs, specs, {"spec-1"}, "spec-2", tmp_path, max_chars=2500)
    assert "Account" in ctx

    short = materialize_cli_prompt(tmp_path, "corrige esto")
    assert short == "corrige esto"
    long_prompt = "X" * 5000
    pointer = materialize_cli_prompt(tmp_path, long_prompt)
    assert len(pointer) < 400
    assert (tmp_path / ".kosmo" / "prompt.txt").read_text(encoding="utf-8") == long_prompt


def test_technical_markdown_e2e_fields_and_spec_inputs_hash() -> None:
    md = render_markdown(
        {
            "module": "orders",
            "ui": {
                "routes": ["/orders"],
                "flows": [
                    {
                        "id": "create-order",
                        "steps": [
                            {"action": "api", "method": "POST", "path": "/api/orders", "body": {"total": 42}},
                            {"action": "expect_text", "selector": "[data-testid='ok']", "expected": "Created", "timeout": 5000},
                        ],
                    }
                ],
            },
        }
    )
    assert "method=POST" in md
    assert "expected=Created" in md
    assert "timeout=5000" in md

    state1 = with_generation_state({}, requirements_text="REQ-1", spec_inputs_text="REQ-1|v1|d1")
    state2 = with_generation_state({}, requirements_text="REQ-1", spec_inputs_text="REQ-1|v2|d1")
    assert state1["requirements_hash"] == state2["requirements_hash"]
    assert state1["spec_inputs_hash"] != state2["spec_inputs_hash"]


def test_slugify_alembic_templates_and_client_ts(tmp_path: Path) -> None:
    assert not _slugify("---", salt="123456").startswith("-")
    assert _slugify("---", salt="123456") == "123456"
    assert not deploy_slugify("???", salt="abc999").startswith("-")
    assert ".models." in ALEMBIC_ENV
    assert "# ruff: noqa: F401" in SCRIPT_PY_MAKO

    task = _task(tmp_path)
    write_base_scaffold(tmp_path, task)
    client_ts = (tmp_path / "src" / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "res.status === 204" in client_ts
    assert "FormData" in client_ts
    assert "err.status = res.status" in client_ts


def test_write_kosmo_assets_preserves_manifest_when_overwrite_false(tmp_path: Path) -> None:
    task = _task(tmp_path, spec_id="spec-1", spec_name="Orders")
    task.specs = [{"id": "spec-1", "name": "Orders"}]
    task.documents = {
        "specs": {
            "spec-1": {
                "technical_requirements": json.dumps({"ui": {"routes": ["/old"], "flows": []}}),
            }
        }
    }
    write_kosmo_verification_assets(tmp_path, task, task.documents, overwrite_manifest=True)
    manifest = tmp_path / ".kosmo" / "e2e" / "manifest.json"
    manifest.write_text(json.dumps({"routes": ["/fixed"], "flows": []}), encoding="utf-8")

    write_kosmo_verification_assets(tmp_path, task, task.documents, overwrite_manifest=False)
    assert json.loads(manifest.read_text(encoding="utf-8"))["routes"] == ["/fixed"]


def test_static_gates_prefix_parity_and_incremental_spec_scoping(tmp_path: Path) -> None:
    # 1) Router con APIRouter(prefix="/api/orders") + @router.get("") se detecta en paridad
    orders_dir = tmp_path / "src" / "backend" / "backend" / "orders"
    orders_dir.mkdir(parents=True)
    (orders_dir / "routes.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter(prefix='/api/orders')\n@router.get('')\ndef list_all():\n    return []\n",
        encoding="utf-8",
    )
    fe_src = tmp_path / "src" / "frontend" / "src"
    fe_src.mkdir(parents=True)
    (fe_src / "App.tsx").write_text("export default function App() { return null; }\n", encoding="utf-8")
    kosmo_dir = tmp_path / ".kosmo"
    kosmo_dir.mkdir(parents=True)
    (kosmo_dir / "spec_meta.json").write_text(
        json.dumps({"spec_id": "spec-2", "spec_name": "Orders", "module_slug": "orders"}),
        encoding="utf-8",
    )
    parity_issues = static_gates.check_api_frontend_parity(tmp_path, "spec-2")
    assert parity_issues and "orders" in parity_issues[0]

    # 2) Spec 2 incremental sin carpeta propia no pasa vacuamente por los archivos de Spec 1
    (tmp_path / "specs" / "project").mkdir(parents=True)
    (tmp_path / "specs" / "project" / "manifest.json").write_text(
        json.dumps({"specs": [{"id": "spec-1", "implemented": True}, {"id": "spec-2", "implemented": False}]}),
        encoding="utf-8",
    )
    (kosmo_dir / "spec_meta.json").write_text(
        json.dumps({"spec_id": "spec-2", "spec_name": "Billing", "module_slug": "billing"}),
        encoding="utf-8",
    )
    (tmp_path / "src" / "backend" / "backend" / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\napp.include_router(orders_router)\n",
        encoding="utf-8",
    )
    spec_issues = static_gates.check_spec_implementation(tmp_path, "spec-2", "Billing")
    assert any("Billing" in issue for issue in spec_issues)


def test_static_lint_skips_tsc_without_node_modules_and_transient_not_wiped_by_text(tmp_path: Path) -> None:
    fe = tmp_path / "src" / "frontend"
    fe.mkdir(parents=True)
    (fe / "package.json").write_text('{"name": "fe"}', encoding="utf-8")

    task = _task(tmp_path, spec_id=None, spec_name=None)
    task.level = "static-lint"
    service = CodegenService()
    verifier = MagicMock()
    verifier.run_check.return_value = (True, "")

    fatal: list[str] = []
    warnings: list[str] = []
    asyncio.run(
        service._run_check_list(
            task,
            verifier,
            [("ruff backend", "src/backend", ["ruff", "check", "."]), ("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"])],
            fatal,
            warnings,
        )
    )
    assert verifier.run_check.call_count == 1
    assert any("tsc frontend: omitido" in entry["payload"].get("text", "") for entry in task.event_log)

    # _consume_execution_stream: "text" no borra last_transient (402)
    class FakeStrategy:
        async def execute(self, *_a, **_kw):
            yield error_event("insufficient_balance", "Insufficient balance", transient=True, status_code=402)
            yield event("text", text="trying to continue")

    task2 = _task(tmp_path, spec_id=None, spec_name=None)
    err = asyncio.run(service._consume_execution_stream(MagicMock(), MagicMock(), task2, FakeStrategy()))
    assert err is not None
    assert err["code"] == "insufficient_balance"


def test_monitoring_trend_excludes_logs_older_than_14_days() -> None:
    from contextlib import contextmanager
    from types import SimpleNamespace

    from app.modules.auth.dependencies import CurrentUser
    from app.modules.projects.monitoring_router import get_project_monitoring_metrics

    now = datetime.now(UTC)
    old_row = SimpleNamespace(
        input_tokens=100,
        output_tokens=50,
        input_cost=0.1,
        output_cost=0.2,
        total_cost=0.3,
        created_at=now - timedelta(days=30),
        stage="specs",
        agent_role="creator",
        provider="openai",
        model="gpt-4o",
    )
    today_row = SimpleNamespace(
        input_tokens=100,
        output_tokens=50,
        input_cost=0.05,
        output_cost=0.05,
        total_cost=0.1,
        created_at=now,
        stage="specs",
        agent_role="creator",
        provider="openai",
        model="gpt-4o",
    )
    fake_session = MagicMock()
    fake_session.execute.return_value.scalars.return_value.all.return_value = [today_row, old_row]

    @contextmanager
    def _fake_db():
        yield fake_session

    fake_project = SimpleNamespace(id=uuid.uuid4())
    fake_user = CurrentUser(id=str(uuid.uuid4()), email="u@example.com", access_token="tok")
    fake_req = MagicMock()
    fake_req.client = None
    with patch("app.modules.projects.monitoring_router.get_sync_session", _fake_db):
        res = get_project_monitoring_metrics(
            str(fake_project.id),
            fake_req,
            project=fake_project,
            current_user=fake_user,
        )
    assert res.trend14d[-1].cost == 0.1
    assert res.totalCost == 0.4


def test_expired_cancel_scopes_only_matching_spec(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.auth.dependencies import CurrentUser, get_current_user
    from app.modules.projects.guards import get_authorized_project

    user_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    spec_id = str(uuid.uuid4())
    mock_project = MagicMock(id=uuid.UUID(project_id), owner_id=uuid.UUID(user_id), deleted_at=None)

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    app.dependency_overrides[get_authorized_project] = lambda: mock_project
    try:
        with (
            patch("app.modules.codegen.router.CodegenService.find_spec_id_for_run", return_value=spec_id),
            patch("app.modules.codegen.router.CodegenService.reset_project_code") as reset,
        ):
            resp = TestClient(app).post(
                f"/api/v1/codegen/projects/{project_id}/cancel",
                json={"run_id": "expired-run"},
            )
        assert resp.status_code == 200
        reset.assert_called_once_with(user_id, uuid.UUID(project_id), spec_id=spec_id)
    finally:
        app.dependency_overrides.clear()


def test_code_document_readable_via_get_but_blocked_on_put_and_hidden_tech_req() -> None:
    from contextlib import contextmanager

    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.auth.dependencies import CurrentUser, get_current_user
    from app.modules.projects.guards import get_authorized_project

    user_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    spec_id = str(uuid.uuid4())
    mock_project = MagicMock(id=uuid.UUID(project_id), owner_id=uuid.UUID(user_id), deleted_at=None)

    fake_session = MagicMock()
    fake_session.execute.return_value.first.return_value = (
        json.dumps({"status": "completed", "commit_sha": "abc1234"}),
        True,
    )
    fake_session.execute.return_value.all.return_value = [
        ("overview", uuid.UUID(spec_id), True, "# Overview"),
        ("code", uuid.UUID(spec_id), True, json.dumps({"status": "completed"})),
    ]

    @contextmanager
    def _fake_db():
        yield fake_session

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    app.dependency_overrides[get_authorized_project] = lambda: mock_project
    try:
        with patch("app.modules.projects.router.get_sync_session", _fake_db):
            client = TestClient(app)
            list_resp = client.get(f"/api/v1/projects/{project_id}/documents")
            assert list_resp.status_code == 200
            keys = {row["doc_key"] for row in list_resp.json()}
            assert "code" in keys

            get_code = client.get(f"/api/v1/projects/{project_id}/documents/code?spec_id={spec_id}")
            assert get_code.status_code == 200
            assert get_code.json()["generated"] is True

            get_tech = client.get(
                f"/api/v1/projects/{project_id}/documents/technical_requirements?spec_id={spec_id}"
            )
            assert get_tech.status_code == 404

            put_code = client.put(
                f"/api/v1/projects/{project_id}/documents/code",
                json={"content": "spoof", "spec_id": spec_id},
            )
            assert put_code.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_quality_gates_catch_dead_api_orphan_routes_missing_testid_and_node_env(tmp_path: Path) -> None:
    from app.modules.codegen.templates import write_base_scaffold

    task = _task(tmp_path, spec_id="spec-1", spec_name="Tutorias")
    task.specs = [{"id": "spec-1", "name": "Tutorias"}]
    task.documents = {
        "specs": {
            "spec-1": {
                "technical_requirements": json.dumps(
                    {
                        "module": "tutorias",
                        "requirements": [],
                        "quality": {"has_ui": True, "e2e": {"required": True, "flows": ["f1"]}},
                        "ui": {
                            "routes": ["/usuarios", "/relaciones"],
                            "flows": [
                                {
                                    "id": "f1",
                                    "steps": [
                                        {"action": "goto", "path": "/relaciones"},
                                        {"action": "expect_visible", "selector": "[data-testid=relationship-list]"},
                                        {"action": "expect_visible", "selector": "[data-testid=user-row-T-1001]"},
                                    ],
                                }
                            ],
                        },
                    }
                )
            }
        }
    }
    write_base_scaffold(tmp_path, task)
    write_kosmo_verification_assets(tmp_path, task, task.documents, overwrite_manifest=True)

    ci_yml = (tmp_path / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "if [ -f eslint.config.js ]" in ci_yml
    client_ts = (tmp_path / "src" / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "VITE_API_URL || '/api'" in client_ts

    fe_src = tmp_path / "src" / "frontend" / "src"
    (fe_src / "api" / "tutorias.ts").write_text(
        "export async function listUsers() { return []; }\n"
        "export async function syncDirectory() { return {}; }\n",
        encoding="utf-8",
    )
    (fe_src / "App.tsx").write_text(
        "import { Route, Routes } from 'react-router-dom';\n"
        "import { listUsers } from './api/tutorias';\n"
        "export default function App() {\n"
        "  void listUsers;\n"
        "  return <Routes><Route path='/usuarios' element={<div data-testid={`user-row-${'x'}`} />} />"
        "<Route path='/huérfana' element={<div />} /></Routes>;\n"
        "}\n",
        encoding="utf-8",
    )
    (fe_src / "Nav.tsx").write_text(
        "import { Link } from 'react-router-dom';\n"
        "export function Nav() { return <Link to='/usuarios'>Usuarios</Link>; }\n",
        encoding="utf-8",
    )
    (fe_src / "test" / "setup.ts").write_text("process.env.NODE_ENV = 'test';\n", encoding="utf-8")

    issues = static_gates.quality_contract_issues(tmp_path, "spec-1", scope="all")
    joined = "\n".join(issues)
    assert "NODE_ENV" in joined
    assert "syncDirectory" in joined
    assert "/huérfana" in joined
    assert "relationship-list" in joined
    assert "user-row-T-1001" not in joined


def test_postgres_sandbox_uses_separate_psql_flags_and_verifier_still_runs_when_pg_fails(
    tmp_path: Path, monkeypatch
) -> None:
    import asyncio

    from app.modules.codegen.templates import write_base_scaffold
    from app.modules.codegen.verification import PostgresSandbox

    task = _task(tmp_path, spec_id="spec-1", spec_name="Tutorias")
    write_base_scaffold(tmp_path, task)
    backend_mod = tmp_path / "src" / "backend" / "backend" / "tutorias"
    backend_mod.mkdir(parents=True)
    (backend_mod / "models.py").write_text(
        "from backend.database import Base\nclass Tutoria(Base):\n    __tablename__ = 'tutorias'\n",
        encoding="utf-8",
    )
    assert any("Faltan migraciones Alembic" in m for m in CodegenService._migration_guard(tmp_path))

    # Simula fallo de PostgresSandbox: _evaluate_verification_problems NO debe abortar antes de SandboxVerifier
    monkeypatch.setattr(PostgresSandbox, "start", MagicMock(side_effect=RuntimeError("pg down")))
    ran_checks: list[str] = []

    class _FakeVerifier:
        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            return self

        def close(self):
            pass

        def run_check(self, name: str, _cwd: str, _cmd):
            ran_checks.append(name)
            return True, ""

    monkeypatch.setattr("app.modules.codegen.service.SandboxVerifier", _FakeVerifier)
    fatal, _warns = asyncio.run(
        CodegenService()._evaluate_verification_problems(task, run_prechecks=False)
    )
    assert any("PostgreSQL de verificación no disponible" in f for f in fatal)
    assert "ruff backend" in ran_checks
    assert "migrations postgres" not in ran_checks

    # Verifica limpieza del workspace de primera spec conservando .git
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (tmp_path / "stale.txt").write_text("old", encoding="utf-8")
    CodegenService._clean_first_spec_workspace(tmp_path)
    assert not (tmp_path / "stale.txt").exists()
    assert (tmp_path / ".git" / "HEAD").exists()
