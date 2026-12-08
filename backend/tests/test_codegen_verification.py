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
from unittest.mock import MagicMock, patch

from app.modules.codegen import static_gates, verification_orchestrator, workspace_git
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.templates import write_base_scaffold
from app.modules.codegen.verification import SandboxVerifier


class CodegenVerificationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.backend = self.workspace / "src/backend"
        self.backend.mkdir(parents=True)

    def test_workspace_python_falls_back_to_system_without_running_uv_sync(self):
        self.assertEqual(verification_orchestrator.resolve_workspace_python_executable(self.workspace), [sys.executable or "python"])

    def test_cleanup_ephemeral_artifacts_keeps_source(self):
        source = self.backend / "backend" / "module" / "routes.py"
        source.parent.mkdir(parents=True)
        source.write_text("router = None\n", encoding="utf-8")
        for rel in ("src/backend/.venv", "src/frontend/node_modules", "src/frontend/dist"):
            target = self.workspace / rel
            target.mkdir(parents=True)
            (target / "artifact.bin").write_text("basura", encoding="utf-8")
        workspace_git.cleanup_ephemeral_artifacts(self.workspace)
        self.assertTrue(source.exists())
        self.assertFalse((self.workspace / "src/backend/.venv").exists())
        self.assertFalse((self.workspace / "src/frontend/node_modules").exists())
        self.assertFalse((self.workspace / "src/frontend/dist").exists())

    def test_workspace_python_uses_venv_path_when_python_binary_is_missing(self):
        venv = self.backend / ".venv"
        venv.mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text("home = /usr/local/bin\n", encoding="utf-8")
        self.assertEqual(
            verification_orchestrator.resolve_workspace_python_executable(self.workspace),
            [str(venv / "Scripts" / "python.exe" if os.name == "nt" else venv / "bin" / "python")],
        )

    def test_ruff_does_not_use_generated_virtualenv(self):
        with (
            patch.object(verification_orchestrator, "resolve_workspace_python_executable", return_value=["project-venv-python"]),
            patch("app.modules.codegen.verification_orchestrator.shutil.which", return_value=None),
        ):
            checks = verification_orchestrator.verification_checks(self.workspace, "full")
        self.assertEqual(checks[0][2], [sys.executable, "-m", "ruff", "check", "."])
        self.assertEqual(checks[1][2][0], "project-venv-python")

    def _build_task(self) -> CodegenTask:
        return CodegenTask(
            user_id="user",
            access_token="",
            project_id="proj",
            project_name="Test",
            spec_id="spec-123",
            spec_name="Materiales",
            level="full",
            retention="keep",
            sync_github=False,
            stack="fastapi-react",
            prompt="",
            provider="anthropic",
            model="claude-sonnet-4-5",
            api_keys={},
            repo_name=None,
            branch="main",
            workspace_dir=self.workspace,
        )

    def _build_verifier(self, task: CodegenTask | None = None) -> SandboxVerifier:
        with patch("app.modules.codegen.verification.RuntimeEnvironment.is_inside_docker", return_value=False):
            return SandboxVerifier(task or self._build_task(), [])

    def test_sandbox_ruff_uses_managed_binary_and_keeps_real_lint_failures(self):
        verifier = self._build_verifier()
        mock_container = MagicMock()
        mock_container.exec_run.side_effect = [
            MagicMock(exit_code=0, output=b"All checks passed!"),
            MagicMock(exit_code=1, output=b"F821 Undefined name `unknown`"),
        ]
        verifier._container = mock_container
        for expected_ok in (True, False):
            with self.subTest(expected_ok=expected_ok):
                ok, message = verifier.run_check(
                    "ruff backend",
                    "src/backend",
                    [sys.executable, "-m", "ruff", "check", "."],
                )
                self.assertEqual(ok, expected_ok)
                executed = mock_container.exec_run.call_args.args[0][2]
                self.assertIn("exec ruff check .", executed)
                if not ok:
                    self.assertIn("F821", message)
                    self.assertNotIn("omitido", message)

    def test_missing_sandbox_or_tool_is_not_a_successful_check(self):
        verifier = self._build_verifier()
        with patch(
            "app.modules.codegen.verification.RuntimeEnvironment.get_docker_client",
            side_effect=RuntimeError("docker unavailable"),
        ):
            ok, message = verifier.run_check(
                "ruff backend",
                "src/backend",
                verification_orchestrator.build_managed_ruff_command(),
            )
        self.assertFalse(ok)
        self.assertIn("sandbox_unavailable", message)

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
        python = verification_orchestrator.resolve_workspace_python_executable(self.workspace)
        environment = {key: value for key, value in os.environ.items() if key not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
        missing = subprocess.run([*python, "-m", "ruff", "--version"], capture_output=True, text=True, env=environment)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("No module named ruff", missing.stderr)
        source = self.backend / "example.py"
        source.write_text("answer = 42\n", encoding="utf-8")
        _name, directory, command = verification_orchestrator.verification_checks(self.workspace, "full")[0]
        self.assertEqual(self._build_verifier()._translate_command(command), ["ruff", "check", "."])
        ok_proc = subprocess.run(command, cwd=str(self.workspace / directory), capture_output=True, text=True, env=environment)
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stdout + ok_proc.stderr)
        source.write_text("answer = unknown_name\n", encoding="utf-8")
        fail_proc = subprocess.run(command, cwd=str(self.workspace / directory), capture_output=True, text=True, env=environment)
        self.assertNotEqual(fail_proc.returncode, 0)
        self.assertIn("F821", fail_proc.stdout + fail_proc.stderr)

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

        violations = static_gates.check_api_frontend_parity(self.workspace, "spec-123")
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

        violations = static_gates.check_api_frontend_parity(self.workspace, "spec-123")
        self.assertEqual(violations, [])

    def test_verification_checks_lints_again_after_migration_generation(self):
        (self.backend / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
        sqlite_names = [c[0] for c in verification_orchestrator.verification_checks(self.workspace, "full")]
        self.assertIn("migrations sqlite", sqlite_names)
        self.assertGreater(
            sqlite_names.index("ruff backend (final)"),
            sqlite_names.index("migrations sqlite"),
        )
        with patch("app.core.config.settings.codegen_db_engine", "postgres"):
            names = [c[0] for c in verification_orchestrator.verification_checks(self.workspace, "full")]
            self.assertIn("migrations postgres", names)
            self.assertIn("ruff backend (final)", names)
            self.assertGreater(
                names.index("ruff backend (final)"),
                names.index("migrations postgres"),
            )

    def test_verification_checks_includes_playwright_smoke(self):
        frontend_dir = self.workspace / "src/frontend"
        frontend_dir.mkdir(parents=True, exist_ok=True)
        (frontend_dir / "package.json").write_text('{"scripts": {"build": "vite build"}}', encoding="utf-8")
        checks = verification_orchestrator.verification_checks(self.workspace, "full")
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
        prompt = verification_orchestrator.build_remediation_prompt(task, problems, attempt=1, max_attempts=3)
        self.assertIn("Attempt 1/3", prompt)
        self.assertIn("Pantalla en blanco detectada por Playwright", prompt)
        self.assertIn("Paridad API-Frontend violada", prompt)
        self.assertIn("You MUST invoke `write`/`edit` tools", prompt)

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
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("tests de componentes" in issue for issue in issues))
        (self.workspace / "src/frontend/src").mkdir(parents=True)
        (self.workspace / "src/frontend/src/example.test.tsx").write_text(
            "import { render } from '@testing-library/react';\n"
            "test('render', () => { render(<div />); });\n",
            encoding="utf-8",
        )
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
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
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("run-real.sh" in issue for issue in issues))
        (self.workspace / ".kosmo/e2e").mkdir(parents=True)
        (self.workspace / ".kosmo/e2e/runner.mjs").write_text("// runner", encoding="utf-8")
        (self.workspace / ".kosmo/e2e/run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.workspace / ".kosmo/e2e/manifest.json").write_text(
            '{"flows": [{"id": "login", "steps": [{"action": "goto", "path": "/"}, {"action": "expect_visible", "selector": "#root"}]}]}',
            encoding="utf-8",
        )
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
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
        checks = verification_orchestrator.verification_checks(self.workspace, "full")
        self.assertIn("e2e frontend (real)", [c[0] for c in checks])
        self.assertNotIn("e2e frontend", [c[0] for c in checks])

    def test_verification_checks_can_skip_e2e_for_fast_remediation(self):
        frontend = self.workspace / "src/frontend"
        (frontend / "dist").mkdir(parents=True)
        (frontend / "dist/index.html").write_text("<html></html>", encoding="utf-8")
        (frontend / "package.json").write_text('{"scripts": {"build": "vite build"}}', encoding="utf-8")
        e2e = self.workspace / ".kosmo/e2e"
        e2e.mkdir(parents=True)
        (e2e / "runner.mjs").write_text("// runner", encoding="utf-8")
        (e2e / "run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        fast_names = [
            c[0] for c in verification_orchestrator.verification_checks(self.workspace, "full", include_e2e=False)
        ]
        full_names = [
            c[0] for c in verification_orchestrator.verification_checks(self.workspace, "full", include_e2e=True)
        ]
        self.assertNotIn("e2e frontend (real)", fast_names)
        self.assertIn("e2e frontend (real)", full_names)

    def test_environment_problems_are_not_treated_as_generated_code_bugs(self):
        self.assertTrue(
            verification_orchestrator.is_environment_problem(
                "bun install error: bun is unable to write files to tempdir: EROFS"
            )
        )
        self.assertTrue(
            verification_orchestrator.is_environment_problem(
                "CODEGEN_HOST_WORKSPACE_ROOT must be configured in Docker-out-of-Docker mode"
            )
        )
        self.assertFalse(
            verification_orchestrator.is_environment_problem(
                "pytest backend falló: assert 422 == 201"
            )
        )

    def test_quality_contract_flags_posix_only_scripts_and_tmp_paths(self):
        import json

        frontend = self.workspace / "src/frontend"
        frontend.mkdir(parents=True)
        (frontend / "package.json").write_text(
            json.dumps({"scripts": {"test": "NODE_ENV=test vitest run"}}),
            encoding="utf-8",
        )
        tests = self.workspace / "src/backend/tests"
        tests.mkdir(parents=True)
        (tests / "test_example.py").write_text(
            'DB = "sqlite:////tmp/example.db"\n', encoding="utf-8"
        )
        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({
                "has_ui": True,
                "strict_typescript": False,
                "frontend_component_tests": False,
                "e2e": {"required": False, "flows": []},
            }),
            encoding="utf-8",
        )
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("NODE_ENV" in issue for issue in issues))
        self.assertTrue(any("/tmp" in issue for issue in issues))

    def test_quality_contract_rejects_static_e2e_ids(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        e2e_dir = self.workspace / ".kosmo/e2e"
        quality_dir.mkdir(parents=True)
        e2e_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({
                "strict_typescript": False,
                "frontend_component_tests": False,
                "e2e": {"required": True, "flows": ["flujo"]},
            }),
            encoding="utf-8",
        )
        (e2e_dir / "runner.mjs").write_text("// runner", encoding="utf-8")
        (e2e_dir / "run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (e2e_dir / "manifest.json").write_text(
            json.dumps({
                "flows": [{
                    "id": "flujo",
                    "steps": [{"action": "goto", "path": "/mascotas/3f2504e0-4f89-11d3-9a0c-0305e82c3301"}],
                }],
            }),
            encoding="utf-8",
        )
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("UUIDs estáticos" in issue for issue in issues))

    def test_security_gate_rejects_client_role_headers_when_auth_is_required(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "deps.py").write_text(
            "from fastapi import Header\n\n"
            "def get_actor(x_actor_rol: str = Header(alias='X-Actor-Rol')):\n"
            "    return {'role': x_actor_rol}\n",
            encoding="utf-8",
        )
        issues = verification_orchestrator.security_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("cabecera cliente" in issue for issue in issues))

    def test_security_gate_ignores_docs_comments_and_test_files(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "security.py").write_text(
            '"""Nunca autorices con cabeceras X-Actor-Rol ni X-Actor-Id."""\n'
            "# Este comentario menciona X-Actor-Rol para documentar la prohibición.\n"
            "def token_actual(authorization: str | None = None):\n"
            "    return authorization\n",
            encoding="utf-8",
        )
        tests = self.workspace / "src/backend/tests"
        tests.mkdir(parents=True)
        (tests / "test_security.py").write_text(
            "HEADERS = {'X-Actor-Rol': 'administrador'}\n",
            encoding="utf-8",
        )
        self.assertEqual(verification_orchestrator.security_contract_issues(self.workspace, "spec-1"), [])

    def test_security_gate_rejects_actor_header_inferred_from_parameter_name(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "deps.py").write_text(
            "from fastapi import Header\n\n"
            "def get_actor(x_actor_rol: str = Header(default=None)):\n"
            "    return {'role': x_actor_rol}\n",
            encoding="utf-8",
        )
        issues = verification_orchestrator.security_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("cabecera cliente" in issue for issue in issues))

    def test_auth_gate_rejects_password_without_login(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "security.py").write_text(
            "def hash_password(password: str) -> str:\n"
            "    return 'hash-' + password\n",
            encoding="utf-8",
        )
        issues = verification_orchestrator.auth_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("login" in issue for issue in issues))

    def test_auth_gate_accepts_password_with_login(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "routes.py").write_text(
            '@router.post("/login")\n'
            "def login(password: str):\n"
            "    return {'token': 'x'}\n",
            encoding="utf-8",
        )
        self.assertEqual(verification_orchestrator.auth_contract_issues(self.workspace, "spec-1"), [])

    def test_auth_gate_accepts_oauth2_token_login(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "routes.py").write_text(
            "from fastapi.security import OAuth2PasswordRequestForm\n"
            '@router.post("/token")\n'
            "def token(form: OAuth2PasswordRequestForm):\n"
            "    return {'access_token': 'x'}\n",
            encoding="utf-8",
        )
        self.assertEqual(verification_orchestrator.auth_contract_issues(self.workspace, "spec-1"), [])

    def test_auth_gate_rejects_password_without_minimum_length(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "schemas.py").write_text(
            "from pydantic import BaseModel, Field\n"
            "class Login(BaseModel):\n"
            "    password: str = Field(min_length=1)\n",
            encoding="utf-8",
        )
        (backend / "routes.py").write_text('@router.post("/login")\ndef login(): pass\n', encoding="utf-8")
        issues = verification_orchestrator.auth_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("mínimo de 8" in issue or "minimo de 8" in issue for issue in issues))

    def test_auth_gate_accepts_password_with_minimum_length(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        backend = self.workspace / "src/backend/backend/module"
        backend.mkdir(parents=True)
        (backend / "schemas.py").write_text(
            "from pydantic import BaseModel, Field\n"
            "class Login(BaseModel):\n"
            "    password: str = Field(min_length=8)\n",
            encoding="utf-8",
        )
        (backend / "routes.py").write_text('@router.post("/login")\ndef login(): pass\n', encoding="utf-8")
        self.assertEqual(verification_orchestrator.auth_contract_issues(self.workspace, "spec-1"), [])

    def test_security_gate_is_skipped_when_auth_is_not_required(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        quality_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": False, "security": {"enabled": False}}),
            encoding="utf-8",
        )
        self.assertEqual(verification_orchestrator.security_contract_issues(self.workspace, "spec-1"), [])

    def test_quality_gate_validates_e2e_flow_shape(self):
        import json

        quality_dir = self.workspace / ".kosmo/specs/spec-1"
        e2e_dir = self.workspace / ".kosmo/e2e"
        quality_dir.mkdir(parents=True)
        e2e_dir.mkdir(parents=True)
        (quality_dir / "quality.json").write_text(
            json.dumps({
                "strict_typescript": False,
                "frontend_component_tests": False,
                "e2e": {"required": True, "flows": ["flujo", "flujo-inexistente"]},
            }),
            encoding="utf-8",
        )
        (e2e_dir / "runner.mjs").write_text("// runner", encoding="utf-8")
        (e2e_dir / "run-real.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (e2e_dir / "manifest.json").write_text(
            json.dumps({"flows": [{"id": "flujo", "steps": [{"action": "goto", "path": "/"}]}]}),
            encoding="utf-8",
        )
        issues = verification_orchestrator.quality_contract_issues(self.workspace, "spec-1")
        self.assertTrue(any("flujo-inexistente" in issue for issue in issues))
        self.assertTrue(any("no tiene una verificación visible" in issue for issue in issues))
