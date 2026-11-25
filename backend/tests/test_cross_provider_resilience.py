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

