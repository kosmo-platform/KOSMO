import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.catalog.service import ProviderCatalogService
from app.core.pricing import PricingCatalogService
from app.core.pricing.sources.models_dev import ModelsDevPricingSource
from app.modules.codegen import verification_orchestrator
from app.modules.codegen.events import event, status_event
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


def test_remediation_keeps_full_reasoning_effort_without_low_variant(tmp_path: Path) -> None:
    task = _make_task(tmp_path)
    task.provider = "openai"
    task.model = "o3"

    cmd_remediation = build_opencode_command(task, "/workspace", prompt_override="Fix ruff error")
    assert "--variant" not in cmd_remediation

    task.provider = "deepseek"
    task.model = "deepseek-flash"
    cmd_deepseek = build_opencode_command(task, "/workspace", prompt_override="Fix pytest error")
    assert "--variant" not in cmd_deepseek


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

    # 1. Incomplete Pass 0 -> auto-continues in micro-batches until TASK-02 exists
    task_incomplete = _make_task(tmp_path, tasks_md=tasks_md)
    task_incomplete.session_id = "ses-o3-1"
    svc = CodegenService()
    handle = RuntimeHandle(workspace_dir=tmp_path)

    async def fake_stream(_handle, _engine, t: CodegenTask, _strategy, *, prompt_override=None, allow_session_fallback=False):
        assert prompt_override and "MICRO-BATCH CONTINUATION" in prompt_override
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


def test_micro_batch_refusal_resets_session_shrinks_batch_and_marks_code_limited(tmp_path: Path) -> None:
    PricingCatalogService.reset_cache()
    try:
        tasks_md = (
            "### TASK-01: Crear esquema\n- **Archivo:** `src/backend/backend/access_user_profiles/schemas.py`\n\n"
            "### TASK-02: Crear utilidades\n- **Archivo:** `src/backend/backend/access_user_profiles/utils.py`\n\n"
            "### TASK-03: Crear servicio\n- **Archivo:** `src/backend/backend/access_user_profiles/service.py`\n\n"
            "### TASK-04: Crear rutas\n- **Archivo:** `src/backend/backend/access_user_profiles/routes.py`\n"
        )
        base_dir = tmp_path / "src" / "backend" / "backend" / "access_user_profiles"
        base_dir.mkdir(parents=True, exist_ok=True)
        task = _make_task(tmp_path, tasks_md=tasks_md)
        task.session_id = "ses-poisoned"
        svc = CodegenService()
        handle = RuntimeHandle(workspace_dir=tmp_path)
        calls: list[tuple[str | None, bool, str]] = []

        async def fake_stream(_handle, _engine, t: CodegenTask, _strategy, *, prompt_override=None, allow_session_fallback=False):
            calls.append((t.session_id, allow_session_fallback, prompt_override or ""))
            turn_idx = len(calls)
            if turn_idx == 1:
                svc._emit_and_record_event(
                    t,
                    event("text", text="I\u2019m sorry, but that request is too extensive to be completed in a single response."),
                )
            elif turn_idx == 2:
                (base_dir / "schemas.py").write_text("# schemas\n" * 3, encoding="utf-8")
                (base_dir / "utils.py").write_text("# utils\n" * 3, encoding="utf-8")
                t.session_id = "ses-fresh-2"
            else:
                (base_dir / "service.py").write_text("# service\n" * 3, encoding="utf-8")
                (base_dir / "routes.py").write_text("# routes\n" * 3, encoding="utf-8")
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
                    task,
                    handle=handle,
                    engine=MagicMock(),
                    strategy=MagicMock(),
                    baseline_migrations=set(),
                )
            )

        assert err is None
        assert len(calls) == 3
        # Turn 1 kept existing session and sent batch of 3
        assert calls[0][0] == "ses-poisoned"
        assert "(3 of 4 remaining)" in calls[0][2]
        # Turn 2 reset session after refusal and shrank batch to 2
        assert calls[1][0] is None
        assert calls[1][1] is False
        assert "(2 of 4 remaining)" in calls[1][2]
        # Turn 3 reused fresh session and finished remaining 2 tasks
        assert calls[2][0] == "ses-fresh-2"
        assert "(2 of 2 remaining)" in calls[2][2]
        assert PricingCatalogService.is_code_limited("openai", "o3") is True
    finally:
        PricingCatalogService.reset_cache()


