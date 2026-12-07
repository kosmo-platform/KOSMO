"""Pruebas de resiliencia multi-proveedor, sanitización de bloques thinking y quality gates."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace


def test_extract_response_text_filters_non_text_blocks_all_providers():
    from app.modules.agents.common.content_sanitizers import extract_response_text

    # Anthropic thinking + redacted_thinking + text
    anthropic_resp = SimpleNamespace(
        content=[
            {"signature": "CAQS...", "thinking": "", "type": "thinking"},
            {"type": "redacted_thinking", "data": "abc"},
            {"type": "text", "text": "# Plan de Tareas\n### T1"},
        ]
    )
    assert extract_response_text(anthropic_resp) == "# Plan de Tareas\n### T1"

    # OpenAI reasoning + output_text
    openai_resp = SimpleNamespace(
        content=[
            {"type": "reasoning", "summary": ["razonamiento"]},
            {"type": "output_text", "text": '{"ok": true}'},
        ]
    )
    assert extract_response_text(openai_resp) == '{"ok": true}'

    # Google Gemini thought=True + respuesta
    google_resp = SimpleNamespace(
        content=[
            {"thought": True, "text": "pensamiento interno"},
            {"text": "Respuesta final"},
        ]
    )
    assert extract_response_text(google_resp) == "Respuesta final"

    # Tool use / bloques sin text no se serializan como str(dict)
    mixed_resp = SimpleNamespace(
        content=[
            {"type": "tool_use", "id": "call_1", "name": "write"},
            "Hola",
        ]
    )
    assert extract_response_text(mixed_resp) == "Hola"


def test_manifest_testid_issues_supports_dynamic_name_wrappers(tmp_path: Path):
    from app.modules.codegen.static_gates import _manifest_testid_issues

    fe_src = tmp_path / "src" / "frontend" / "src" / "views" / "acceso"
    fe_src.mkdir(parents=True)
    (fe_src / "componentes.tsx").write_text(
        "export function CampoInput({ nombre }: { nombre: string }) {\n"
        "  return <input id={nombre} name={nombre} />;\n"
        "}\n",
        encoding="utf-8",
    )
    (fe_src / "LoginPage.tsx").write_text(
        "import { CampoInput } from './componentes';\n"
        "export default function LoginPage() {\n"
        "  return <CampoInput nombre=\"email\" />;\n"
        "}\n",
        encoding="utf-8",
    )
    manifest = {
        "flows": [
            {
                "id": "login",
                "steps": [{"action": "fill", "selector": "input[name=email]", "value": "a@b.com"}],
            }
        ]
    }
    assert _manifest_testid_issues(tmp_path, manifest) == []

    # Si no existe prop name={...} en ningún componente, sí debe reportar el faltante
    (fe_src / "componentes.tsx").write_text(
        "export function CampoInput({ nombre }: { nombre: string }) {\n"
        "  return <input id={nombre} />;\n"
        "}\n",
        encoding="utf-8",
    )
    issues = _manifest_testid_issues(tmp_path, manifest)
    assert len(issues) == 1
    assert "email" in issues[0]


def test_orphan_route_issues_detects_new_module_missing_external_nav(tmp_path: Path):
    from app.modules.codegen.static_gates import _orphan_route_issues

    (tmp_path / ".kosmo").mkdir()
    (tmp_path / ".kosmo" / "spec_meta.json").write_text(
        json.dumps({"module_slug": "catalogo"}), encoding="utf-8"
    )
    fe_src = tmp_path / "src" / "frontend" / "src"
    acceso = fe_src / "views" / "acceso"
    catalogo = fe_src / "views" / "catalogo"
    acceso.mkdir(parents=True)
    catalogo.mkdir(parents=True)

    (fe_src / "App.tsx").write_text(
        "import EmpresaPage from './views/acceso/EmpresaPage';\n"
        "import CatalogoPage from './views/catalogo/CatalogoPage';\n"
        "export default function App() {\n"
        "  return (<Routes>\n"
        "    <Route path='/empresa' element={<EmpresaPage />} />\n"
        "    <Route path='/catalogo' element={<CatalogoPage />} />\n"
        "  </Routes>);\n"
        "}\n",
        encoding="utf-8",
    )
    (acceso / "DashboardPage.tsx").write_text(
        "export default function DashboardPage() { return <Link to='/empresa'>Empresa</Link>; }\n",
        encoding="utf-8",
    )
    (catalogo / "CatalogoPage.tsx").write_text(
        "export default function CatalogoPage() { return <Link to='/catalogo'>Catálogo</Link>; }\n",
        encoding="utf-8",
    )

    issues = _orphan_route_issues(tmp_path)
    assert any("/catalogo" in issue and "navegación global" in issue for issue in issues)

    # Al enlazar /catalogo en DashboardPage (fuera de views/catalogo), pasa limpio
    (acceso / "DashboardPage.tsx").write_text(
        "export default function DashboardPage() {\n"
        "  return <><Link to='/empresa'>Empresa</Link><Link to='/catalogo'>Catálogo</Link></>;\n"
        "}\n",
        encoding="utf-8",
    )
    assert _orphan_route_issues(tmp_path) == []


def test_e2e_runner_valid_javascript_syntax():
    runner = Path(__file__).resolve().parents[1] / "app" / "modules" / "codegen" / "e2e_runner.mjs"
    assert runner.exists()
    content = runner.read_text(encoding="utf-8")
    assert "expect_url" in content and "expect_path" in content
    runtime = shutil.which("node") or shutil.which("bun")
    if runtime and runtime.endswith("node"):
        res = subprocess.run([runtime, "--check", str(runner)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr


def test_remove_symlinks_preserves_node_modules_bin_and_venv_symlinks(tmp_path: Path):
    from app.modules.codegen.templates import _remove_symlinks

    bin_dir = tmp_path / "src" / "frontend" / "node_modules" / ".bin"
    bin_dir.mkdir(parents=True)
    target = tmp_path / "src" / "frontend" / "node_modules" / "vite.js"
    target.write_text("console.log('vite')", encoding="utf-8")
    vite_link = bin_dir / "vite"
    vite_link.symlink_to(target)

    venv_bin = tmp_path / "src" / "backend" / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    py_link = venv_bin / "python"
    py_link.symlink_to(Path("/usr/local/bin/python"))

    evil_link = tmp_path / "src" / "leak_link"
    evil_link.symlink_to(Path("/etc/passwd"))

    _remove_symlinks(tmp_path)

    # Symlinks maliciosos fuera de vendor/env se eliminan, pero .bin y .venv/bin quedan intactos
    assert not evil_link.exists() and not evil_link.is_symlink()
    assert vite_link.is_symlink()
    assert py_link.is_symlink()


def test_static_gates_allows_expect_url_and_expect_path(tmp_path: Path):
    from app.modules.codegen.static_gates import quality_contract_issues

    (tmp_path / ".kosmo" / "specs" / "spec-1").mkdir(parents=True)
    (tmp_path / ".kosmo" / "e2e").mkdir(parents=True)
    (tmp_path / ".kosmo" / "e2e" / "runner.mjs").write_text("// runner", encoding="utf-8")
    (tmp_path / ".kosmo" / "e2e" / "run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (tmp_path / ".kosmo" / "specs" / "spec-1" / "quality.json").write_text(
        json.dumps({"e2e": {"required": True, "flows": ["f1"]}}),
        encoding="utf-8",
    )
    (tmp_path / ".kosmo" / "e2e" / "manifest.json").write_text(
        json.dumps(
            {
                "routes": ["/directorio"],
                "flows": [
                    {
                        "id": "f1",
                        "steps": [
                            {"action": "goto", "path": "/directorio"},
                            {"action": "expect_url", "path": "/directorio"},
                            {"action": "expect_path", "path": "/directorio"},
                            {"action": "expect_visible", "selector": "#root"},
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    issues = quality_contract_issues(tmp_path, "spec-1", scope="all")
    assert not any("acciones no soportadas" in issue for issue in issues)


def test_sanitize_e2e_ui_flows_normalizes_aliases_and_flags_login_before_setup():
    from app.modules.codegen.technical_requirements import sanitize_e2e_ui_flows

    contract_doc = {
        "ui": {
            "routes": ["/directorio"],
            "flows": [
                {
                    "id": "flujo-1",
                    "steps": [
                        {"action": "visit", "path": "/login"},
                        {"action": "expect_route", "path": "/directorio"},
                        {"action": "assert_visible", "selector": "#root"},
                    ],
                }
            ],
        }
    }
    issues = sanitize_e2e_ui_flows(
        contract_doc,
        incremental_context="Rutas frontend existentes: /setup; /login",
    )
    steps = contract_doc["ui"]["flows"][0]["steps"]
    assert [s["action"] for s in steps] == ["goto", "expect_path", "expect_visible"]
    assert any("/setup" in issue for issue in issues)


def test_tasks_prompt_compacts_large_technical_requirements_and_context_enriches_columns(tmp_path: Path):
    from app.modules.agents.prompts.tasks_prompts import _compact_technical_requirements_for_tasks
    from app.modules.codegen.project_context import _code_summary

    big_tech = json.dumps(
        {
            "module": "ventas",
            "requirements": [
                {
                    "id": "REQ-01",
                    "business_goal": "Texto narrativo largo " * 80,
                    "acceptance_criteria": ["Criterio largo " * 80],
                    "expected_files": ["src/backend/backend/ventas/routes.py"],
                    "api_contracts": ["POST /api/ventas/pedidos"],
                    "required_tests": ["test_req_01_ok", "test_req_01_err"],
                }
            ],
            "ui": {
                "routes": ["/ventas"],
                "flows": [{"id": "f1", "requirement_id": "REQ-01", "steps": [{"action": "goto", "path": "/"}] * 20}],
            },
        }
    )
    # Fuerza umbral > 12000 para probar compactación
    big_tech_padded = big_tech[:-1] + f',"pad":"{"x" * 12000}"}}'
    compacted = _compact_technical_requirements_for_tasks(big_tech_padded)
    parsed = json.loads(compacted)
    assert "acceptance_criteria" not in parsed["requirements"][0]
    assert "business_goal" not in parsed["requirements"][0]
    assert parsed["requirements"][0]["required_tests"] == ["test_req_01_ok", "test_req_01_err"]
    assert "steps" not in parsed["ui"]["flows"][0]

    be = tmp_path / "src" / "backend" / "backend" / "acceso"
    be.mkdir(parents=True)
    (be / "models.py").write_text(
        "class Usuario(Base):\n"
        "    __tablename__ = 'usuarios'\n"
        "    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)\n"
        "    rol_codigo: Mapped[str] = mapped_column(String(40))\n",
        encoding="utf-8",
    )
    (be / "security.py").write_text("def get_usuario_actual(): pass\n", encoding="utf-8")
    (be / "dominio.py").write_text("ROL_GERENCIA = 'gerencia'\n", encoding="utf-8")
    summary = _code_summary(tmp_path)
    assert "Usuario[usuarios](id, rol_codigo)" in summary
    assert "backend.acceso.security:get_usuario_actual" in summary
    assert "ROL_GERENCIA='gerencia'" in summary


def test_sanitize_e2e_ui_flows_flags_reserved_email_domains_and_auth_click_before_goto():
    from app.modules.codegen.technical_requirements import sanitize_e2e_ui_flows

    bad_contract = {
        "ui": {
            "routes": ["/setup", "/login", "/panel"],
            "flows": [
                {
                    "id": "setup-y-movimientos",
                    "steps": [
                        {"action": "api", "method": "POST", "path": "/api/setup", "body": {"email": "admin@empresa.test"}},
                        {"action": "goto", "path": "/login"},
                        {"action": "fill", "selector": "input[name=email]", "value": "user@miapp.local"},
                        {"action": "click", "selector": "button[type=submit]"},
                        {"action": "goto", "path": "/panel"},
                        {"action": "expect_visible", "selector": "#root"},
                    ],
                }
            ],
        }
    }
    issues = sanitize_e2e_ui_flows(bad_contract)
    assert any("EmailStr" in i for i in issues)
    assert any("expect_url" in i for i in issues)

    good_contract = {
        "ui": {
            "routes": ["/setup", "/login", "/panel"],
            "flows": [
                {
                    "id": "setup-y-movimientos",
                    "steps": [
                        {"action": "api", "method": "POST", "path": "/api/setup", "body": {"email": "admin@empresa.com"}},
                        {"action": "goto", "path": "/login"},
                        {"action": "fill", "selector": "input[name=email]", "value": "user@example.com"},
                        {"action": "click", "selector": "button[type=submit]"},
                        {"action": "expect_url", "path": "/panel"},
                        {"action": "goto", "path": "/panel/nuevo"},
                        {"action": "expect_visible", "selector": "#root"},
                    ],
                }
            ],
        }
    }
    assert sanitize_e2e_ui_flows(good_contract) == []


def test_build_prompt_surfaces_e2e_observations_and_pass0_manifest_alignment(tmp_path: Path):
    from app.modules.codegen.schemas import CodegenTask
    from app.modules.codegen.templates import build_prompt

    fe = tmp_path / "src" / "frontend" / "src"
    fe.mkdir(parents=True)
    (fe / "App.tsx").write_text(
        "<Routes><Route path='/setup' /><Route path='/login' /><Route path='/inventarios' /></Routes>",
        encoding="utf-8",
    )
    tech = json.dumps(
        {
            "module": "inventarios",
            "requirements": [{"id": "REQ-01", "business_goal": "Stock", "required_tests": ["test_req_01"]}],
            "ui": {
                "routes": ["/inventarios"],
                "flows": [
                    {
                        "id": "flujo-1",
                        "steps": [
                            {"action": "goto", "path": "/login"},
                            {"action": "fill", "selector": "input[name=email]", "value": "u@empresa.test"},
                            {"action": "click", "selector": "button[type=submit]"},
                            {"action": "goto", "path": "/inventarios"},
                            {"action": "expect_visible", "selector": "#root"},
                        ],
                    }
                ],
            },
        }
    )
    task = CodegenTask(
        user_id="u1",
        access_token="",
        project_id="p1",
        project_name="Demo",
        spec_id="spec-2",
        spec_name="Inventarios",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="",
        model="",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        documents={"project": {}, "specs": {"spec-2": {"technical_requirements": tech}}},
        specs=[{"id": "spec-2", "name": "Inventarios", "dependencies": []}],
    )
    prompt = build_prompt(task)
    assert "PRIOR E2E CONTRACT NOTES" in prompt
    assert "REAL E2E (ALIGNED IN THIS PASS)" in prompt
    assert "ALL previously registered modules in `App.tsx`" in prompt


def test_workspace_fingerprint_and_selective_only_e2e_remediation(tmp_path: Path):
    import asyncio
    from unittest.mock import AsyncMock, patch

    from app.modules.codegen.schemas import CodegenTask
    from app.modules.codegen.service import CodegenService

    src_py = tmp_path / "src" / "backend" / "backend" / "app.py"
    src_py.parent.mkdir(parents=True)
    src_py.write_text("x = 1\n", encoding="utf-8")
    mig_dir = tmp_path / "src" / "backend" / "migrations" / "versions"
    mig_dir.mkdir(parents=True)
    baseline_mig = mig_dir / "0001_base.py"
    baseline_mig.write_text("# base\n", encoding="utf-8")
    draft_mig = mig_dir / "2ad22fe55d39_kosmo_spec.py"

    dist_idx = tmp_path / "src" / "frontend" / "dist" / "index.html"
    dist_idx.parent.mkdir(parents=True)
    dist_idx.write_text("<div id='root'>ok</div>", encoding="utf-8")
    manifest = tmp_path / ".kosmo" / "e2e" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}", encoding="utf-8")

    from app.modules.codegen import workspace_git

    fp1 = workspace_git.workspace_non_e2e_fingerprint(
        tmp_path, ignore_migrations_after={"0001_base.py"}
    )
    manifest.write_text('{"flows": []}', encoding="utf-8")
    draft_mig.write_text("# draft autogen\n", encoding="utf-8")
    assert (
        workspace_git.workspace_non_e2e_fingerprint(
            tmp_path, ignore_migrations_after={"0001_base.py"}
        )
        == fp1
    )
    src_py.write_text("x = 2\n", encoding="utf-8")
    assert (
        workspace_git.workspace_non_e2e_fingerprint(
            tmp_path, ignore_migrations_after={"0001_base.py"}
        )
        != fp1
    )

    class _FakeStrategy:
        def provision(self, _task):
            return SimpleNamespace(workspace_dir=tmp_path, network_name=None, extra_env={})

        def collect(self, _handle):
            return SimpleNamespace(files=[])

        def cleanup(self, _handle, retain_files=True):
            return None

    class _FakeEngine:
        def prepare(self, _ws, _task):
            return None

    async def _run(*, touch_src: bool) -> list[bool]:
        only_e2e_calls: list[bool] = []
        attempt_counter = {"n": 0}
        draft_mig.unlink(missing_ok=True)

        async def _fake_eval(_task, **kwargs):
            only_e2e_calls.append(bool(kwargs.get("only_e2e")))
            if attempt_counter["n"] == 0:
                draft_mig.write_text("# autogenerated during attempt 0\n", encoding="utf-8")
                return (["e2e frontend (real) falló:\nTimeout"], [])
            return ([], [])

        async def _fake_stream(_handle, _engine, _task, _strategy, prompt_override=None, **_kwargs):
            if prompt_override:
                attempt_counter["n"] += 1
                manifest.write_text('{"flows": [{"id": "fixed"}]}', encoding="utf-8")
                if touch_src:
                    src_py.write_text("x = 3\n", encoding="utf-8")
            return None

        task = CodegenTask(
            user_id="u1",
            access_token="",
            project_id="p1",
            project_name="Demo",
            spec_id="spec-1",
            spec_name="Inventarios",
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="",
            provider="deepseek",
            model="deepseek-flash",
            api_keys={"deepseek": "sk-test"},
            repo_name=None,
            branch="main",
            workspace_dir=tmp_path,
            documents={"project": {}, "specs": {"spec-1": {}}},
            specs=[{"id": "spec-1", "name": "Inventarios", "dependencies": []}],
        )
        svc = CodegenService()
        with (
            patch.object(CodegenService, "_active_generation_tasks", {}),
            patch.object(CodegenService, "_project_locks", {}),
            patch.object(CodegenService, "_semaphore", asyncio.Semaphore(1)),
            patch.object(CodegenService, "_schedule_task_expiration"),
            patch.object(CodegenService, "_check_concurrency_and_lock_guards", return_value=None),
            patch.object(CodegenService, "_validate_generation_prerequisites"),
            patch("app.modules.codegen.telemetry_and_persistence.persist_generation_state_safely"),
            patch("app.modules.codegen.requirements_audit.audit_requirements_coverage", return_value=[]),
            patch("app.modules.codegen.service.strategy_for", return_value=_FakeStrategy()),
            patch("app.modules.codegen.service.OpenCodeEngine", return_value=_FakeEngine()),
            patch("app.modules.codegen.service.write_deploy_files"),
            patch("app.modules.codegen.service.write_base_scaffold"),
            patch("app.modules.codegen.service.write_kosmo_verification_assets"),
            patch("app.modules.codegen.service.write_manifest"),
            patch.object(svc, "_consume_execution_stream", new=AsyncMock(side_effect=_fake_stream)),
            patch("app.modules.codegen.verification_orchestrator.run_verification_and_collect_issues", new=AsyncMock(side_effect=_fake_eval)),
        ):
            await svc._run_generation_pipeline(task)
        return only_e2e_calls

    assert asyncio.run(_run(touch_src=False)) == [False, True]
    assert draft_mig.exists()
    assert asyncio.run(_run(touch_src=True)) == [False, False]
    assert not draft_mig.exists()


def test_e2e_runner_awaits_pending_api_before_goto():
    runner = Path(__file__).resolve().parents[1] / "app" / "modules" / "codegen" / "e2e_runner.mjs"
    content = runner.read_text(encoding="utf-8")
    assert "waitForPendingApi(2500)" in content
    goto_idx = content.index("await page.goto(`${baseUrl}${step.path || '/'}`")
    wait_idx = content.rindex("await waitForPendingApi(2500);", 0, goto_idx)
    assert wait_idx < goto_idx
    assert "runFlow(page, flow, baseUrl, activeFlowPageErrors, waitForPendingApi)" in content


def test_opencode_bash_timeout_and_scoped_test_prompt_rules(tmp_path: Path):
    from app.modules.codegen.engine import OPENCODE_BASH_TIMEOUT_MS
    from app.modules.codegen.schemas import CodegenTask
    from app.modules.codegen.strategies._container_runtime import build_container_config
    from app.modules.codegen.templates import build_prompt, verification_rules

    assert OPENCODE_BASH_TIMEOUT_MS == "600000"
    task = CodegenTask(
        user_id="u1",
        access_token="tok",
        project_id="p1",
        project_name="ERP",
        spec_id="spec-6",
        spec_name="Compras y Abastecimiento",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="deepseek",
        model="deepseek-flash",
        api_keys={"deepseek": "sk-test"},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        documents={"project": {}, "specs": {"spec-6": {}}},
        specs=[{"id": "spec-6", "name": "Compras y Abastecimiento", "dependencies": []}],
    )

    cfg = build_container_config(task, "kosmo-codegen-runner:latest", 2.0, "2g", tmp_path)
    assert cfg["environment"]["OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS"] == "600000"

    rules = verification_rules("full")
    assert "uv run pytest <module_test_files> -q" in rules
    assert "bunx vitest run src/views/<module_slug>/" in rules
    assert "TRUNCATE TABLE ... RESTART IDENTITY CASCADE" in rules

    prompt = build_prompt(task)
    assert "TS2300" in prompt
    assert "use_alter=True" in prompt

    from app.modules.codegen import verification_orchestrator

    rem = verification_orchestrator.build_remediation_prompt(task, ["pytest backend falló"], attempt=1, max_attempts=2)
    assert "only failing/module tests" in rem


def test_chunked_global_metadata_prompt_and_e2e_autofix_rules():
    from app.modules.codegen.contracts import ArchitectureContract
    from app.modules.codegen.technical_requirements import (
        build_global_metadata_messages,
        sanitize_e2e_ui_flows,
    )

    msgs = build_global_metadata_messages(
        spec_name="Compras y Abastecimiento",
        requirements_text="REQ-01: Solicitudes\nREQ-02: Órdenes",
        overview_text="Overview",
        design_files="",
        design_classes="",
        steering_text="",
        contract=ArchitectureContract.for_spec("Compras y Abastecimiento", "spec-6"),
    )
    sys_text = str(msgs[0].content)
    assert "@example.com" in sys_text
    assert "read_only" in sys_text
    assert "/setup" in sys_text

    contract = {
        "ui": {
            "routes": ["/setup", "/login", "/compras"],
            "flows": [
                {
                    "id": "flujo-roto",
                    "steps": [
                        {"action": "api", "method": "POST", "path": "/api/setup", "body": {"email": "compras@empresa.test", "password": "secreto"}},
                        {"action": "goto", "path": "/compras/ordenes/:id/recepcion"},
                        {"action": "fill", "selector": "select[name=tipo]", "value": "manual"},
                        {"action": "expect_visible", "selector": "#root"},
                    ],
                },
                {
                    "id": "flujo-solo-lectura",
                    "steps": [
                        {"action": "goto", "path": "/compras"},
                        {"action": "expect_visible", "selector": "#root"},
                    ],
                },
            ],
        }
    }
    issues = sanitize_e2e_ui_flows(contract, autofix_emails=True)
    # Dominio .test y fill sobre select[...] se autocorrigen en sitio
    assert contract["ui"]["flows"][0]["steps"][0]["body"]["email"] == "compras@example.com"
    assert contract["ui"]["flows"][0]["steps"][2]["action"] == "select"
    assert not any("EmailStr" in i for i in issues)
    # Problemas reales siguen reportándose
    assert any("menos de 8 caracteres" in i for i in issues)
    assert any("placeholder literal" in i for i in issues)
    assert any("read_only" in i for i in issues)

    # Normalización genérica de selector objeto, expect_status y capture invertido
    nested_contract = {
        "ui": {
            "routes": ["/setup", "/login", "/ordenes", "/ordenes/:id"],
            "flows": [
                {
                    "id": "orden-completa",
                    "steps": [
                        {
                            "action": "api",
                            "method": "POST",
                            "path": "/api/setup",
                            "body": {"username": "admin", "password": "Password123"},
                            "expect_status": 201,
                        },
                        {
                            "action": "api",
                            "method": "POST",
                            "path": "/api/ordenes",
                            "body": {"titulo": "Orden 1"},
                            "expect_status": 201,
                            "capture": {"idVar": "orderId"},
                        },
                        {
                            "action": "api",
                            "method": "POST",
                            "path": "/api/clientes",
                            "body": {"nombre": "Acme"},
                            "capture": {"slug": "clientSlug"},
                        },
                        {"action": "goto", "path": "/ordenes/${orderId}?cliente=${clientSlug}"},
                        {"action": "fill", "selector": {"label": "Detalle"}, "value": "Listo"},
                        {"action": "expect_text", "selector": {"testId": "order-status"}, "text": "Creada"},
                    ],
                }
            ],
        }
    }
    assert sanitize_e2e_ui_flows(nested_contract) == []
    steps = nested_contract["ui"]["flows"][0]["steps"]
    assert steps[0]["expected_status"] == 201 and "expect_status" not in steps[0]
    assert steps[1]["capture"] == {"orderId": "id"}
    assert steps[2]["capture"] == {"clientSlug": "slug"}
    assert steps[4] == {"action": "fill", "value": "Listo", "label": "Detalle"}
    assert steps[5] == {"action": "expect_text", "text": "Creada", "testId": "order-status"}


def test_project_context_prioritizes_direct_dependencies_and_includes_router_prefixes(tmp_path: Path):
    from app.modules.codegen.project_context import build_project_context_from_docs

    backend = tmp_path / "src" / "backend" / "backend"
    backend.mkdir(parents=True)
    main_lines = [
        "from fastapi import FastAPI",
        "app = FastAPI()",
    ]
    mods = ["acceso", "catalogo", "directorio", "inventarios", "produccion"]
    for mod in mods:
        mdir = backend / mod
        mdir.mkdir()
        routes = "\n".join(f"@router.get('/r{i}')\ndef f{i}(): pass" for i in range(20))
        (mdir / "routes.py").write_text(routes, encoding="utf-8")
        (mdir / "models.py").write_text(f"class {mod.title()}Item(Base):\n    __tablename__ = '{mod}_item'\n", encoding="utf-8")
        main_lines.append(f"from backend.{mod}.routes import router as {mod}_router")
        main_lines.append(f"app.include_router({mod}_router, prefix='/api/{mod}')")
    (backend / "main.py").write_text("\n".join(main_lines), encoding="utf-8")

    specs = [
        {"id": f"s-{m}", "name": m.title(), "dependencies": []} for m in mods
    ] + [{"id": "s-compras", "name": "Compras", "dependencies": ["s-inventarios", "s-produccion"]}]
    docs = {
        "specs": {
            f"s-{m}": {
                "technical_requirements": json.dumps(
                    {
                        "module": m,
                        "requirements": [{"id": "REQ-01", "business_goal": f"Obj {m}", "required_tests": [f"test_{m}_oculto"]}],
                        "quality": {"has_ui": True, "has_api": True, "has_database": True, "has_auth": False},
                        "ui": {"routes": [f"/{m}"]},
                    }
                )
            }
            for m in mods
        }
    }
    ctx = build_project_context_from_docs(
        docs,
        specs,
        {f"s-{m}" for m in mods},
        "s-compras",
        tmp_path,
    )
    assert "GET /api/inventarios/r0" in ctx
    assert "GET /api/produccion/r0" in ctx
    assert ctx.index("GET /api/inventarios/r0") < ctx.index("GET /api/catalogo/r0")
    assert "test_inventarios_oculto" not in ctx


def test_compact_prompt_index_and_clean_pycache_rollback_and_fail_fast_402(tmp_path: Path):
    import asyncio
    import subprocess
    from unittest.mock import MagicMock

    from app.modules.codegen.events import error_event
    from app.modules.codegen.schemas import CodegenTask, RuntimeHandle
    from app.modules.codegen.service import CodegenService
    from app.modules.codegen.templates import build_prompt

    big_reqs = [
        {
            "id": f"REQ-{i:02d}",
            "business_goal": f"Objetivo funcional detallado número {i} " + ("x" * 120),
            "acceptance_criteria": [f"AC-{j}: criterio extenso " + ("y" * 80) for j in range(1, 6)],
            "api_contracts": [f"POST /api/compras/r{i} -> 201"],
            "required_tests": [f"test_req_{i:02d}_case_{j}" for j in range(1, 8)],
        }
        for i in range(1, 14)
    ]
    task = CodegenTask(
        user_id="u1",
        access_token="tok",
        project_id="p1",
        project_name="ERP",
        spec_id="spec-6",
        spec_name="Compras",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="deepseek",
        model="deepseek-flash",
        api_keys={"deepseek": "sk-test"},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        documents={"project": {}, "specs": {"spec-6": {"technical_requirements": json.dumps({"module": "compras", "requirements": big_reqs, "ui": {"routes": ["/compras"]}})}}},
        specs=[{"id": "spec-6", "name": "Compras", "dependencies": []}],
    )
    prompt = build_prompt(task)
    assert "specs/spec-6/technical_requirements.md" in prompt
    assert "REQ-13" in prompt
    assert "criterio extenso" not in prompt
    assert len(prompt) < 32_000

    # Rollback limpia carpetas fantasma que solo tienen __pycache__/*.pyc
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")
    (repo / "src" / "backend" / "backend").mkdir(parents=True)
    (repo / "src" / "backend" / "backend" / "__init__.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

    ghost = repo / "src" / "backend" / "backend" / "compras_y_abastecimiento" / "__pycache__"
    ghost.mkdir(parents=True)
    (ghost / "models.cpython-312.pyc").write_bytes(b"pyc")
    from app.modules.codegen import workspace_git

    workspace_git.restore_git_baseline(repo, head)
    assert not (repo / "src" / "backend" / "backend" / "compras_y_abastecimiento").exists()

    # Fail-fast en HTTP 402 mata el proceso en curso sin esperar más eventos
    killed = {"flag": False}

    class _Proc:
        def kill(self):
            killed["flag"] = True

    class _Strat:
        async def execute(self, *_a, **_kw):
            yield error_event("agent_error", "Insufficient Balance", transient=True, status_code=402)
            raise AssertionError("No debía seguir consumiendo eventos tras 402 fatal")

    task.process = _Proc()
    svc = CodegenService()
    err = asyncio.run(svc._consume_execution_stream(RuntimeHandle(workspace_dir=tmp_path), MagicMock(), task, _Strat()))
    assert err is not None and err["code"] == "insufficient_balance"
    assert killed["flag"] is True


def test_phase2_backend_fp_skips_backend_on_tsx_only_change_and_checks_order(tmp_path: Path):
    from unittest.mock import patch

    from app.core.config import settings
    from app.modules.codegen.schemas import CodegenTask
    from app.modules.codegen.strategies._container_runtime import build_container_config
    from app.modules.codegen.templates import _write_real_e2e_script

    be = tmp_path / "src" / "backend"
    (be / "backend").mkdir(parents=True)
    (be / "backend" / "main.py").write_text("app = None\n", encoding="utf-8")
    (be / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    (be / "migrations" / "versions").mkdir(parents=True)
    (be / "migrations" / "versions" / "0001_init.py").write_text("# base\n", encoding="utf-8")
    fe = tmp_path / "src" / "frontend"
    (fe / "src").mkdir(parents=True)
    (fe / "src" / "App.tsx").write_text("export default function App(){return null}\n", encoding="utf-8")
    (fe / "src" / "app.test.tsx").write_text("test('ok', () => {})\n", encoding="utf-8")
    (fe / "package.json").write_text(
        json.dumps({"scripts": {"test": "vitest run", "build": "vite build"}}),
        encoding="utf-8",
    )

    from app.modules.codegen import workspace_git

    fp_be_1 = workspace_git.workspace_backend_fingerprint(tmp_path, ignore_migrations_after={"0001_init.py"})
    (fe / "src" / "App.tsx").write_text("export default function App(){return <div/>}\n", encoding="utf-8")
    fp_be_2 = workspace_git.workspace_backend_fingerprint(tmp_path, ignore_migrations_after={"0001_init.py"})
    assert fp_be_1 == fp_be_2

    from app.modules.codegen import verification_orchestrator

    checks = verification_orchestrator.verification_checks(tmp_path, "full", "spec-1", include_e2e=False)
    names = [c[0] for c in checks]
    assert names.index("tsc frontend") < names.index("test frontend")
    test_cmd = next(c[2] for c in checks if c[0] == "test frontend")
    assert "--maxWorkers=2" in test_cmd
    ruff_final_cmd = next(c[2] for c in checks if c[0] == "ruff backend (final)")
    assert ruff_final_cmd[-1] == "migrations/versions"

    _write_real_e2e_script(tmp_path)
    run_real = (tmp_path / ".kosmo" / "e2e" / "run-real.sh").read_text(encoding="utf-8")
    assert "curl -sf --max-time 1 http://127.0.0.1:8000/health" in run_real

    task = CodegenTask(
        user_id="u1",
        access_token="tok",
        project_id="p1",
        project_name="ERP",
        spec_id="spec-1",
        spec_name="Compras",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="deepseek",
        model="deepseek-flash",
        api_keys={"deepseek": "sk-test"},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        documents={"project": {}, "specs": {}},
        specs=[],
    )
    with patch.object(settings, "codegen_pkg_cache_volume", "kosmo_pkg_cache"):
        cfg = build_container_config(task, "kosmo-codegen-runner:latest", 2.0, "2g", tmp_path)
        assert cfg["volumes"]["kosmo_pkg_cache"] == {"bind": "/kosmo-cache", "mode": "rw"}
        assert cfg["environment"]["UV_CACHE_DIR"] == "/kosmo-cache/uv"
        assert cfg["environment"]["BUN_INSTALL_CACHE_DIR"] == "/kosmo-cache/bun"


def test_phase4_cross_module_nav_hygiene_and_render_deploy(tmp_path: Path):
    from app.modules.codegen.schemas import CodegenTask
    from app.modules.codegen.static_gates import (
        deploy_contract_warnings,
        quality_contract_issues,
    )
    from app.modules.codegen.templates import (
        dockerfile_for,
        render_yaml_for,
        write_base_scaffold,
        write_deploy_files,
    )

    # 1) Render deploy polish: .dockerignore, layer-cached Dockerfile, /api/* same-origin rewrite
    task = CodegenTask(
        user_id="u1",
        access_token="tok",
        project_id="proj-123",
        project_name="ERP Demo",
        spec_id="spec-1",
        spec_name="Catalogo",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="deepseek",
        model="deepseek-flash",
        api_keys={},
        repo_name="erp-demo",
        branch="main",
        workspace_dir=tmp_path,
        documents={"project": {}, "specs": {}},
        specs=[],
    )
    write_deploy_files(tmp_path, task)
    write_base_scaffold(tmp_path, task)

    dockerignore = (tmp_path / ".dockerignore").read_text(encoding="utf-8")
    assert "src/frontend/" in dockerignore
    assert ".kosmo/" in dockerignore

    df = dockerfile_for("fastapi-react")
    assert "COPY src/backend/pyproject.toml ./backend/pyproject.toml" in df
    assert "pip install --no-cache-dir --no-deps ./backend" in df

    ry = render_yaml_for("fastapi-react", "erp-demo")
    assert ry.index("source: /api/*") < ry.index("source: /*")
    assert "destination: https://erp-demo-api.onrender.com/api/*" in ry
    assert "value: /api" in ry

    # 2) client.ts: setOnUnauthorized + no retry on HTTP 4xx whose detail contains "fetch"
    client_ts = (tmp_path / "src" / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "export function setOnUnauthorized(" in client_ts
    assert "res.status === 401 && unauthorizedHandler" in client_ts
    assert "status === undefined" in client_ts
    assert "status === 502 || status === 503 || status === 504" in client_ts

    # 3) Static gates: bare assert in services.py, duplicate e2e-manifest.json, orphaned prior module, response_model warning
    quality_dir = tmp_path / ".kosmo" / "specs" / "spec-1"
    quality_dir.mkdir(parents=True, exist_ok=True)
    (quality_dir / "quality.json").write_text(
        json.dumps({"has_ui": True, "strict_typescript": True}),
        encoding="utf-8",
    )

    mod_dir = tmp_path / "src" / "backend" / "backend" / "catalogo"
    mod_dir.mkdir(parents=True, exist_ok=True)
    (mod_dir / "__init__.py").write_text("", encoding="utf-8")
    (mod_dir / "schemas.py").write_text("from pydantic import BaseModel\nclass ItemOut(BaseModel):\n    id: int\n", encoding="utf-8")
    (mod_dir / "routes.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/items')\ndef list_items():\n    return []\n",
        encoding="utf-8",
    )
    (mod_dir / "services.py").write_text(
        "def crear_item(x):\n    assert x is not None\n    return x\n",
        encoding="utf-8",
    )

    be_issues = quality_contract_issues(tmp_path, "spec-1", scope="backend")
    assert any("assert" in msg and "services.py" in msg for msg in be_issues)

    warnings = deploy_contract_warnings(tmp_path)
    assert any("response_model=" in w and "catalogo/routes.py" in w for w in warnings)

    # Duplicate e2e-manifest.json & orphaned prior module in multi-module frontend
    fe_root = tmp_path / "src" / "frontend"
    (fe_root / "e2e-manifest.json").write_text("{}", encoding="utf-8")
    views = fe_root / "src" / "views"
    (views / "catalogo").mkdir(parents=True, exist_ok=True)
    (views / "compras").mkdir(parents=True, exist_ok=True)
    (views / "catalogo" / "CatalogoPage.tsx").write_text("export function CatalogoPage() { return <div />; }\n", encoding="utf-8")
    (views / "compras" / "ComprasPage.tsx").write_text("export default function ComprasPage() { return <div />; }\n", encoding="utf-8")
    (fe_root / "src" / "App.tsx").write_text(
        "import { Route, Routes } from 'react-router-dom';\n"
        "import { CatalogoPage } from './views/catalogo/CatalogoPage';\n"
        "import ComprasPage from './views/compras/ComprasPage';\n"
        "export default function App() {\n"
        "  return <Routes>\n"
        "    <Route path=\"/catalogo\" element={<CatalogoPage />} />\n"
        "    <Route path=\"/compras\" element={<ComprasPage />} />\n"
        "  </Routes>;\n"
        "}\n",
        encoding="utf-8",
    )
    (fe_root / "src" / "AppShell.tsx").write_text(
        "import { Link } from 'react-router-dom';\n"
        "export function AppShell() { return <nav><Link to=\"/compras\">Compras</Link></nav>; }\n",
        encoding="utf-8",
    )

    fe_issues = quality_contract_issues(tmp_path, "spec-1", scope="frontend")
    assert any("e2e-manifest.json" in msg for msg in fe_issues)
    assert any("catalogo" in msg and "enlace de entrada" in msg for msg in fe_issues)

    # Al enlazar /catalogo y borrar el manifiesto duplicado, ambos errores desaparecen
    (fe_root / "e2e-manifest.json").unlink()
    (fe_root / "src" / "AppShell.tsx").write_text(
        "import { Link } from 'react-router-dom';\n"
        "export function AppShell() { return <nav><Link to=\"/compras\">Compras</Link><Link to=\"/catalogo\">Catálogo</Link></nav>; }\n",
        encoding="utf-8",
    )
    fe_issues_fixed = quality_contract_issues(tmp_path, "spec-1", scope="frontend")
    assert not any("e2e-manifest.json" in msg for msg in fe_issues_fixed)
    assert not any("catalogo" in msg and "enlace de entrada" in msg for msg in fe_issues_fixed)

    # 4) _migration_check_command sincroniza TEST_DATABASE_URL y e2e_runner.mjs soporta expect_text sin selector / con value
    from app.modules.codegen import verification_orchestrator

    mig_cmd = " ".join(verification_orchestrator.migration_check_command(tmp_path))
    assert 'DATABASE_URL="$TEST_DATABASE_URL" "$PY" -m alembic -c alembic.ini upgrade head' in mig_cmd

    runner_mjs = (
        Path(__file__).resolve().parents[1] / "app" / "modules" / "codegen" / "e2e_runner.mjs"
    ).read_text(encoding="utf-8")
    assert "page.locator('body')" in runner_mjs
    assert "step.expected ?? step.text ?? step.value ?? ''" in runner_mjs
    assert "isNegativeFlow && flowRejections.length > 0" in runner_mjs





