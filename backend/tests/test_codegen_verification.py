"""Verification uses managed tooling even when the generated app lacks Ruff."""
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import venv
from pathlib import Path
from unittest.mock import patch

from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.templates import write_base_scaffold


class CodegenVerificationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.backend = self.workspace / "src/backend"
        self.backend.mkdir(parents=True)

    def test_ruff_does_not_use_generated_virtualenv(self):
        with (
            patch.object(CodegenService, "_workspace_python", return_value=["project-venv-python"]),
            patch("app.modules.codegen.service.shutil.which", return_value=None),
        ):
            checks = CodegenService._verification_checks(self.workspace, "full")
        self.assertEqual(checks[0][2], [sys.executable, "-m", "ruff", "check", "."])
        self.assertEqual(checks[1][2][0], "project-venv-python")

    def test_missing_workspace_ruff_falls_back_and_keeps_real_lint_failures(self):
        missing = subprocess.CompletedProcess([], 1, "", "No module named ruff")
        for result in (
            subprocess.CompletedProcess([], 0, "All checks passed!", ""),
            subprocess.CompletedProcess([], 1, "F821 Undefined name `unknown`", ""),
        ):
            with (
                self.subTest(exit=result.returncode),
                patch("app.modules.codegen.service.shutil.which", return_value="managed-ruff"),
                patch("app.modules.codegen.service.subprocess.run", side_effect=[missing, result]) as run,
            ):
                ok, message = CodegenService._run_check(self.workspace, "src/backend", [sys.executable, "-m", "ruff"], "ruff backend")
                self.assertEqual(ok, result.returncode == 0)
                self.assertEqual(run.call_args.args[0], ["managed-ruff", "check", "."])
                if not ok:
                    self.assertIn("F821", message)
                    self.assertNotIn("omitido", message)

    def test_missing_managed_ruff_is_not_a_successful_check(self):
        with (
            patch("app.modules.codegen.service.shutil.which", return_value=None),
            patch("app.modules.codegen.service.subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "No module named ruff")) as run,
        ):
            ok, message = CodegenService._run_check(self.workspace, "src/backend", CodegenService._ruff_command(), "ruff backend")
        self.assertFalse(ok)
        self.assertIn("actualiza", message)
        self.assertEqual(run.call_count, 1)

    def test_scaffold_declares_dev_tools_and_preserves_existing_projects(self):
        task = CodegenTask(user_id="user", access_token="", project_id="project", project_name="Demo", spec_id=None, spec_name=None, level="full", retention="keep", sync_github=False, stack="fastapi-react", prompt="", provider="anthropic", model="claude-sonnet-4-5", api_keys={}, repo_name=None, branch="main", workspace_dir=self.workspace)
        write_base_scaffold(self.workspace, task)
        project = self.backend / "pyproject.toml"
        content = project.read_bytes()
        groups = tomllib.loads(content.decode())["dependency-groups"]
        self.assertEqual({dependency.split(">=")[0] for dependency in groups["dev"]}, {"ruff", "pytest", "httpx"})
        project.write_text("# Existing custom project\n[project]\nname = 'custom'\n", encoding="utf-8")
        existing = project.read_bytes()
        write_base_scaffold(self.workspace, task)
        self.assertEqual(project.read_bytes(), existing)

    @unittest.skipUnless(shutil.which("ruff"), "Managed Ruff is checked in the runtime image")
    def test_real_lint_works_with_a_project_venv_without_ruff(self):
        # No pip, network, API keys or model calls. Reproduce the screenshot.
        venv.EnvBuilder(with_pip=False).create(self.backend / ".venv")
        python = CodegenService._workspace_python(self.workspace)
        environment = {key: value for key, value in os.environ.items() if key not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
        missing = subprocess.run([*python, "-m", "ruff", "--version"], capture_output=True, text=True, env=environment)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("No module named ruff", missing.stderr)
        source = self.backend / "example.py"
        source.write_text("answer = 42\n", encoding="utf-8")
        name, directory, command = CodegenService._verification_checks(self.workspace, "full")[0]
        self.assertEqual(CodegenService._run_check(self.workspace, directory, command, name), (True, ""))
        source.write_text("answer = unknown_name\n", encoding="utf-8")
        ok, message = CodegenService._run_check(self.workspace, directory, command, name)
        self.assertFalse(ok)
        self.assertIn("F821", message)

    def test_check_api_frontend_parity_detects_orphan_endpoints(self):
        backend_pkg = self.workspace / "src/backend/backend"
        backend_pkg.mkdir(parents=True, exist_ok=True)
        (backend_pkg / "routes.py").write_text(
            "@router.get('/materials')\ndef get_materials(): pass\n"
            "@router.post('/materials')\ndef create_material(): pass\n",
            encoding="utf-8",
        )
        frontend_src = self.workspace / "src/frontend/src"
        frontend_src.mkdir(parents=True, exist_ok=True)
        (frontend_src / "App.tsx").write_text("export default function App() { return <div>Empty</div>; }", encoding="utf-8")
        (frontend_src / "api/client.ts").parent.mkdir(parents=True, exist_ok=True)
        (frontend_src / "api/client.ts").write_text("export const api = {};", encoding="utf-8")

        task = CodegenTask(
            user_id="user", access_token="", project_id="proj", project_name="Test",
            spec_id="spec-123", spec_name="Materiales", level="full", retention="keep",
            sync_github=False, stack="fastapi-react", prompt="", provider="anthropic",
            model="claude-sonnet-4-5", api_keys={}, repo_name=None, branch="main",
            workspace_dir=self.workspace,
        )
        violations = CodegenService._check_api_frontend_parity(task)
        self.assertTrue(any("materials" in v for v in violations))

    def test_check_api_frontend_parity_passes_when_implemented(self):
        backend_pkg = self.workspace / "src/backend/backend"
        backend_pkg.mkdir(parents=True, exist_ok=True)
        (backend_pkg / "routes.py").write_text(
            "@router.get('/materials')\ndef get_materials(): pass\n",
            encoding="utf-8",
        )
        frontend_src = self.workspace / "src/frontend/src"
        frontend_src.mkdir(parents=True, exist_ok=True)
        pages_dir = frontend_src / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        (pages_dir / "MaterialsPage.tsx").write_text(
            "import { apiRequest } from '@/api/client';\n"
            "export function MaterialsPage() { apiRequest('/materials'); return <div>Materials Table</div>; }",
            encoding="utf-8",
        )

        task = CodegenTask(
            user_id="user", access_token="", project_id="proj", project_name="Test",
            spec_id="spec-123", spec_name="Materiales", level="full", retention="keep",
            sync_github=False, stack="fastapi-react", prompt="", provider="anthropic",
            model="claude-sonnet-4-5", api_keys={}, repo_name=None, branch="main",
            workspace_dir=self.workspace,
        )
        violations = CodegenService._check_api_frontend_parity(task)
        self.assertEqual(violations, [])

    def test_verification_checks_includes_playwright_smoke(self):
        frontend_dir = self.workspace / "src/frontend"
        frontend_dir.mkdir(parents=True, exist_ok=True)
        (frontend_dir / "package.json").write_text('{"scripts": {"build": "vite build"}}', encoding="utf-8")
        checks = CodegenService._verification_checks(self.workspace, "full")
        check_names = [c[0] for c in checks]
        self.assertIn("build frontend", check_names)
        self.assertIn("smoke frontend (playwright)", check_names)

    def test_build_remediation_prompt_formats_instructions(self):
        task = CodegenTask(
            user_id="user", access_token="", project_id="proj", project_name="Test",
            spec_id="spec-123", spec_name="Materiales", level="full", retention="keep",
            sync_github=False, stack="fastapi-react", prompt="", provider="anthropic",
            model="claude-sonnet-4-5", api_keys={}, repo_name=None, branch="main",
            workspace_dir=self.workspace,
        )
        problems = [
            "smoke frontend (playwright) falló: Pantalla en blanco detectada por Playwright",
            "Paridad API-Frontend violada: El backend define endpoints para 'materials', pero no hay vistas",
        ]
        prompt = CodegenService._build_remediation_prompt(task, problems, attempt=1, max_attempts=3)
        self.assertIn("Intento 1/3", prompt)
        self.assertIn("Pantalla en blanco detectada por Playwright", prompt)
        self.assertIn("Paridad API-Frontend violada", prompt)
        self.assertIn("DEBES invocar herramientas write/edit", prompt)

    def test_quality_contract_gate_requires_frontend_component_test(self):
        import json

        quality_dir = self.workspace / ".kosmo" / "specs" / "spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({
                "strict_typescript": False,
                "frontend_component_tests": True,
                "e2e": {"required": False, "flows": []},
            }),
            encoding="utf-8",
        )
        issues = CodegenService._quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("tests de componentes" in issue for issue in issues))
        (self.workspace / "src/frontend/src").mkdir(parents=True)
        (self.workspace / "src/frontend/src/example.test.tsx").write_text(
            "import { render } from '@testing-library/react';\n"
            "test('render', () => { render(<div />); });\n",
            encoding="utf-8",
        )
        issues = CodegenService._quality_contract_issues(self.workspace, "spec-1")
        self.assertFalse(any("tests de componentes" in issue for issue in issues))

    def test_quality_contract_gate_requires_real_e2e_artifacts(self):
        import json

        quality_dir = self.workspace / ".kosmo" / "specs" / "spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({
                "strict_typescript": False,
                "frontend_component_tests": False,
                "e2e": {"required": True, "flows": ["login"]},
            }),
            encoding="utf-8",
        )
        issues = CodegenService._quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("run-real.sh" in issue for issue in issues))
        (self.workspace / ".kosmo/e2e").mkdir(parents=True)
        (self.workspace / ".kosmo/e2e/runner.mjs").write_text("// runner", encoding="utf-8")
        (self.workspace / ".kosmo/e2e/run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.workspace / ".kosmo/e2e/manifest.json").write_text('{"flows": []}', encoding="utf-8")
        issues = CodegenService._quality_contract_issues(self.workspace, "spec-1")
        self.assertEqual(issues, [])

    def test_verification_checks_uses_real_e2e_when_orchestrator_exists(self):
        frontend = self.workspace / "src/frontend"
        (frontend / "dist").mkdir(parents=True)
        (frontend / "dist/index.html").write_text("<html></html>", encoding="utf-8")
        (frontend / "package.json").write_text('{"scripts": {"build": "vite build"}}', encoding="utf-8")
        e2e = self.workspace / ".kosmo/e2e"
        e2e.mkdir(parents=True)
        (e2e / "runner.mjs").write_text("// runner", encoding="utf-8")
        (e2e / "run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        checks = CodegenService._verification_checks(self.workspace, "full")
        self.assertIn("e2e frontend (real)", [c[0] for c in checks])
        self.assertNotIn("e2e frontend", [c[0] for c in checks])