def test_build_remediation_prompt_compacts_oversized_missing_task_lists(tmp_path: Path) -> None:
    task = _make_task(tmp_path)
    problems = (
        [f"ruff backend err {idx}" for idx in range(3)]
        + [f"Tarea incumplida: TASK-{idx:02d}: archivo pendiente" for idx in range(1, 11)]
        + [f"Trazabilidad: test_req_01_ac{idx}: faltante" for idx in range(1, 21)]
    )
    prompt = verification_orchestrator.build_remediation_prompt(task, problems, attempt=1, max_attempts=3)
    assert "ruff backend err 2" in prompt
    assert "TASK-03: archivo pendiente" in prompt
    assert "TASK-04: archivo pendiente" not in prompt
    assert "Trazabilidad: test_req_01_ac6: faltante" in prompt
    assert "Trazabilidad: test_req_01_ac7: faltante" not in prompt
    assert "+21 additional unimplemented task/traceability items" in prompt


def test_remediation_loop_resets_session_on_zero_edit_stall(tmp_path: Path) -> None:
    PricingCatalogService.reset_cache()
    try:
        (tmp_path / "src" / "backend" / "backend").mkdir(parents=True, exist_ok=True)
        main_py = tmp_path / "src" / "backend" / "backend" / "main.py"
        main_py.write_text("# initial\n", encoding="utf-8")

        task = _make_task(tmp_path)
        task.session_id = "ses-stuck"
        svc = CodegenService()
        handle = RuntimeHandle(workspace_dir=tmp_path)
        remediation_calls: list[tuple[str | None, bool]] = []

        async def fake_stream(_handle, _engine, t: CodegenTask, _strategy, *, prompt_override=None, allow_session_fallback=False):
            remediation_calls.append((t.session_id, allow_session_fallback))
            if len(remediation_calls) == 1:
                svc._emit_and_record_event(t, event("text", text="I have already begun implementing everything."))
            else:
                main_py.write_text("# fixed\n", encoding="utf-8")
            return None

        verify_calls = 0

        async def fake_verify(_task, **_kwargs):
            nonlocal verify_calls
            verify_calls += 1
            if verify_calls <= 2:
                return (["ruff backend falló: I001"], [])
            return ([], [])

        with (
            patch.object(svc, "_consume_execution_stream", new=AsyncMock(side_effect=fake_stream)),
            patch("app.modules.codegen.verification_orchestrator.run_verification_and_collect_issues", new=AsyncMock(side_effect=fake_verify)),
            patch("app.modules.codegen.service.write_deploy_files"),
            patch("app.modules.codegen.service.write_base_scaffold"),
            patch("app.modules.codegen.service.write_kosmo_verification_assets"),
            patch("app.modules.codegen.service.write_workspace_gitignore"),
        ):
            remaining, terminal_err = asyncio.run(
                svc._run_remediation_loop(
                    task,
                    handle=handle,
                    engine=MagicMock(),
                    strategy=MagicMock(),
                    shared_db_sandbox=None,
                    baseline_migrations=set(),
                    prior_git_head=None,
                )
            )

        assert terminal_err is None
        assert remaining == []
        assert len(remediation_calls) == 2
        assert remediation_calls[0] == ("ses-stuck", True)
        assert remediation_calls[1] == (None, False)
        assert PricingCatalogService.is_code_limited("openai", "o3") is True
    finally:
        PricingCatalogService.reset_cache()


def test_parse_opencode_models_filters_niche_models_and_preserves_codegen_candidates() -> None:
    payload = {
        "openai": {
            "models": {
                "gpt-5.4": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 128000}},
                "o3": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 100000}},
                "gpt-5.4-nano": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 128000}},
                "gpt-6-astra-healthcare": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 128000}},
                "gpt-daybreak-blue-latest": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 32768}},
            }
        },
        "google": {
            "models": {
                "gemini-2.5-pro": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 65536}},
                "gemini-3.1-flash-lite-image": {"tool_call": True, "modalities": {"output": ["text", "image"]}, "limit": {"output": 4096}},
                "gemini-3.1-flash-live-preview": {"tool_call": True, "family": "gemini-live", "modalities": {"output": ["text"]}, "limit": {"output": 65536}},
                "deep-research-preview-04-2026": {"tool_call": True, "modalities": {"output": ["text"]}, "limit": {"output": 65536}},
            }
        },
    }
    parsed = ModelsDevPricingSource.parse_opencode_models(payload)
    assert parsed["openai"] == frozenset({"gpt-5.4", "o3"})
    assert parsed["google"] == frozenset({"gemini-2.5-pro"})


