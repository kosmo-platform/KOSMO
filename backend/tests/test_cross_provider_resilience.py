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
    runtime = shutil.which("node") or shutil.which("bun")
    if runtime and runtime.endswith("node"):
        res = subprocess.run([runtime, "--check", str(runner)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
