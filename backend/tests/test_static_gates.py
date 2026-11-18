"""Pruebas para static_gates (.kosmo/check.py), contenedor persistente y degradación de heurísticas."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.modules.codegen import static_gates
from app.modules.codegen.engine import resolve_workspace_session_id
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.strategies._container_runtime import build_persistent_container_config
from app.modules.codegen.templates import write_workspace
from app.modules.codegen.verification import SandboxVerifier


def _make_task(workspace: Path, *, spec_id: str | None = "spec-1") -> CodegenTask:
    return CodegenTask(
        user_id="user",
        access_token="",
        project_id="proj",
        project_name="TutorAcademico",
        spec_id=spec_id,
        spec_name="Gestión de Usuarios",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="deepseek",
        model="deepseek-chat",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=workspace,
    )


class StaticGatesAndCheckCliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)
        self.quality_dir = self.workspace / ".kosmo" / "specs" / "spec-1"
        self.quality_dir.mkdir(parents=True)
        (self.quality_dir / "quality.json").write_text(
            json.dumps({"has_auth": True, "security": {"enabled": True}}),
            encoding="utf-8",
        )
        self.backend = self.workspace / "src" / "backend" / "backend" / "gesti_n_de_usuarios"
        self.backend.mkdir(parents=True)
        (self.backend / "routes.py").write_text(
            '@router.post("/login")\ndef login(): pass\n', encoding="utf-8"
        )

    def test_password_gate_accepts_constr_annotated_and_login_when_create_validates(self) -> None:
        (self.backend / "schemas.py").write_text(
            "from typing import Annotated\n"
            "from pydantic import BaseModel, Field, constr\n\n"
            "class UserCreate(BaseModel):\n"
            "    email: str\n"
            "    password: constr(min_length=8)\n\n"
            "class AdminCreate(BaseModel):\n"
            "    password: Annotated[str, Field(min_length=10)]\n\n"
            "class LoginRequest(BaseModel):\n"
            "    email: str\n"
            "    password: str\n\n"
            "class UserUpdate(BaseModel):\n"
            "    password: str | None = None\n",
            encoding="utf-8",
        )
        self.assertEqual(static_gates.auth_contract_issues(self.workspace, "spec-1"), [])

    def test_password_gate_accepts_field_validator(self) -> None:
        (self.backend / "schemas.py").write_text(
            "from pydantic import BaseModel, field_validator\n\n"
            "class UserCreate(BaseModel):\n"
            "    password: str\n"
            "    @field_validator('password')\n"
            "    @classmethod\n"
            "    def validate_pwd(cls, v: str) -> str:\n"
            "        if len(v.strip()) < 8:\n"
            "            raise ValueError('min 8')\n"
            "        return v\n",
            encoding="utf-8",
        )
        self.assertEqual(static_gates.auth_contract_issues(self.workspace, "spec-1"), [])

    def test_password_gate_reports_line_class_and_exact_syntax(self) -> None:
        (self.backend / "schemas.py").write_text(
            "from pydantic import BaseModel\n"
            "class UserCreate(BaseModel):\n"
            "    password: str\n",
            encoding="utf-8",
        )
        issues = static_gates.auth_contract_issues(self.workspace, "spec-1")
        self.assertEqual(len(issues), 1)
        self.assertIn("schemas.py:3", issues[0])
        self.assertIn("clase UserCreate", issues[0])
        self.assertIn("Field(..., min_length=8)", issues[0])

    def test_ts_comment_stripping_preserves_https_urls(self) -> None:
        ts_path = Path("src/frontend/src/api/client.ts")
        src = (
            "// comentario con https://api.example.com\n"
            "const url = 'https://api.example.com'; // trailing\n"
            "const bad = headers['x-actor-rol'];\n"
        )
        scanned = static_gates.security_scan_text(ts_path, src)
        self.assertIn("https://api.example.com", scanned)
        self.assertIn("x-actor-rol", scanned)
        self.assertNotIn("comentario", scanned)

    def test_write_workspace_installs_standalone_check_cli_and_stage_schemas(self) -> None:
        task = _make_task(self.workspace)
        write_workspace(self.workspace, task, {"project": {}, "specs": {}})
        check_script = self.workspace / ".kosmo" / "check.py"
        meta_file = self.workspace / ".kosmo" / "spec_meta.json"
        self.assertTrue(check_script.exists())
        self.assertTrue(meta_file.exists())
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        self.assertEqual(meta["spec_id"], "spec-1")
        self.assertEqual(meta["module_slug"], "gesti_n_de_usuarios")

        # Invocar CLI en stage schemas sin errores
        exit_code = static_gates.main(["--workspace", str(self.workspace), "--stage", "schemas"])
        self.assertEqual(exit_code, 0)

    def test_remediation_prompt_targets_canonical_views_not_legacy_pages(self) -> None:
        task = _make_task(self.workspace)
        prompt = CodegenService._build_remediation_prompt(
            task, ["Paridad API-Frontend violada"], attempt=1, max_attempts=2
        )
        self.assertIn("src/frontend/src/views/gesti_n_de_usuarios/", prompt)
        self.assertNotIn("src/frontend/src/pages/", prompt)
        self.assertIn(".kosmo/check.py", prompt)

    def test_resolve_workspace_session_id_matches_docker_workspace_dir(self) -> None:
        db_path = self.workspace / ".kosmo" / "opencode-home" / ".local" / "share" / "opencode" / "opencode.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(db_path)) as conn:
            conn.execute("CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, time_updated INTEGER)")
            conn.execute(
                "INSERT INTO session (id, directory, time_updated) VALUES (?, ?, ?)",
                ("ses_docker_123", "/workspace", 999999),
            )
        self.assertEqual(resolve_workspace_session_id(self.workspace), "ses_docker_123")


class PersistentRuntimeAndBatchVerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name)

    def test_persistent_container_config_uses_bounded_sleep(self) -> None:
        task = _make_task(self.workspace, spec_id=None)
        task.timeout_minutes = 20
        cfg = build_persistent_container_config(
            task=task,
            image="kosmo-codegen-runner:latest",
            cpus=2.0,
            memory="2.5g",
            workspace_dir=self.workspace,
            is_dood=False,
        )
        self.assertEqual(cfg["entrypoint"], ["/bin/sh", "-lc"])
        self.assertEqual(cfg["command"], ["sleep 1500"])
        self.assertTrue(cfg["read_only"])
        self.assertEqual(cfg["cap_drop"], ["ALL"])

    def test_sandbox_verifier_batch_reuses_single_container(self) -> None:
        (self.workspace / "src" / "backend").mkdir(parents=True)
        task = _make_task(self.workspace, spec_id=None)
        verifier = SandboxVerifier(task, [])
        mock_container = MagicMock()
        mock_container.exec_run.return_value = MagicMock(exit_code=0, output=b"ok")
        mock_client = MagicMock()
        mock_client.containers.run.return_value = mock_container

        with (
            patch(
                "app.modules.codegen.verification.RuntimeEnvironment.get_docker_client",
                return_value=mock_client,
            ),
            verifier,
        ):
            ok1, _ = verifier.run_check("ruff backend", "src/backend", ["ruff", "check", "."])
            ok2, _ = verifier.run_check("import app", "src/backend", ["python", "-c", "pass"])

        self.assertTrue(ok1)
        self.assertTrue(ok2)
        mock_client.containers.run.assert_called_once()
        self.assertEqual(mock_container.exec_run.call_count, 2)
        mock_container.stop.assert_called_once()
        mock_container.remove.assert_called_once_with(force=True)

    def test_final_pass_ignores_advisory_heuristics_when_runtime_passes(self) -> None:
        task = _make_task(self.workspace)
        (self.workspace / "src" / "backend" / "backend").mkdir(parents=True)
        (self.workspace / "src" / "backend" / "backend" / "__init__.py").write_text("", encoding="utf-8")
        (self.workspace / "src" / "backend" / "backend" / "main.py").write_text(
            "from fastapi import FastAPI\nfrom fastapi.middleware.cors import CORSMiddleware\n"
            "app = FastAPI()\napp.add_middleware(CORSMiddleware, allow_origins=['*'])\n"
            "@app.get('/health')\ndef health(): return {'status': 'ok'}\n",
            encoding="utf-8",
        )
        (self.workspace / "src" / "frontend" / "src" / "api").mkdir(parents=True)
        (self.workspace / "src" / "frontend" / "src" / "api" / "client.ts").write_text(
            "export const API = import.meta.env.VITE_API_URL ?? '/api';\n", encoding="utf-8"
        )
        # Missing custom route/UI parity -> triggers advisory_problems, NOT structural_problems
        service = CodegenService()
        advisory_out: list[str] = []
        mock_container = MagicMock()
        mock_container.exec_run.return_value = MagicMock(exit_code=0, output=b"ok")
        mock_client = MagicMock()
        mock_client.containers.run.return_value = mock_container

        with patch(
            "app.modules.codegen.verification.RuntimeEnvironment.get_docker_client",
            return_value=mock_client,
        ):
            fatal, _warnings = asyncio.run(
                service._evaluate_verification_problems(
                    task,
                    include_e2e=False,
                    ignore_advisory=True,
                    advisory_out=advisory_out,
                )
            )
        self.assertEqual(fatal, [])
        self.assertTrue(len(advisory_out) >= 1)