def test_catalog_skips_code_limited_model_for_opencode_default_while_preserving_selection() -> None:
    PricingCatalogService.reset_cache()
    try:
        PricingCatalogService._opencode_models = {
            "openai": frozenset({"o3", "gpt-4o", "gpt-5.4"}),
        }
        PricingCatalogService.mark_code_limited("openai", "o3")
        PricingCatalogService.mark_code_limited("openai", "gpt-4o")

        fake_rows = [
            MagicMock(provider="openai", model_id="gpt-4o", display_name="gpt-4o", context_window=128000, is_reasoning=False),
            MagicMock(provider="openai", model_id="gpt-5.4", display_name="gpt-5.4", context_window=200000, is_reasoning=True),
            MagicMock(provider="openai", model_id="o3", display_name="o3", context_window=200000, is_reasoning=True),
        ]
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = False
        fake_session.scalars.return_value.all.return_value = fake_rows

        with (
            patch.object(PricingCatalogService, "refresh_if_needed", return_value=True),
            patch("app.core.catalog.service.get_sync_session", return_value=fake_session),
        ):
            catalog = ProviderCatalogService.get_catalog()

        openai_entry = catalog["openai"]
        assert set(openai_entry["opencode_models"]) == {"gpt-4o", "gpt-5.4", "o3"}
        assert openai_entry["model_details"]["o3"]["code_limited"] is True
        assert openai_entry["model_details"]["gpt-4o"]["code_limited"] is True
        assert openai_entry["model_details"]["gpt-5.4"]["code_limited"] is False
        assert openai_entry["opencode_default_model"] == "gpt-5.4"
    finally:
        PricingCatalogService.reset_cache()


def test_dynamic_continuation_limit_scales_for_large_specs_and_stops_on_stall(tmp_path: Path) -> None:
    # 1. 14 pending tasks completing 2 per turn across 7 turns (> 6) finishes cleanly
    tasks_lines = [
        f"### TASK-{i:02d}: Crear modulo {i}\n- **Archivo:** `src/backend/backend/mod_{i:02d}.py`\n"
        for i in range(1, 15)
    ]
    base_dir = tmp_path / "src" / "backend" / "backend"
    base_dir.mkdir(parents=True, exist_ok=True)
    task = _make_task(tmp_path, tasks_md="\n".join(tasks_lines))
    svc = CodegenService()
    handle = RuntimeHandle(workspace_dir=tmp_path)
    prompts_seen: list[str] = []

    async def fake_stream(_handle, _engine, _t: CodegenTask, _strategy, *, prompt_override=None, allow_session_fallback=False):
        prompts_seen.append(prompt_override or "")
        turn_idx = len(prompts_seen)
        start = (turn_idx - 1) * 2 + 1
        for idx in (start, start + 1):
            if idx <= 14:
                (base_dir / f"mod_{idx:02d}.py").write_text(f"# mod {idx}\n", encoding="utf-8")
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
                task,
                handle=handle,
                engine=MagicMock(),
                strategy=MagicMock(),
                baseline_migrations=set(),
            )
        )

    assert err is None
    assert len(prompts_seen) == 7
    assert "(1/16)" in prompts_seen[0]
    assert "(7/16)" in prompts_seen[-1]
    assert verification_orchestrator.missing_spec_tasks(task) == []

    # 2. Huge stalled spec caps at 20 and breaks in 2 silent stalled turns
    big_tasks_lines = [
        f"### TASK-{i:02d}: Crear extra {i}\n- **Archivo:** `src/backend/backend/extra_{i:02d}.py`\n"
        for i in range(1, 31)
    ]
    stalled_task = _make_task(tmp_path / "stalled", tasks_md="\n".join(big_tasks_lines))
    stalled_task.workspace_dir.mkdir(parents=True, exist_ok=True)
    stalled_prompts: list[str] = []

    async def fake_stall(_handle, _engine, _t: CodegenTask, _strategy, *, prompt_override=None, allow_session_fallback=False):
        stalled_prompts.append(prompt_override or "")
        return None

    with (
        patch.object(svc, "_consume_execution_stream", new=AsyncMock(side_effect=fake_stall)),
        patch("app.modules.codegen.service.write_deploy_files"),
        patch("app.modules.codegen.service.write_base_scaffold"),
        patch("app.modules.codegen.service.write_kosmo_verification_assets"),
        patch("app.modules.codegen.service.write_workspace_gitignore"),
    ):
        err2 = asyncio.run(
            svc._continue_incomplete_tasks_if_needed(
                stalled_task,
                handle=RuntimeHandle(workspace_dir=stalled_task.workspace_dir),
                engine=MagicMock(),
                strategy=MagicMock(),
                baseline_migrations=set(),
            )
        )

    assert err2 is None
    assert len(stalled_prompts) == 2
    assert "(1/20)" in stalled_prompts[0]
