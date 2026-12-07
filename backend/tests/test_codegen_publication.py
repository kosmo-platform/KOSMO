import asyncio
import json
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.modules.auth.dependencies import CurrentUser
from app.modules.codegen.schemas import CodegenRequest, CodegenTask
from app.modules.codegen.service import CodegenError, CodegenService
from app.modules.github.service import GitHubService, _run_git

USER = str(uuid.uuid4())
PROJECT = str(uuid.uuid4())
SPEC = str(uuid.uuid4())


class PublicationContractTests(unittest.TestCase):
    def build(self, owner=USER, doc_spec=SPEC, status="completed", generated=True):
        session = MagicMock()
        session.get.return_value = MagicMock(
            owner_id=uuid.UUID(owner),
            deleted_at=None,
            name="Demo",
            github_repo_name="owner/demo",
            github_branch="main",
        )
        specs = MagicMock()
        specs.scalars.return_value.all.return_value = [
            MagicMock(id=uuid.UUID(SPEC), name="Catalog", position=0, dependencies=[])
        ]
        session.execute.side_effect = [
            specs,
            MagicMock(
                all=lambda: [
                    ("code", uuid.UUID(doc_spec), json.dumps({"status": status}), generated)
                ]
            ),
        ]
        with (
            patch("app.modules.codegen.service.get_sync_session") as context,
            patch("app.modules.codegen.service.ApiKeysService") as keys,
            patch("app.modules.codegen.technical_planning.resolve_code_agent_provider_and_model") as slot,
        ):
            context.return_value.__enter__.return_value = session
            keys.return_value.get_keys.return_value = {"github": "test-token"}
            task = CodegenService().prepare_generation_task(
                CurrentUser(id=USER, email=None, access_token="session"),
                PROJECT,
                CodegenRequest(
                    spec_id=SPEC, publish_only=True, sync_github=False, retention="delete"
                ),
            )
            slot.assert_not_called()
            return task

    def test_publish_requires_no_llm_and_always_keeps_files_and_syncs(self):
        task = self.build()
        self.assertTrue(task.publish_only)
        self.assertTrue(task.requires_github)
        self.assertEqual(task.retention, "keep")
        self.assertEqual(task.provider, "")

    def test_foreign_project_is_rejected(self):
        with self.assertRaises(CodegenError) as caught:
            self.build(owner=str(uuid.uuid4()))
        self.assertEqual(caught.exception.status_code, 404)

    def test_unverified_or_other_spec_cannot_be_published(self):
        for options in (
            {"doc_spec": str(uuid.uuid4())},
            {"status": "verification_failed"},
            {"generated": False},
        ):
            with self.subTest(options=options), self.assertRaises(CodegenError) as caught:
                self.build(**options)
            self.assertEqual(caught.exception.code, "code_not_generated")


class PublicationPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = Path(self.tmp.name)
        (self.workspace / "src").mkdir()
        (self.workspace / "src/app.py").write_text("print('retained')", encoding="utf-8")
        self.task = CodegenTask(
            user_id=USER,
            access_token="session",
            project_id=PROJECT,
            project_name="Demo",
            spec_id=SPEC,
            spec_name="Catalog",
            level="full",
            retention="keep",
            sync_github=True,
            stack="fastapi-react",
            prompt="",
            provider="",
            model="",
            api_keys={"github": "test-token"},
            repo_name="owner/demo",
            branch="main",
            workspace_dir=self.workspace,
            publish_only=True,
        )
        self.service = CodegenService()
        for name, value in (
            ("_active_generation_tasks", {}),
            ("_project_locks", {}),
            ("_semaphore", asyncio.Semaphore(1)),
        ):
            patcher = patch.object(CodegenService, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(CodegenService, "_schedule_task_expiration")
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_publishes_existing_files_without_provisioning_or_generating(self):
        with (
            patch("app.modules.codegen.service.strategy_for") as strategy,
            patch("app.modules.codegen.verification_orchestrator.verify_artifact_contract", new_callable=AsyncMock),
            patch("app.modules.codegen.service.GitHubService") as github,
            patch("app.modules.codegen.telemetry_and_persistence.save_code_generation_document") as persist,
        ):
            github.return_value.commit_and_push_workspace.return_value = {"commit_sha": "abc123"}
            await self.service._run_generation_pipeline(self.task)
            strategy.assert_not_called()
            github.return_value.commit_and_push_workspace.assert_called_once()
            self.assertTrue(persist.call_args.kwargs["generated"])
        self.assertEqual(self.task.final_info["status"], "completed")
        self.assertEqual(self.task.event_log[-1]["kind"], "done")
        self.assertTrue((self.workspace / "src/app.py").exists())

    async def test_failed_push_or_verification_preserves_original_document_and_files(self):
        for failure in ("push", "verification"):
            with (
                self.subTest(failure=failure),
                patch(
                    "app.modules.codegen.verification_orchestrator.verify_artifact_contract", new_callable=AsyncMock
                ) as verify,
                patch("app.modules.codegen.service.GitHubService") as github,
                patch("app.modules.codegen.telemetry_and_persistence.save_code_generation_document") as persist,
            ):
                if failure == "push":
                    github.return_value.commit_and_push_workspace.side_effect = HTTPException(
                        409, "rejected"
                    )
                else:
                    verify.side_effect = CodegenError("verification_failed", "Tests failed")
                await self.service._run_generation_pipeline(self.task)
                persist.assert_not_called()
                if failure == "verification":
                    github.return_value.commit_and_push_workspace.assert_not_called()
                self.assertEqual(self.task.event_log[-1]["kind"], "error")
                self.assertTrue((self.workspace / "src/app.py").exists())

    async def test_busy_project_does_not_publish(self):
        with (
            patch.object(CodegenService, "get_active_generation", return_value=MagicMock(run_id="other")),
            patch("app.modules.codegen.service.GitHubService") as github,
        ):
            await self.service._run_generation_pipeline(self.task)
            github.assert_not_called()
        self.assertEqual(self.task.event_log[-1]["payload"]["code"], "project_busy")

    async def test_missing_workspace_does_not_invoke_github(self):
        self.task.workspace_dir = self.workspace / "absent"
        with patch("app.modules.codegen.service.GitHubService") as github:
            await self.service._run_generation_pipeline(self.task)
            github.assert_not_called()
        self.assertEqual(self.task.event_log[-1]["payload"]["code"], "workspace_missing")


class GitPublicationTests(unittest.TestCase):
    def test_existing_remote_history_and_retry_of_an_unpushed_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            remote = root / "remote.git"
            seed = root / "seed"
            workspace = root / "workspace"
            subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
            seed.mkdir()
            _run_git(["init", "-b", "main"], seed)
            (seed / "specs.md").write_text("specs", encoding="utf-8")
            _run_git(["add", "-A"], seed)
            _run_git(
                [
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.com",
                    "commit",
                    "-m",
                    "specs",
                ],
                seed,
            )
            _run_git(["push", str(remote), "main"], seed)
            parent = _run_git(["rev-parse", "HEAD"], seed)
            workspace.mkdir()
            (workspace / "app.py").write_text("generated", encoding="utf-8")
            original = _run_git
            fail_push = True

            def git(args, cwd, token=None):
                nonlocal fail_push
                if args[:3] == ["remote", "get-url", "origin"]:
                    return "https://github.com/owner/demo"
                args = [
                    str(remote) if arg == "https://github.com/owner/demo" else arg for arg in args
                ]
                if args[0] == "push" and fail_push:
                    fail_push = False
                    raise HTTPException(503, "temporary failure")
                return original(args, cwd, token=None)

            service = GitHubService()
            with (
                patch.object(service, "_get_gh_token", return_value="test-token"),
                patch("app.modules.github.service._run_git", side_effect=git),
            ):
                with self.assertRaises(HTTPException):
                    service.commit_and_push_workspace(
                        "session", USER, "owner/demo", "main", str(workspace), "generated"
                    )
                local_sha = original(["rev-parse", "HEAD"], workspace)
                self.assertEqual(original(["rev-parse", "HEAD^"], workspace), parent)
                result = service.commit_and_push_workspace(
                    "session", USER, "owner/demo", "main", str(workspace), "retry"
                )
                self.assertTrue(result["no_changes"])
                self.assertEqual(result["commit_sha"], local_sha)
                self.assertEqual(original(["rev-parse", "refs/heads/main"], remote), local_sha)
                self.assertEqual((workspace / "app.py").read_text(), "generated")


if __name__ == "__main__":
    unittest.main()


class CodegenCancelTests(unittest.TestCase):
    def test_cancel_persists_cancelled_state_with_required_arguments(self):
        task = MagicMock()
        task.run_id = "run-cancel"
        task.process = None
        task.finished = False
        service = CodegenService()
        with (
            patch.object(CodegenService, "_active_generation_tasks", {"run-cancel": task}),
            patch("app.modules.codegen.telemetry_and_persistence.persist_generation_state_safely") as persist,
        ):
            service.cancel_generation("run-cancel")
        persist.assert_called_once()
        args, kwargs = persist.call_args
        self.assertIs(args[0], task)
        self.assertEqual(kwargs["status"], "cancelled")
        self.assertFalse(kwargs["generated"])
        self.assertTrue(task.finished)
