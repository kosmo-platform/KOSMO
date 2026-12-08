import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from app.modules.codegen import verification_orchestrator
from app.modules.codegen.events import status_event
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask, RuntimeHandle
from app.modules.codegen.service import CodegenService
from app.modules.codegen.strategies._container_runtime import build_opencode_command


def _make_task(workspace: Path, *, tasks_md: str = "") -> CodegenTask:
    specs_docs = {"tasks": tasks_md, "tasks_valid": True} if tasks_md else {}
    return CodegenTask(
        user_id="user-1",
        access_token="tok-1",
        project_id="proj-1",
        project_name="MoviePedia",
        spec_id="spec-1",
        spec_name="Access User Profiles",
        level="full",
        retention="keep",
        sync_github=True,
        stack="fastapi-react",
        prompt="Implement spec",
        provider="openai",
        model="o3",
        api_keys={"openai": "sk-oai"},
        repo_name="owner/repo",
        branch="main",
        workspace_dir=workspace,
        documents={"project": {}, "specs": {"spec-1": specs_docs}},
        specs=[{"id": "spec-1", "name": "Access User Profiles", "dependencies": []}],
    )


def test_remediation_variant_skipped_when_low_effort_disabled(tmp_path: Path) -> None:
    task = _make_task(tmp_path)
    task.provider = "openai"
    task.model = "o3"

    # Default remediation uses --variant low
    cmd_low = build_opencode_command(task, "/workspace", prompt_override="Fix ruff error")
    assert "--variant" in cmd_low and "low" in cmd_low

    # Continuation / incomplete-task remediation preserves full reasoning effort
    task._remediation_use_low_variant = False
    cmd_full = build_opencode_command(task, "/workspace", prompt_override="Continue remaining tasks")
    assert "--variant" not in cmd_full


def test_auto_continuation_skips_complete_pass0_and_resumes_incomplete_o3(tmp_path: Path) -> None:
    tasks_md = (
        "### TASK-01: Crear modelos\n"
        "- **Archivo:** `src/backend/backend/access_user_profiles/models.py`\n\n"
        "### TASK-02: Crear rutas\n"
        "- **Archivo:** `src/backend/backend/access_user_profiles/routes.py`\n"
    )
    models_py = tmp_path / "src" / "backend" / "backend" / "access_user_profiles" / "models.py"
    routes_py = tmp_path / "src" / "backend" / "backend" / "access_user_profiles" / "routes.py"
    models_py.parent.mkdir(parents=True, exist_ok=True)
    models_py.write_text("# models ok\n" * 3, encoding="utf-8")

    # 1. Incomplete Pass 0 -> auto-continues without --variant low until TASK-02 exists
    task_incomplete = _make_task(tmp_path, tasks_md=tasks_md)
    task_incomplete.session_id = "ses-o3-1"
    svc = CodegenService()
    handle = RuntimeHandle(workspace_dir=tmp_path)
    observed_low_flags: list[bool] = []

    async def fake_stream(_handle, _engine, t: CodegenTask, _strategy, *, prompt_override=None, allow_session_fallback=False):
        observed_low_flags.append(t._remediation_use_low_variant)
        assert prompt_override and "AUTO-CONTINUATION" in prompt_override
        assert allow_session_fallback is True
        routes_py.write_text("# routes ok\n" * 3, encoding="utf-8")
        return None

    with (
        patch.object(svc, "_consume_execution_stream", new=AsyncMock(side_effect=fake_stream)),
        patch("app.modules.codegen.service.write_deploy_files"),
        patch("app.modules.codegen.service.write_base_scaffold"),
        patch("app.modules.codegen.service.write_kosmo_verification_assets"),
        patch("app.modules.codegen.service.write_workspace_gitignore"),
    ):
        err = asyncio.run(
            svc._continue_incomplete_tasks_if_needed(
                task_incomplete,
                handle=handle,
                engine=MagicMock(),
                strategy=MagicMock(),
                baseline_migrations=set(),
            )
        )
    assert err is None
    assert observed_low_flags == [False]
    assert task_incomplete._remediation_use_low_variant is True
    assert verification_orchestrator.missing_spec_tasks(task_incomplete) == []

    # 2. Complete Pass 0 (DeepSeek normal behavior) -> zero continuation turns
    svc_complete = CodegenService()
    with patch.object(svc_complete, "_consume_execution_stream", new=AsyncMock()) as stream_mock:
        err2 = asyncio.run(
            svc_complete._continue_incomplete_tasks_if_needed(
                task_incomplete,
                handle=handle,
                engine=MagicMock(),
                strategy=MagicMock(),
                baseline_migrations=set(),
            )
        )
    assert err2 is None
    stream_mock.assert_not_awaited()


def test_pipeline_blocks_delivery_when_tasks_or_build_fail(tmp_path: Path) -> None:
    async def _run() -> None:
        task = _make_task(tmp_path)
        task.access_token = "tok"
        svc = CodegenService()
        handle = RuntimeHandle(workspace_dir=tmp_path)

        class _FakeStrategy:
            def provision(self, _task: CodegenTask) -> RuntimeHandle:
                return handle

            async def execute(self, *_args, **_kwargs):
                yield status_event("running", "ok")

            def collect(self, _handle: RuntimeHandle) -> CodegenArtifacts:
                return CodegenArtifacts(files=["src/backend/backend/access_user_profiles/models.py"])

            def cleanup(self, *_args, **_kwargs) -> None:
                return None

        with (
            patch.object(CodegenService, "_active_generation_tasks", {}),
            patch.object(CodegenService, "_project_locks", {}),
            patch.object(CodegenService, "_semaphore", asyncio.Semaphore(1)),
            patch.object(CodegenService, "_schedule_task_expiration"),
            patch.object(CodegenService, "_check_concurrency_and_lock_guards", return_value=None),
            patch.object(CodegenService, "_validate_generation_prerequisites"),
            patch("app.modules.codegen.telemetry_and_persistence.persist_generation_state_safely") as persist_mock,
            patch("app.modules.codegen.service.strategy_for", return_value=_FakeStrategy()),
            patch("app.modules.codegen.service.GitHubService") as gh_cls,
            patch("app.modules.codegen.service.write_deploy_files"),
            patch("app.modules.codegen.service.write_base_scaffold"),
            patch("app.modules.codegen.service.write_manifest") as manifest_mock,
            patch.object(svc, "_continue_incomplete_tasks_if_needed", new=AsyncMock(return_value=None)),
            patch(
                "app.modules.codegen.verification_orchestrator.run_verification_and_collect_issues",
                new=AsyncMock(
                    side_effect=lambda _task, **kw: (
                        kw["non_blocking_out"].append("Tarea incumplida: TASK-04: Auth router falta")
                        if kw.get("treat_non_blocking_as_warnings") and kw.get("non_blocking_out") is not None
                        else None,
                        (["ruff backend falló:\nUP006"], []),
                    )[1]
                ),
            ),
        ):
            gh_cls.return_value.prepare_workspace_repo.return_value = False
            await svc._run_generation_pipeline(task)

        manifest_mock.assert_not_called()
        gh_cls.return_value.commit_and_push_workspace.assert_not_called()
        assert task.final_info["status"] == "verification_failed"
        assert persist_mock.call_args.kwargs["generated"] is False
        assert persist_mock.call_args.kwargs["status"] == "verification_failed"
        assert task.event_log[-1]["kind"] == "error"
        assert task.event_log[-1]["payload"]["code"] == "verification_failed"

    asyncio.run(_run())
