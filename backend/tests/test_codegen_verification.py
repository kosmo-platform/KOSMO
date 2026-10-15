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
