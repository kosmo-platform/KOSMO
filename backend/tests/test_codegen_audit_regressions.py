"""Pruebas de regresión de auditoría profunda para prompts, gates, deploy, cancelación y telemetría."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.modules.codegen import static_gates, technical_planning, verification_orchestrator
from app.modules.codegen.alembic_templates import ALEMBIC_ENV, SCRIPT_PY_MAKO
from app.modules.codegen.events import error_event, event
from app.modules.codegen.project_context import build_project_context_from_docs
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.technical_requirements import render_markdown, with_generation_state
from app.modules.codegen.templates import (
    _build_render_subdomain_prefix,
    write_base_scaffold,
    write_kosmo_verification_assets,
    write_large_prompt_to_file,
)
from app.modules.deployments.service import build_render_subdomain_prefix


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

    short = write_large_prompt_to_file(tmp_path, "corrige esto")
    assert short == "corrige esto"
    long_prompt = "X" * 5000
    pointer = write_large_prompt_to_file(tmp_path, long_prompt)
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
    assert not _build_render_subdomain_prefix("---", project_id_suffix="123456").startswith("-")
    assert _build_render_subdomain_prefix("---", project_id_suffix="123456") == "123456"
    assert not build_render_subdomain_prefix("???", project_id_suffix="abc999").startswith("-")
    assert ".models." in ALEMBIC_ENV
    assert "# ruff: noqa: F401" not in SCRIPT_PY_MAKO
    assert "from __future__ import annotations\n\nfrom collections.abc import Sequence\n\nimport sqlalchemy as sa\nfrom alembic import op\n" in SCRIPT_PY_MAKO

    task = _task(tmp_path)
    write_base_scaffold(tmp_path, task)
    pyproject = (tmp_path / "src" / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert '"migrations/**" = ["I001", "F401", "RUF100"]' in pyproject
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
    verifier = MagicMock()
    verifier.run_check.return_value = (True, "")

    fatal: list[str] = []
    warnings: list[str] = []
    asyncio.run(
        verification_orchestrator.execute_checks_in_sandbox(
            task,
            verifier,
            [("ruff backend", "src/backend", ["ruff", "check", "."]), ("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"])],
            fatal,
            warnings,
            emit_event=CodegenService()._emit_and_record_event,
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
    err = asyncio.run(CodegenService()._consume_execution_stream(MagicMock(), MagicMock(), task2, FakeStrategy()))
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
    mock_project = MagicMock(id=uuid.UUID(project_id), owner_id=uuid.UUID(user_id))

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    app.dependency_overrides[get_authorized_project] = lambda: mock_project
    try:
        with (
            patch(
                "app.modules.codegen.router.CodegenService.find_persisted_spec_id_for_generation",
                return_value=spec_id,
            ),
            patch(
                "app.modules.codegen.router.CodegenLock.implemented",
                return_value=set(),
            ),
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
    mock_project = MagicMock(id=uuid.UUID(project_id), owner_id=uuid.UUID(user_id))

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
    assert any("Faltan migraciones Alembic" in m for m in verification_orchestrator.migration_guard(tmp_path))

    monkeypatch.setattr(settings, "codegen_db_engine", "postgres")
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

    monkeypatch.setattr("app.modules.codegen.verification_orchestrator.SandboxVerifier", _FakeVerifier)
    fatal, _warns = asyncio.run(
        verification_orchestrator.run_verification_and_collect_issues(task, run_static_checks=False)
    )
    assert any("PostgreSQL de verificación no disponible" in f for f in fatal)
    assert "ruff backend" in ran_checks
    assert "migrations postgres" not in ran_checks

    # Verifica limpieza del workspace de primera spec conservando .git
    from app.modules.codegen import workspace_git

    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (tmp_path / "stale.txt").write_text("old", encoding="utf-8")
    workspace_git.clean_first_spec_workspace(tmp_path)
    assert not (tmp_path / "stale.txt").exists()
    assert (tmp_path / ".git" / "HEAD").exists()


def test_acceptance_criteria_test_count_ui_obligations_and_subroute_parity(tmp_path: Path) -> None:
    from app.modules.codegen.technical_requirements import (
        validate_technical_requirements_document as validate_tr,
    )
    from app.modules.codegen.traceability import verify_executed_tests

    reqs = (
        "### Requisito 1: Alta y Sync\n"
        "1. When cree usuario.\n"
        "2. When sincronice directorio.\n"
        "3. If un dato falla en el lote.\n"
    )
    incomplete_json = json.dumps(
        {
            "module": "usuarios",
            "requirements": [
                {
                    "id": "REQ-01",
                    "business_goal": "Alta y sync",
                    "acceptance_criteria": ["criterio 1", "criterio 2", "criterio 3"],
                    "api_contracts": ["POST /users", "POST /users/sync"],
                    "required_tests": ["test_req_01_pos", "test_req_01_neg"],
                }
            ],
            "ui": {"routes": ["/users"], "flows": []},
        }
    )
    _val, issues = validate_tr(incomplete_json, reqs)
    joined = "\n".join(issues)
    assert "criterios en 'acceptance_criteria'" in joined
    assert "ui_obligations" in joined

    # Paridad sub-ruta por endpoint (POST /users/sync sin pantalla React -> detectado)
    be_dir = tmp_path / "src" / "backend" / "backend" / "usuarios"
    be_dir.mkdir(parents=True)
    (be_dir / "routes.py").write_text(
        "@router.get('/users')\ndef list_users(): pass\n"
        "@router.post('/users/sync')\ndef sync_users(): pass\n",
        encoding="utf-8",
    )
    fe_src = tmp_path / "src" / "frontend" / "src"
    fe_src.mkdir(parents=True)
    (fe_src / "App.tsx").write_text(
        "export default function App() { apiRequest('/users'); return <div>Users</div>; }\n",
        encoding="utf-8",
    )
    (tmp_path / ".kosmo").mkdir()
    (tmp_path / ".kosmo" / "spec_meta.json").write_text(
        json.dumps({"spec_id": "spec-1", "spec_name": "Usuarios", "module_slug": "usuarios"}),
        encoding="utf-8",
    )
    parity = static_gates.check_api_frontend_parity(tmp_path, "spec-1")
    assert any("/sync" in p for p in parity)

    # verify_executed_tests detecta test obligatorio ausente o fallido en reportes reales
    (tmp_path / ".kosmo" / "pytest-report.xml").write_text(
        '<testsuite><testcase name="test_req_01_ac1_positivo" /></testsuite>',
        encoding="utf-8",
    )
    tech_doc = {
        "requirements": [
            {
                "id": "REQ-01",
                "required_tests": ["test_req_01_ac1_positivo", "test_req_01_ac3_lote"],
            }
        ]
    }
    exec_issues = verify_executed_tests(tmp_path, tech_doc)
    assert any("test_req_01_ac3_lote" in msg for msg in exec_issues)


def test_requirements_audit_detects_gaps_and_degrades_safely(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from app.modules.codegen import requirements_audit
    from app.modules.codegen.contracts import ArchitectureContract

    contract = ArchitectureContract.for_spec("Tutorias", "spec-1")
    be_mod = tmp_path / contract.backend_dir
    be_mod.mkdir(parents=True)
    (be_mod / "routes.py").write_text("@router.get('/students/{id}/tutor')\ndef g(): pass\n", encoding="utf-8")

    task = _task(tmp_path, spec_id="spec-1", spec_name="Tutorias")
    task.level = "full"
    task.provider = "deepseek"
    task.model = "deepseek-flash"
    task.api_keys = {"deepseek": "sk-test-fake"}
    task.documents = {
        "specs": {
            "spec-1": {
                "requirements": "### Requisito 8\n3. If la cuenta del tutor o estudiante esta suspendida...",
            }
        }
    }

    fake_model = MagicMock()
    fake_model.invoke.return_value = SimpleNamespace(
        content=json.dumps(
            {
                "compliant": False,
                "gaps": [{"req_id": "REQ-08", "issue": "Falta validar tutor.account_status != activa"}],
            }
        )
    )
    with patch("app.modules.agents.common.model_factory.get_chat_model", return_value=fake_model):
        gaps = requirements_audit.audit_requirements_coverage(task)
    assert len(gaps) == 1
    assert "REQ-08" in gaps[0]
    assert "tutor.account_status" in gaps[0]

    with patch("app.modules.agents.common.model_factory.get_chat_model", side_effect=RuntimeError("timeout")):
        assert requirements_audit.audit_requirements_coverage(task) == []


def test_build_task_defer_planning_executes_in_pipeline(tmp_path: Path) -> None:
    from app.modules.auth.dependencies import CurrentUser
    from app.modules.codegen.schemas import CodegenRequest

    user_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    spec_id = str(uuid.uuid4())

    session = MagicMock()
    session.get.return_value = MagicMock(
        owner_id=uuid.UUID(user_id),
        name="TutoriasYa",
        github_repo_name=None,
        github_branch="main",
    )
    specs_res = MagicMock()
    specs_res.scalars.return_value.all.return_value = [
        MagicMock(
            id=uuid.UUID(spec_id),
            name="Registro",
            description="Modulo",
            position=0,
            dependencies=[],
        )
    ]
    docs_res = MagicMock()
    docs_res.all.return_value = [
        ("requirements", uuid.UUID(spec_id), "### Requisito 1\n1. El sistema debe registrar usuarios.", False)
    ]
    session.execute.side_effect = [specs_res, docs_res]

    call_order: list[str] = []
    with (
        patch("app.modules.codegen.service.get_sync_session") as ctx,
        patch("app.modules.codegen.service.ApiKeysService") as keys_cls,
        patch("app.modules.codegen.technical_planning.resolve_code_agent_provider_and_model", return_value=("deepseek", "deepseek-chat")),
        patch("app.modules.codegen.lock.CodegenLock.assert_codegen_allowed"),
        patch("app.modules.codegen.technical_planning.ensure_technical_requirements") as mock_tr,
        patch("app.modules.codegen.technical_planning.ensure_headless_tasks") as mock_tasks,
    ):
        ctx.return_value.__enter__.return_value = session
        keys_cls.return_value.get_keys.return_value = {"deepseek": "sk-test"}
        svc = CodegenService()
        task = svc.prepare_generation_task(
            CurrentUser(id=user_id, email="u@example.com", access_token="tok"),
            project_id,
            CodegenRequest(spec_id=spec_id),
            defer_planning=True,
        )
        mock_tr.assert_not_called()
        mock_tasks.assert_not_called()
        assert task._pending_planning is not None

        def _run_tr(**kwargs):
            call_order.append("tr")

        def _run_tasks(**kwargs):
            call_order.append("tasks")
            task.cancel_requested = True

        mock_tr.side_effect = _run_tr
        mock_tasks.side_effect = _run_tasks
        with (
            patch.object(svc, "_validate_generation_prerequisites"),
            patch("app.modules.codegen.telemetry_and_persistence.persist_generation_state_safely"),
            patch("app.modules.codegen.service.strategy_for", return_value=MagicMock()),
        ):
            asyncio.run(svc._run_generation_pipeline(task))

    assert call_order == ["tr", "tasks"]
    assert task._pending_planning is None
    details = [e["payload"].get("detail") for e in task.event_log if e["kind"] == "status"]
    assert "Sintetizando contrato técnico..." in details
    assert "Planificando tareas de implementación..." in details


def test_ensure_technical_requirements_retries_at_most_3_and_warns_truncation(tmp_path: Path) -> None:
    observed_errors: list[list[str] | None] = []

    def _fake_generate(**kwargs):
        observed_errors.append(kwargs.get("validation_errors"))
        return '{"module": "tutorias", "requirements": ['

    spec_id = str(uuid.uuid4())
    docs = {
        "project": {"brief": "Demo", "steering": ""},
        "specs": {
            spec_id: {
                "requirements": "### Requisito 1\n1. The system shall register users.",
                "overview": "",
                "design_files": "{}",
                "design": "{}",
            }
        },
    }
    specs = [{"id": spec_id, "name": "Tutorias", "description": "Registro", "dependencies": []}]
    with (
        patch.object(technical_planning, "generate_technical_contract", side_effect=_fake_generate),
        patch("app.modules.agents.tools._save_document"),
    ):
        technical_planning.ensure_technical_requirements(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id=spec_id,
            spec_name="Tutorias",
            spec_description="Registro",
            spec_dependencies=[],
            documents=docs,
            provider="deepseek",
            model="deepseek-chat",
            api_keys={"deepseek": "sk-test"},
            specs=specs,
            implemented_spec_ids=[],
            workspace=tmp_path,
        )

    assert len(observed_errors) == 3
    assert observed_errors[0] is None
    assert observed_errors[1] is not None
    assert any("TRUNCÓ POR LÍMITE DE TOKENS" in err for err in observed_errors[1])


def test_model_factory_cross_provider_limits_and_reasoning_params(monkeypatch) -> None:
    from app.core.pricing.schemas import ModelRate
    from app.modules.agents.common.model_factory import get_chat_model

    fake_rates = {
        ("openai", "gpt-4-turbo"): ModelRate("openai", "gpt-4-turbo", 10, 30, 10, 10, max_output_tokens=4096),
        ("openai", "gpt-5.4"): ModelRate("openai", "gpt-5.4", 2.5, 15, 0.25, 2.5, max_output_tokens=128000),
        ("google", "gemini-2.5-flash"): ModelRate("google", "gemini-2.5-flash", 0.3, 2.5, 0.03, 0.3, max_output_tokens=65536),
        ("google", "gemini-2.5-pro"): ModelRate("google", "gemini-2.5-pro", 1.25, 10, 0.125, 1.25, max_output_tokens=65536),
        ("anthropic", "claude-sonnet-4-6"): ModelRate("anthropic", "claude-sonnet-4-6", 3, 15, 0.3, 3.75, max_output_tokens=128000),
        ("deepseek", "deepseek-flash"): ModelRate("deepseek", "deepseek-flash", 0.15, 0.6, 0.003, 0.15, max_output_tokens=8192),
        ("deepseek", "deepseek-v4-pro"): ModelRate("deepseek", "deepseek-v4-pro", 0.66, 1.98, 0.022, 0.66, max_output_tokens=393216),
    }
    captured: list[tuple[str, dict]] = []

    def _fake_init(target: str, **kwargs):
        captured.append((target, kwargs))
        return MagicMock()

    monkeypatch.setattr(
        "app.modules.agents.common.model_factory.PricingCatalogService.get_rate",
        lambda p, m, **_kw: fake_rates.get((p, m)),
    )
    monkeypatch.setattr("app.modules.agents.common.model_factory.init_chat_model", _fake_init)

    cases = [
        ("openai", "gpt-4-turbo", 0.0),
        ("openai", "gpt-5.4", 0.0),
        ("google", "gemini-2.5-flash", None),
        ("google", "gemini-2.5-pro", None),
        ("anthropic", "claude-sonnet-4-6", 0.0),
        ("deepseek", "deepseek-flash", 0.0),
        ("deepseek", "deepseek-v4-pro", 0.0),
    ]
    for prov, mod, temp in cases:
        get_chat_model.cache_clear()
        get_chat_model(prov, mod, "sk-test-key", temperature=temp)

    by_model = {t.split(":", 1)[1]: kw for t, kw in captured}
    assert by_model["gpt-4-turbo"]["max_tokens"] == 4096
    assert by_model["gpt-4-turbo"]["temperature"] == 0.0
    assert by_model["gpt-5.4"]["max_tokens"] == 32768
    assert "temperature" not in by_model["gpt-5.4"]
    assert by_model["gemini-2.5-flash"]["max_output_tokens"] == 32768
    assert by_model["gemini-2.5-flash"]["thinking_budget"] == 0
    assert by_model["gemini-2.5-pro"]["max_output_tokens"] == 32768
    assert "thinking_budget" not in by_model["gemini-2.5-pro"]
    assert by_model["claude-sonnet-4-6"]["max_tokens"] == 16384
    assert by_model["deepseek-flash"]["max_tokens"] == 8192
    assert by_model["deepseek-flash"]["extra_body"]["thinking"]["type"] == "disabled"
    assert by_model["deepseek-v4-pro"]["max_tokens"] == 32768
    assert by_model["deepseek-v4-pro"]["extra_body"]["thinking"]["type"] == "enabled"
    assert "temperature" not in by_model["deepseek-v4-pro"]


def test_invoke_with_continuation_stitches_truncated_json_cleanly() -> None:
    from types import SimpleNamespace

    from langchain_core.messages import HumanMessage

    part1 = SimpleNamespace(
        content='```json\n{"module": "tutorias", "goal": "Registro ',
        response_metadata={"finish_reason": "length"},
    )
    part2 = SimpleNamespace(
        content='```json\ndocente y estudiante"}\n```',
        response_metadata={"finish_reason": "stop"},
    )
    fake_model = MagicMock()
    fake_model.invoke.side_effect = [part1, part2]

    out = technical_planning.invoke_with_continuation(
        fake_model,
        [HumanMessage(content="genera json")],
        MagicMock(),
        json_mode=True,
        max_continuations=2,
    )
    parsed = json.loads(out)
    assert parsed == {"module": "tutorias", "goal": "Registro docente y estudiante"}
    assert fake_model.invoke.call_count == 2


def test_chunked_technical_requirements_handles_8_reqs_and_partial_recovery(tmp_path: Path) -> None:
    from app.modules.codegen.technical_requirements import (
        chunk_requirement_sections,
        split_requirement_sections,
    )
    from app.modules.codegen.technical_requirements import (
        validate_technical_requirements_document as validate_tr,
    )

    reqs_md = "\n\n".join(
        f"### Requisito {i}: Modulo {i}\n1. Cuando ocurre accion {i}, el sistema registra evento {i}."
        for i in range(1, 9)
    )
    preamble, sections = split_requirement_sections(reqs_md)
    assert preamble == ""
    assert [rid for rid, _ in sections] == [f"REQ-{i:02d}" for i in range(1, 9)]
    batches = chunk_requirement_sections(sections, batch_size=4)
    assert len(batches) == 2

    def _req_item(num: int) -> dict:
        rid = f"REQ-{num:02d}"
        return {
            "id": rid,
            "business_goal": f"Objetivo {num}",
            "acceptance_criteria": [f"AC-{num}"],
            "ui_obligations": [f"Vista (/m{num}): formulario para {rid}"],
            "api_contracts": [f"POST /api/m{num} -> 201"],
            "required_tests": [f"test_req_{num:02d}_ok", f"test_req_{num:02d}_err"],
        }

    def _fake_invoke_messages(*, messages, **_kw):
        text = "\n".join(str(getattr(m, "content", "")) for m in messages)
        if "SIN `requirements`" in text or "SIN el arreglo 'requirements'" in text:
            return json.dumps(
                {
                    "module": "tutorias",
                    "cross_cutting": ["PostgreSQL + Alembic"],
                    "quality": {"has_ui": True, "has_api": True, "has_database": True},
                    "ui": {"routes": ["/tutorias"], "api_mocks": [], "flows": [{"id": "main", "steps": []}]},
                }
            )
        if "REQ-01" in text and "REQ-04" in text:
            return json.dumps({"module": "tutorias", "requirements": [_req_item(i) for i in range(1, 5)]})
        return json.dumps({"module": "tutorias", "requirements": [_req_item(i) for i in range(5, 9)]})

    spec_id = str(uuid.uuid4())
    docs = {
        "project": {"brief": "Demo", "steering": ""},
        "specs": {spec_id: {"requirements": reqs_md, "overview": "", "design_files": "src/frontend/src/App.tsx", "design": ""}},
    }
    with (
        patch.object(technical_planning, "invoke_technical_messages", side_effect=_fake_invoke_messages),
        patch("app.modules.agents.tools._save_document"),
    ):
        technical_planning.ensure_technical_requirements(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id=spec_id,
            spec_name="Tutorias",
            spec_description="Modulo",
            spec_dependencies=[],
            documents=docs,
            provider="deepseek",
            model="deepseek-flash",
            api_keys={"deepseek": "sk-test"},
            specs=[{"id": spec_id, "name": "Tutorias", "description": "Modulo", "dependencies": []}],
            implemented_spec_ids=set(),
            workspace=tmp_path,
        )

    assert docs["specs"][spec_id]["technical_requirements_valid"] is True
    saved_tr = docs["specs"][spec_id]["technical_requirements"]
    parsed_tr, issues = validate_tr(saved_tr, reqs_md)
    assert issues == []
    assert parsed_tr is not None
    assert [r["id"] for r in parsed_tr["requirements"]] == [f"REQ-{i:02d}" for i in range(1, 9)]

    # Recuperación parcial: si un lote falla, preserva el lote válido y recupera solo lo faltante
    def _partial_fail(*, messages, **_kw):
        text = "\n".join(str(getattr(m, "content", "")) for m in messages)
        if "SIN `requirements`" in text or "SIN el arreglo 'requirements'" in text:
            return json.dumps({"module": "tutorias", "ui": {"routes": ["/tutorias"], "flows": []}})
        if "REQ-01" in text and "REQ-04" in text:
            return json.dumps({"module": "tutorias", "requirements": [_req_item(i) for i in range(1, 5)]})
        return "invalid-json"

    docs_partial = {
        "project": {"brief": "Demo", "steering": ""},
        "specs": {spec_id: {"requirements": reqs_md, "overview": "", "design_files": "src/frontend/src/App.tsx", "design": ""}},
    }
    with (
        patch.object(technical_planning, "invoke_technical_messages", side_effect=_partial_fail),
        patch("app.modules.agents.tools._save_document"),
    ):
        technical_planning.ensure_technical_requirements(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id=spec_id,
            spec_name="Tutorias",
            spec_description="Modulo",
            spec_dependencies=[],
            documents=docs_partial,
            provider="deepseek",
            model="deepseek-flash",
            api_keys={"deepseek": "sk-test"},
            specs=[{"id": spec_id, "name": "Tutorias", "description": "Modulo", "dependencies": []}],
            implemented_spec_ids=set(),
            workspace=tmp_path,
        )
    partial_doc = json.loads(docs_partial["specs"][spec_id]["technical_requirements"])
    assert [r["id"] for r in partial_doc["requirements"]] == [f"REQ-{i:02d}" for i in range(1, 9)]
    # REQ-01..04 conservaron sus contratos LLM reales (POST /api/m1 -> 201), no el texto fallback
    assert partial_doc["requirements"][0]["api_contracts"] == ["POST /api/m1 -> 201"]


def test_static_gates_sibling_auth_dev_session_and_manifest_name_selectors(tmp_path: Path) -> None:
    be_mod = tmp_path / "src" / "backend" / "backend" / "usuarios"
    be_mod.mkdir(parents=True)
    (be_mod / "routes.py").write_text(
        "@router.post('/setup')\ndef setup(): return {}\n"
        "@router.get('/usuarios')\ndef list_users(): return []\n"
        "@router.post('/usuarios')\ndef create_user(_=Depends(require_admin)): return {}\n"
        "@router.post('/auth/dev-session')\ndef dev_sess(): return {}\n",
        encoding="utf-8",
    )
    fe_src = tmp_path / "src" / "frontend" / "src"
    fe_src.mkdir(parents=True)
    (fe_src / "App.tsx").write_text(
        '<form><input name="email" /></form>\n',
        encoding="utf-8",
    )
    (tmp_path / ".kosmo").mkdir()
    (tmp_path / ".kosmo" / "specs" / "spec-1").mkdir(parents=True)
    (tmp_path / ".kosmo" / "specs" / "spec-1" / "quality.json").write_text(
        json.dumps({"has_auth": True, "has_ui": True, "e2e": {"required": True, "flows": ["f1"]}}),
        encoding="utf-8",
    )
    (tmp_path / ".kosmo" / "e2e").mkdir(parents=True)
    (tmp_path / ".kosmo" / "e2e" / "runner.mjs").write_text("console.log('ok')", encoding="utf-8")
    (tmp_path / ".kosmo" / "e2e" / "run-real.sh").write_text("#!/bin/sh\necho ok", encoding="utf-8")
    (tmp_path / ".kosmo" / "e2e" / "manifest.json").write_text(
        json.dumps(
            {
                "flows": [
                    {
                        "id": "f1",
                        "steps": [
                            {"action": "fill", "selector": "input[name=email]", "value": "a@b.com"},
                            {"action": "fill", "selector": "input[name=contacto]", "value": "123"},
                            {"action": "select", "selector": "select[name=tutor]", "value": "t1"},
                            {"action": "expect_visible", "selector": "body"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    auth_msgs = "\n".join(static_gates.auth_contract_issues(tmp_path, "spec-1"))
    assert "list_users (/usuarios)" in auth_msgs
    assert "/auth/dev-session" in auth_msgs

    # Si /auth/dev-session valida ALLOW_DEV_SESSION/ENVIRONMENT y los hermanos tienen Depends, pasa
    (be_mod / "routes.py").write_text(
        "import os\n"
        "@router.post('/setup')\ndef setup(): return {}\n"
        "@router.get('/usuarios')\ndef list_users(_=Depends(require_admin)): return []\n"
        "@router.post('/usuarios')\ndef create_user(_=Depends(require_admin)): return {}\n"
        "@router.post('/auth/dev-session')\n"
        "def dev_sess():\n"
        "    if not os.environ.get('ALLOW_DEV_SESSION'): raise HTTPException(403)\n"
        "    return {}\n",
        encoding="utf-8",
    )
    assert static_gates.auth_contract_issues(tmp_path, "spec-1") == []

    # En stage=frontend también debe reportar atributos name= faltantes (contacto, tutor) y omitir email
    fe_msgs = "\n".join(static_gates.quality_contract_issues(tmp_path, "spec-1", scope="frontend"))
    assert "contacto" in fe_msgs
    assert "tutor" in fe_msgs
    assert "email" not in fe_msgs


def test_verification_checks_skips_playwright_smoke_with_real_e2e_and_caches_fe_deps(tmp_path: Path) -> None:
    fe = tmp_path / "src" / "frontend"
    (fe / "node_modules" / ".bin").mkdir(parents=True)
    (fe / "node_modules" / ".bin" / "tsc").write_text("", encoding="utf-8")
    (fe / "dist").mkdir(parents=True)
    (fe / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    (fe / "package.json").write_text(
        json.dumps({"name": "fe", "scripts": {"build": "vite build"}}),
        encoding="utf-8",
    )
    e2e = tmp_path / ".kosmo" / "e2e"
    e2e.mkdir(parents=True)
    (e2e / "runner.mjs").write_text("console.log('ok')", encoding="utf-8")
    (e2e / "run-real.sh").write_text("#!/bin/sh\necho ok", encoding="utf-8")

    # Sin sello .fe-deps.sha256 debe incluir prepare frontend; con real E2E debe omitir playwright smoke
    checks_before = verification_orchestrator.verification_checks(tmp_path, "full", include_e2e=True)
    names_before = [name for name, _, _ in checks_before]
    assert "prepare frontend" in names_before
    assert "e2e frontend (real)" in names_before
    assert "smoke frontend (playwright)" not in names_before

    # Con sello actualizado, omite prepare frontend; si cambia package.json lo vuelve a incluir
    (tmp_path / ".kosmo" / ".fe-deps.sha256").write_text(
        verification_orchestrator.frontend_dependencies_hash(fe),
        encoding="utf-8",
    )
    names_cached = [name for name, _, _ in verification_orchestrator.verification_checks(tmp_path, "full", include_e2e=True)]
    assert "prepare frontend" not in names_cached

    (fe / "package.json").write_text(
        json.dumps({"name": "fe", "scripts": {"build": "vite build"}, "dependencies": {"react": "19"}}),
        encoding="utf-8",
    )
    names_dirty = [name for name, _, _ in verification_orchestrator.verification_checks(tmp_path, "full", include_e2e=True)]
    assert "prepare frontend" in names_dirty


def test_templates_scaffold_proxy_ci_client_and_gitignore(tmp_path: Path) -> None:
    from app.modules.codegen import templates

    fe_src = tmp_path / "src" / "frontend" / "src"
    fe_src.mkdir(parents=True)
    be = tmp_path / "src" / "backend"
    be.mkdir(parents=True)
    (tmp_path / "src" / "frontend" / "package.json").write_text('{"name":"fe"}', encoding="utf-8")

    templates.write_workspace_gitignore(tmp_path)
    templates.write_base_scaffold(tmp_path, _task(tmp_path))

    vite_text = (tmp_path / "src" / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    assert "'/api': 'http://localhost:8000'" in vite_text

    ci_text = (tmp_path / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "TEST_DATABASE_URL:" in ci_text

    client_text = (fe_src / "api" / "client.ts").read_text(encoding="utf-8")
    assert "credentials: 'include'" in client_text
    assert "method === 'GET' || method === 'HEAD' ? retries : 0" in client_text

    gitignore_text = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "*.egg-info/" in gitignore_text

    # CORS seguro, ENVIRONMENT=production en render.yaml y tsconfig sin baseUrl
    templates.write_deploy_files(tmp_path, _task(tmp_path))
    main_text = (be / "backend" / "main.py").read_text(encoding="utf-8")
    assert "onrender\\.com" not in main_text
    assert 'BACKEND_CORS_ORIGIN_REGEX' in main_text
    assert (be / "backend" / "main.py").exists()

    render_text = (tmp_path / "render.yaml").read_text(encoding="utf-8")
    assert "ENVIRONMENT" in render_text
    assert "production" in render_text

    tsconfig_data = json.loads((tmp_path / "src" / "frontend" / "tsconfig.json").read_text(encoding="utf-8"))
    assert "baseUrl" not in tsconfig_data["compilerOptions"]


def test_static_gates_catch_cors_wildcard_length_mismatch_null_index_and_service_invariants(tmp_path: Path) -> None:
    be_pkg = tmp_path / "src" / "backend" / "backend"
    mod = be_pkg / "tutorias"
    mod.mkdir(parents=True)
    (be_pkg / "__init__.py").write_text("", encoding="utf-8")
    (be_pkg / "main.py").write_text(
        'from fastapi import FastAPI\nfrom fastapi.middleware.cors import CORSMiddleware\n'
        'app = FastAPI()\n'
        'app.add_middleware(CORSMiddleware, allow_origins=[], allow_origin_regex=r"https://.*\\.onrender\\.com", allow_credentials=True)\n'
        '@app.get("/health")\ndef h(): return {"status": "ok"}\n',
        encoding="utf-8",
    )
    deploy_msgs = "\n".join(static_gates.deploy_contract_fatal(tmp_path, include_frontend=False))
    assert "onrender.com" in deploy_msgs

    (mod / "models.py").write_text(
        "class Item:\n"
        "    is_system = False\n"
        "    sku = Column(String(12), nullable=True)\n"
        "    warehouse_id = Column(String(36), nullable=False)\n"
        "Index('uq_item', 'warehouse_id', 'sku', unique=True)\n",
        encoding="utf-8",
    )
    (mod / "schemas.py").write_text(
        'SKU_PATTERN = r"^[A-Z0-9]{3,25}$"\n'
        "class ItemUpdate:\n"
        "    sku: str | None = None\n",
        encoding="utf-8",
    )
    (mod / "routes.py").write_text(
        "@router.get('/items/{item_id}')\ndef read_item(item_id: str, db=None): return get_or_create_item(db, item_id)\n",
        encoding="utf-8",
    )
    (mod / "services.py").write_text(
        "def cancel_order(current):\n"
        "    current.is_active = False\n"
        "    return current\n\n"
        "def bulk_import(existing, payload):\n"
        "    existing.status = payload.status\n\n"
        "def get_or_create_item(db, item_id):\n"
        "    obj = {'id': item_id}\n"
        "    db.add(obj)\n"
        "    db.commit()\n"
        "    return obj\n",
        encoding="utf-8",
    )

    len_msgs = "\n".join(static_gates._pydantic_column_length_issues(be_pkg))
    assert "String(12)" in len_msgs

    int_msgs = "\n".join(static_gates._backend_integrity_issues(be_pkg, db_engine="postgres"))
    assert "postgresql_nulls_not_distinct=True" in int_msgs
    assert "cancel_order" in int_msgs
    assert "bulk_import" in int_msgs
    assert "get_or_create_item" in int_msgs

    # Al corregir todos los invariantes, debe quedar limpio
    (mod / "models.py").write_text(
        "class Item:\n"
        "    is_system = False\n"
        "    sku = Column(String(12), nullable=True)\n"
        "    warehouse_id = Column(String(36), nullable=False)\n"
        "Index('uq_item', 'warehouse_id', 'sku', unique=True, postgresql_nulls_not_distinct=True)\n",
        encoding="utf-8",
    )
    (mod / "schemas.py").write_text('SKU_PATTERN = r"^[A-Z0-9]{3,12}$"\n', encoding="utf-8")
    (mod / "services.py").write_text(
        "def cancel_order(current):\n"
        "    if not current.is_active: raise ValueError('inactivo')\n"
        "    current.is_active = False\n"
        "    return current\n\n"
        "def bulk_import(existing, payload):\n"
        "    if existing.is_system: raise ValueError('409')\n"
        "    existing.status = payload.status\n\n"
        "def get_or_create_item(db, item_id):\n"
        "    try:\n"
        "        db.add(item_id)\n"
        "        db.commit()\n"
        "    except IntegrityError:\n"
        "        db.rollback()\n"
        "    return item_id\n",
        encoding="utf-8",
    )
    assert static_gates._pydantic_column_length_issues(be_pkg) == []
    assert static_gates._backend_integrity_issues(be_pkg) == []


def test_static_gates_frontend_hygiene_and_skip_playwright_smoke_flag(tmp_path: Path) -> None:
    fe = tmp_path / "src" / "frontend"
    fe_src = fe / "src"
    fe_src.mkdir(parents=True)
    (fe / "package.json").write_text(json.dumps({"scripts": {"build": "vite build"}}), encoding="utf-8")
    (fe_src / "UsersPage.tsx").write_text(
        "const fakeEmail = (id: string) => `${id}@demo.edu`;\n"
        "export const p = { email: raw.trim() || fakeEmail('a') };\n",
        encoding="utf-8",
    )
    (fe_src / "OrdersPage.tsx").write_text(
        "export async function load() { return Promise.all([api.listOrders().catch(() => [])]); }\n",
        encoding="utf-8",
    )
    (fe_src / "session.tsx").write_text(
        "export async function refresh() { if (!getSessionToken()) { setUser(null); return; } }\n",
        encoding="utf-8",
    )
    (fe_src / "flows.test.tsx").write_text(
        "it('solo happy path', () => { expect(1).toBe(1); });\n",
        encoding="utf-8",
    )
    quality = {"has_ui": True, "has_auth": True, "frontend_component_tests": True, "e2e": {"required": True}}
    hyg_msgs = "\n".join(static_gates._frontend_hygiene_issues(tmp_path, quality))
    assert "dummy" in hyg_msgs
    assert ".catch(() => ...)" in hyg_msgs
    assert "HttpOnly" in hyg_msgs
    assert "solo prueban caminos felices" in hyg_msgs

    # Con skip_playwright_smoke=True en stage1, omitirá smoke frontend (playwright) incluso con include_e2e=False
    checks = verification_orchestrator.verification_checks(tmp_path, "full", include_e2e=False, skip_playwright_smoke=True)
    names = [name for name, _, _ in checks]
    assert "build frontend" in names
    assert "smoke frontend (playwright)" not in names


def test_regex_prefix_length_cookie_logout_conftest_and_smoke_cors(tmp_path: Path) -> None:
    be = tmp_path / "src" / "backend"
    pkg = be / "backend" / "pedidos"
    tests_dir = be / "tests"
    fe_src = tmp_path / "src" / "frontend" / "src"
    pkg.mkdir(parents=True)
    tests_dir.mkdir(parents=True)
    fe_src.mkdir(parents=True)
    (be / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    (tmp_path / ".kosmo" / "specs" / "spec-1").mkdir(parents=True)
    (tmp_path / ".kosmo" / "specs" / "spec-1" / "quality.json").write_text(
        json.dumps({"has_ui": True, "strict_typescript": False, "frontend_component_tests": False}),
        encoding="utf-8",
    )

    # 1) Regex con prefijo opcional `\+?` suma 1 (31 > String(30))
    (pkg / "models.py").write_text("class Cliente:\n    phone = Column(String(30))\n", encoding="utf-8")
    (pkg / "schemas.py").write_text('PHONE_PATTERN = r"^\\+?[0-9 ()-]{7,30}$"\n', encoding="utf-8")
    len_msgs = "\n".join(static_gates._pydantic_column_length_issues(be / "backend"))
    assert "31" in len_msgs or "String(30)" in len_msgs

    # 2) delete_cookie sin samesite/secure cuando set_cookie usa samesite
    (pkg / "security.py").write_text(
        "def set_c(resp): resp.set_cookie('s', 'v', samesite='none', secure=True)\n"
        "def del_c(resp): resp.delete_cookie(key='s', path='/')\n",
        encoding="utf-8",
    )
    int_msgs = "\n".join(static_gates._backend_integrity_issues(be / "backend"))
    assert "delete_cookie" in int_msgs

    # 3) conftest.py hardcodeado a sqlite ignorando TEST_DATABASE_URL
    (tests_dir / "conftest.py").write_text('engine = create_engine("sqlite://")\n', encoding="utf-8")
    q_msgs = "\n".join(static_gates.quality_contract_issues(tmp_path, "spec-1", scope="backend"))
    assert "conftest.py" in q_msgs

    # 4) AuthContext limpia user en catch sin limpiar token almacenado
    (fe_src / "AuthContext.tsx").write_text(
        "export async function refresh() {\n"
        "  try { await getMe(); } catch { setUser(null); }\n"
        "}\n"
        "const reset = () => { setAuthToken('x'); };\n",
        encoding="utf-8",
    )
    fe_msgs = "\n".join(static_gates._frontend_hygiene_issues(tmp_path, {"has_ui": True}))
    assert "setAuthToken(null)" in fe_msgs

    # 5) backend_startup_health_and_cors_script respeta BACKEND_CORS_ORIGINS y usa localhost:5173 por defecto
    smoke = static_gates.backend_startup_health_and_cors_script()
    assert "http://localhost:5173" in smoke
    assert "BACKEND_CORS_ORIGINS" in smoke

    # 6) Field(pattern=CONSTANTE) sobre columna String(30) con nombre distinto a la constante
    (pkg / "models.py").write_text(
        "class Contacto:\n"
        "    id = Column(Uuid(as_uuid=True))\n"
        "    telefono = Column(String(30))\n",
        encoding="utf-8",
    )
    (pkg / "schemas.py").write_text(
        'PHONE_ALLOWED_PATTERN = r"^\\+?[0-9][0-9\\s\\-().]{0,29}$"\n'
        "class ContactoIn:\n"
        "    telefono: str | None = Field(default=None, pattern=PHONE_ALLOWED_PATTERN)\n",
        encoding="utf-8",
    )
    len_msgs2 = "\n".join(static_gates._pydantic_column_length_issues(be / "backend"))
    assert "31" in len_msgs2 or "String(30)" in len_msgs2

    # 7) Detección de db.get(Model, json_dict['id']) sin uuid.UUID cuando models usa Uuid(as_uuid=True)
    (tests_dir / "test_uuid_bug.py").write_text(
        "def test_bad(db, client):\n"
        "    created = client.post('/x').json()\n"
        "    assert db.get(Contacto, created['id']) is not None\n",
        encoding="utf-8",
    )
    uuid_msgs = "\n".join(static_gates.quality_contract_issues(tmp_path, "spec-1", scope="backend"))
    assert "uuid.UUID" in uuid_msgs

    # 8) Aislamiento en specs incrementales: módulo B no hereda flags ni String(N) de módulo A
    mod_b = be / "backend" / "facturacion"
    mod_b.mkdir(parents=True)
    (mod_b / "models.py").write_text("class Factura:\n    telefono = Column(String(80))\n", encoding="utf-8")
    (mod_b / "schemas.py").write_text(
        'EXT_PATTERN = r"^\\+?[0-9]{7,40}$"\n'
        "class FacturaIn:\n"
        "    telefono: str | None = Field(default=None, pattern=EXT_PATTERN)\n",
        encoding="utf-8",
    )
    (mod_b / "services.py").write_text(
        "def bulk_close(factura, payload):\n"
        "    factura.status = payload.status\n",
        encoding="utf-8",
    )
    isolated_msgs = static_gates._pydantic_column_length_issues(be / "backend")
    assert all("facturacion" not in m for m in isolated_msgs)
    assert any("pedidos" in m for m in isolated_msgs)

    (pkg / "models.py").write_text("class Pedido:\n    is_system = False\n", encoding="utf-8")
    inc_int_msgs = static_gates._backend_integrity_issues(be / "backend")
    assert all("facturacion" not in m for m in inc_int_msgs)


def test_requirements_audit_dynamic_budget_no_truncation_and_halving(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from app.modules.codegen import requirements_audit
    from app.modules.codegen.contracts import ArchitectureContract

    contract = ArchitectureContract.for_spec("Inventario", "spec-inv")
    be_mod = tmp_path / contract.backend_dir
    be_mod.mkdir(parents=True)
    fe_mod = tmp_path / contract.frontend_dir
    fe_mod.mkdir(parents=True)

    # Archivo backend > 9,000 chars: función crítica está al final del archivo (antes se perdía con [:9000])
    padding = "\n".join(f"def helper_{i}():\n    return {i}\n" for i in range(380))
    (be_mod / "services.py").write_text(
        padding + "\ndef critical_final_fn():\n    return 'IMPLEMENTED_AT_END'\n",
        encoding="utf-8",
    )
    (be_mod / "routes.py").write_text("@router.post('/items')\ndef create(): return {}\n", encoding="utf-8")
    (fe_mod / "ItemsPage.tsx").write_text("export default function ItemsPage() { return <div>Items</div>; }\n", encoding="utf-8")

    with patch("app.core.pricing.service.PricingCatalogService.get_rate", return_value=SimpleNamespace(context_window=64_000, max_output_tokens=4_096)):
        budget = requirements_audit.resolve_audit_char_budget("deepseek", "deepseek-chat")
        assert 40_000 <= budget <= 90_000

    with patch("app.core.pricing.service.PricingCatalogService.get_rate", return_value=None):
        fallback_budget = requirements_audit.resolve_audit_char_budget("custom", "unknown-model")
        assert 12_000 <= fallback_budget <= 40_000

    # Con presupuesto acotado (ej. modelo pequeño = 14,000 chars), particiona por AST en lotes sin perder critical_final_fn
    symbol_index, batches = requirements_audit.build_audit_batches(tmp_path, contract, budget_chars=14_000)
    assert "critical_final_fn" in symbol_index
    joined_all = "".join(block for _scope, items in batches for _lbl, block in items)
    assert "critical_final_fn" in joined_all
    assert "IMPLEMENTED_AT_END" in joined_all
    assert any(scope == "frontend" for scope, _items in batches)

    # Halving automático si el proveedor rechaza por context_length_exceeded en lote de 2+ archivos
    task = _task(tmp_path, spec_id="spec-inv", spec_name="Inventario")
    task.level = "full"
    task.provider = "groq"
    task.model = "llama-test"
    task.api_keys = {"groq": "gsk-test"}
    task.documents = {"specs": {"spec-inv": {"requirements": "### REQ-01\n1. When create item..."}}}

    calls: list[int] = []

    def _fake_invoke(messages, **_kw):
        prompt_text = str(messages[1].content)
        calls.append(len(prompt_text))
        if "=== LOTE ACTUAL (BACKEND" in prompt_text and prompt_text.count("--- src/backend/") >= 2:
            raise RuntimeError("Error 400: context_length_exceeded / prompt is too long")
        return SimpleNamespace(content=json.dumps({"compliant": True, "gaps": []}))

    fake_model = MagicMock()
    fake_model.invoke.side_effect = _fake_invoke
    with (
        patch("app.modules.agents.common.model_factory.get_chat_model", return_value=fake_model),
        patch.object(requirements_audit, "resolve_audit_char_budget", return_value=90_000),
    ):
        gaps = requirements_audit.audit_requirements_coverage(task)
    assert gaps == []
    # 1 llamada backend rechazada -> 2 sub-lotes backend + 1 lote frontend = >= 4 llamadas totales
    assert len(calls) >= 4


def test_frontend_dev_session_gate_and_parallel_verification_with_audit(
    tmp_path: Path, monkeypatch
) -> None:
    # 1) Gate frontend bloquea fallback automático a /auth/dev-session cuando existe login real o 403
    be_mod = tmp_path / "src" / "backend" / "backend" / "auth"
    be_mod.mkdir(parents=True)
    (be_mod / "routes.py").write_text(
        "@router.post('/auth/login')\n"
        "def login(): return {'access_token': 'x'}\n",
        encoding="utf-8",
    )
    (be_mod / "schemas.py").write_text(
        "from pydantic import BaseModel, Field\n"
        "class UserCreate(BaseModel):\n"
        "    password: str = Field(..., min_length=8)\n",
        encoding="utf-8",
    )
    fe_views = tmp_path / "src" / "frontend" / "src" / "views" / "auth"
    fe_views.mkdir(parents=True)
    session_tsx = fe_views / "session.tsx"
    session_tsx.write_text(
        "export async function bootstrap(status: number) {\n"
        "  if (status === 401 || status === 403) {\n"
        "    return fetch('/api/auth/dev-session', { method: 'POST' });\n"
        "  }\n"
        "  return null;\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / ".kosmo" / "specs" / "spec-auth").mkdir(parents=True)
    (tmp_path / ".kosmo" / "specs" / "spec-auth" / "quality.json").write_text(
        json.dumps({"has_auth": True}), encoding="utf-8"
    )
    issues = static_gates.auth_contract_issues(tmp_path, "spec-auth")
    assert any("/auth/dev-session" in msg for msg in issues)

    # Al quitar el fallback /auth/dev-session, el gate queda limpio
    session_tsx.write_text(
        "export async function bootstrap(status: number) {\n"
        "  if (status === 401 || status === 403) return null;\n"
        "  return null;\n"
        "}\n",
        encoding="utf-8",
    )
    assert static_gates.auth_contract_issues(tmp_path, "spec-auth") == []

    # 2) Verificación paralela backend/frontend + auditoría concurrente sin doble vuelta
    fe_pkg = tmp_path / "src" / "frontend"
    (fe_pkg / "package.json").write_text(
        json.dumps({"name": "fe", "scripts": {"build": "vite build"}}), encoding="utf-8"
    )
    (fe_pkg / "node_modules" / ".bin").mkdir(parents=True)
    (fe_pkg / "node_modules" / ".bin" / "tsc").write_text("", encoding="utf-8")
    stamp = tmp_path / ".kosmo" / ".fe-deps.sha256"
    stamp.write_text(verification_orchestrator.frontend_dependencies_hash(fe_pkg), encoding="utf-8")
    (tmp_path / "src" / "backend" / "pyproject.toml").write_text('[project]\nname="b"\n', encoding="utf-8")
    (tmp_path / "src" / "backend" / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / "src" / "backend" / ".venv" / "bin" / "python").write_text("", encoding="utf-8")

    task = _task(tmp_path, spec_id="spec-auth", spec_name="Auth")
    task.level = "full"
    ran: list[str] = []

    class _FakeVerifier:
        def __init__(self, *_a, **_kw):
            pass

        def start(self):
            return self

        def close(self):
            pass

        def run_check(self, name: str, _cwd: str, _cmd):
            ran.append(name)
            return True, ""

    monkeypatch.setattr("app.modules.codegen.verification_orchestrator.SandboxVerifier", _FakeVerifier)
    audit_out: dict[str, object] = {}
    fatal, _warns = asyncio.run(
        verification_orchestrator.run_verification_and_collect_issues(
            task,
            run_static_checks=False,
            include_e2e=False,
            requirements_audit_runner=lambda: ["Auditoría requisitos (REQ-06): brecha real"],
            audit_out=audit_out,
        )
    )
    assert fatal == []
    assert "ruff backend" in ran
    assert "tsc frontend" in ran
    assert "build frontend" in ran
    assert audit_out["reviewed"] is True
    assert audit_out["gaps"] == ["Auditoría requisitos (REQ-06): brecha real"]


def test_remediation_variant_and_no_smoke_contradiction_in_agents_md(tmp_path: Path) -> None:
    from app.modules.codegen.strategies._container_runtime import build_opencode_command
    from app.modules.codegen.templates import verification_rules, write_workspace

    task = _task(tmp_path, spec_id="spec-1", spec_name="Tutorias")
    task.provider = "deepseek"
    task.model = "deepseek-flash"

    pass0_cmd = build_opencode_command(task, "/workspace")
    assert "--variant" not in pass0_cmd

    rem_cmd = build_opencode_command(task, "/workspace", prompt_override="Fix REQ-06")
    assert "--variant" not in rem_cmd

    task.provider = "openai"
    task.model = "gpt-6.1-terra"
    openai_reasoning_rem = build_opencode_command(task, "/workspace", prompt_override="Fix REQ-06")
    assert "--variant" not in openai_reasoning_rem

    task.model = "gpt-4o"
    openai_non_reasoning = build_opencode_command(task, "/workspace", prompt_override="Fix REQ-06")
    assert "--variant" not in openai_non_reasoning

    for p, m in (("anthropic", "claude-sonnet-4-5"), ("google", "gemini-2.5-pro")):
        task.provider = p
        task.model = m
        other_rem = build_opencode_command(task, "/workspace", prompt_override="Fix REQ-06")
        assert "--variant" not in other_rem

    write_workspace(tmp_path, task, docs={"project": {"steering": ""}, "specs": {}})
    agents_md = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "ni correr `--stage smoke`" in agents_md
    assert "usa `python3 .kosmo/check.py --stage smoke`" not in agents_md
    assert "Playwright" in verification_rules("full")


def test_fatal_provider_errors_abort_planning_and_fallback_never_reused(tmp_path: Path) -> None:
    import pytest

    from app.modules.codegen.engine import classify_provider_error
    from app.modules.codegen.service import CodegenError
    from app.modules.codegen.technical_requirements import (
        is_recovery_contract,
        normalize_quality,
    )

    assert classify_provider_error("Your API key has expired. Create a new API key to continue.", 401)[0] == "invalid_api_key"
    assert classify_provider_error("API_KEY_INVALID: API key not valid.", 400)[0] == "invalid_api_key"
    assert classify_provider_error("Your credit balance is too low to access the Anthropic API.", 400)[0] == "insufficient_balance"

    reqs_md = "### Requisito 1: Setup\n1. When primer arranque, sistema crea empresa.\n"
    broken_saved = json.dumps(
        {
            "module": "erp",
            "requirements": [
                {
                    "id": "REQ-01",
                    "business_goal": "Setup",
                    "ui_obligations": ["Vista (/setup)"],
                    "api_contracts": ["Implementar el comportamiento de REQ-01 en /api/erp"],
                    "required_tests": ["test_req_01_ac1_positivo"],
                }
            ],
            "cross_cutting": [],
        }
    )
    assert is_recovery_contract(json.loads(broken_saved)) is True
    q = normalize_quality(json.loads(broken_saved))
    assert q["has_ui"] is True

    # 1) Un 401 en ContratoTecnico aborta de inmediato con CodegenError y NO guarda fallback en BD
    docs_auth_fail = {
        "project": {},
        "specs": {"spec-1": {"requirements": reqs_md, "overview": "OV", "design": "", "design_files": ""}},
    }

    class _ExpiredChat:
        def invoke(self, *_a, **_kw):
            raise RuntimeError("Error code: 401 - Your API key has expired.")

    with (
        patch("app.modules.agents.common.model_factory.get_chat_model", return_value=_ExpiredChat()),
        patch("app.modules.agents.tools._save_document") as save_mock,
        pytest.raises(CodegenError) as exc_info,
    ):
        technical_planning.ensure_technical_requirements(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id="spec-1",
            spec_name="ERP",
            spec_description="Desc",
            spec_dependencies=[],
            documents=docs_auth_fail,
            provider="openai",
            model="gpt-6.1-terra",
            api_keys={"openai": "sk-expired"},
            specs=[],
            implemented_spec_ids=set(),
            workspace=tmp_path,
        )
    assert exc_info.value.code == "invalid_api_key"
    save_mock.assert_not_called()

    # 2) Un contrato fallback legacy guardado en BD NO se reutiliza cuando ya hay clave válida
    docs_poisoned = {
        "project": {},
        "specs": {
            "spec-1": {
                "requirements": reqs_md,
                "overview": "OV",
                "design": "",
                "design_files": "",
                "technical_requirements": broken_saved,
            }
        },
    }
    valid_llm = json.dumps(
        {
            "module": "erp",
            "ui": {"routes": ["/setup"], "flows": [{"id": "setup", "steps": []}]},
            "quality": {"has_ui": True, "has_api": True, "has_database": True},
            "requirements": [
                {
                    "id": "REQ-01",
                    "business_goal": "Setup",
                    "ui_obligations": ["Vista (/setup)"],
                    "api_contracts": ["POST /api/erp/setup -> 201"],
                    "data_rules": ["Tabla empresas"],
                    "required_tests": ["test_setup_ok", "test_setup_duplicate"],
                }
            ],
        }
    )
    with (
        patch.object(technical_planning, "generate_technical_contract", return_value=valid_llm) as gen_mock,
        patch("app.modules.agents.tools._save_document"),
    ):
        technical_planning.ensure_technical_requirements(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id="spec-1",
            spec_name="ERP",
            spec_description="Desc",
            spec_dependencies=[],
            documents=docs_poisoned,
            provider="openai",
            model="gpt-6.1-terra",
            api_keys={"openai": "sk-valid"},
            specs=[],
            implemented_spec_ids=set(),
            workspace=tmp_path,
        )
    gen_mock.assert_called_once()
    refreshed = json.loads(docs_poisoned["specs"]["spec-1"]["technical_requirements"])
    assert refreshed["requirements"][0]["api_contracts"] == ["POST /api/erp/setup -> 201"]


def test_universal_prompt_rules_and_static_gates_prevent_cross_spec_regressions(tmp_path: Path) -> None:
    from app.modules.codegen import static_gates, templates
    from app.modules.codegen.technical_requirements import get_technical_requirements_system_prompt

    prompt = templates.build_prompt(_task(tmp_path))
    assert "PROJECT UI & DOMAIN LANGUAGE: Spanish (es)." in prompt
    assert "sa.String(N)" in prompt
    assert "get_current_user_optional" in prompt
    assert "AbortController" in prompt

    en_task = _task(tmp_path)
    en_task.content_language = "en"
    en_prompt = templates.build_prompt(en_task)
    assert "PROJECT UI & DOMAIN LANGUAGE: English (en)." in en_prompt
    assert "Spanish" not in en_prompt

    tr_prompt_es = get_technical_requirements_system_prompt("sqlite", content_language="es")
    assert "PROJECT UI & DOMAIN LANGUAGE: Spanish (es)." in tr_prompt_es
    tr_prompt_en = get_technical_requirements_system_prompt("sqlite", content_language="en")
    assert "PROJECT UI & DOMAIN LANGUAGE: English (en)." in tr_prompt_en
    assert "PROJECT UI & DOMAIN LANGUAGE: Spanish (es)." not in tr_prompt_en

    be = tmp_path / "src" / "backend"
    pkg = be / "backend" / "catalogo"
    tests_dir = be / "tests"
    pkg.mkdir(parents=True, exist_ok=True)
    tests_dir.mkdir(parents=True, exist_ok=True)
    (be / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "models.py").write_text(
        "import sqlalchemy as sa\n"
        "class Item:\n"
        "    estado = sa.Column(sa.Enum('a', 'b', name='estado', native_enum=False), nullable=False)\n"
        "    actor_id = sa.Column(sa.Integer, sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=False)\n",
        encoding="utf-8",
    )
    (pkg / "security.py").write_text(
        "def get_current_user_optional(token: str):\n"
        "    payload = decode_session_token(token)\n"
        "    return payload\n",
        encoding="utf-8",
    )
    (tests_dir / "conftest.py").write_text(
        'import os\nos.environ["DATABASE_URL"] = "sqlite:///./test.db"\n',
        encoding="utf-8",
    )
    q_dir = tmp_path / ".kosmo" / "specs" / "spec-1"
    q_dir.mkdir(parents=True, exist_ok=True)
    (q_dir / "quality.json").write_text('{"has_ui": false, "has_auth": false}', encoding="utf-8")

    sqlite_msgs = "\n".join(static_gates._sqlite_compatibility_issues(tmp_path, scope="backend"))
    assert "native_enum=False" in sqlite_msgs

    integrity_msgs = "\n".join(static_gates._backend_integrity_issues(be / "backend"))
    assert "SET NULL" in integrity_msgs
    assert "get_current_user_optional" in integrity_msgs

    quality_msgs = "\n".join(static_gates.quality_contract_issues(tmp_path, "spec-1", scope="backend"))
    assert "conftest.py" in quality_msgs


def test_no_cross_provider_key_fallback_and_provider_named_errors(tmp_path: Path) -> None:
    import pytest
    from fastapi import HTTPException

    from app.modules.agents.credential_resolver import resolve_slot_provider_model_and_key
    from app.modules.codegen.engine import classify_provider_error
    from app.modules.codegen.schemas import CodegenError, CodegenTask
    from app.modules.codegen.service import CodegenService

    # 1) Clasificación de error nombra explícitamente al proveedor activo
    err_code, err_msg = classify_provider_error("Insufficient Balance", 402, provider="deepseek")
    assert err_code == "insufficient_balance"
    assert "DeepSeek" in err_msg

    # 2) ensure_headless_tasks NUNCA salta a openai/anthropic si solo falló validación en deepseek
    reqs_md = "### Requisito 1: Apuntes\n1. When usuario guarda apunte, sistema persiste registro.\n"
    docs = {
        "project": {},
        "specs": {"spec-1": {"requirements": reqs_md, "overview": "OV", "design": "", "design_files": ""}},
    }
    called_providers: list[str] = []

    def _fake_generate_tasks_plan(**kwargs):
        called_providers.append(kwargs["provider"])
        return "### TASK-01: Placeholder incompleto\n- Criterio de Aceptación: OK\n"

    with (
        patch.object(technical_planning, "generate_tasks_plan", side_effect=_fake_generate_tasks_plan),
        patch("app.modules.agents.tools._save_document"),
        patch(
            "app.modules.agents.config_service.AgentConfigService.get_or_default",
            return_value={
                "requirements.creator": {"provider": "openai", "model": "gpt-4o"},
                "overview.creator": {"provider": "anthropic", "model": "claude-sonnet-4-5"},
            },
        ),
    ):
        technical_planning.ensure_headless_tasks(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id="spec-1",
            spec_name="Apuntes",
            spec_description="Desc",
            spec_dependencies=[],
            documents=docs,
            provider="deepseek",
            model="deepseek-flash",
            api_keys={"deepseek": "sk-ds", "openai": "sk-oai", "anthropic": "sk-ant"},
            specs=[],
            implemented_spec_ids=set(),
            workspace=tmp_path,
        )
    assert called_providers == ["deepseek", "deepseek", "deepseek"]

    # 3) Si deepseek se queda sin saldo en planificación, aborta nombrando a DeepSeek
    class _ExhaustedDeepSeek:
        def invoke(self, *_a, **_kw):
            raise RuntimeError("Error code: 402 - Insufficient Balance")

    with (
        patch("app.modules.agents.common.model_factory.get_chat_model", return_value=_ExhaustedDeepSeek()),
        patch("app.modules.agents.tools._save_document"),
        pytest.raises(CodegenError) as balance_exc,
    ):
        technical_planning.ensure_headless_tasks(
            project_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            spec_id="spec-1",
            spec_name="Apuntes",
            spec_description="Desc",
            spec_dependencies=[],
            documents=docs,
            provider="deepseek",
            model="deepseek-flash",
            api_keys={"deepseek": "sk-ds", "openai": "sk-oai"},
            specs=[],
            implemented_spec_ids=set(),
            workspace=tmp_path,
        )
    assert balance_exc.value.code == "insufficient_balance"
    assert "DeepSeek" in balance_exc.value.message

    # 4) resolve_code_agent_provider_and_model y _validate_generation_prerequisites no saltan a otro proveedor
    with patch(
        "app.modules.agents.config_service.AgentConfigService.get_or_default",
        return_value={"code": {"provider": "deepseek", "model": "deepseek-flash"}},
    ):
        prov, model = technical_planning.resolve_code_agent_provider_and_model(
            "u1", "p1", {"openai": "sk-oai"}
        )
    assert prov == "deepseek"
    task_missing_key = CodegenTask(
        user_id="u1",
        access_token="tok",
        project_id="p1",
        project_name="Proj",
        spec_id="s1",
        spec_name="Spec",
        level="smoke",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        provider=prov,
        model=model,
        api_keys={"openai": "sk-oai"},
        repo_name="",
        branch="main",
        workspace_dir=tmp_path,
        documents={},
        specs=[],
    )
    with pytest.raises(CodegenError) as key_exc:
        CodegenService()._validate_generation_prerequisites(task_missing_key)
    assert key_exc.value.code == "llm_key_missing"
    assert "DeepSeek" in key_exc.value.message

    # 5) credential_resolver tampoco sustituye el proveedor configurado por otro si falta su API key
    with pytest.raises(HTTPException) as cred_exc:
        resolve_slot_provider_model_and_key(
            {"openai": "sk-oai"},
            {"provider": "deepseek", "model": "deepseek-chat"},
        )
    assert cred_exc.value.status_code == 400
    assert "deepseek" in cred_exc.value.detail




