"""Pruebas completas para el flujo SSOT de regeneración incremental, snapshots y purga ante fallos."""
from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings
from app.modules.codegen import telemetry_and_persistence, templates
from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.lock import CodegenLock, LockedError
from app.modules.codegen.project_context import build_project_context_from_docs
from app.modules.codegen.regeneration_changes import (
    analyze_spec_changes_for_regeneration,
    format_regeneration_changes_for_prompt,
    normalize_spec_document_text,
    spec_document_hash,
)
from app.modules.codegen.schemas import CodegenArtifacts, CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.tasks_contract import validate_task_plan


def _make_task(
    workspace: Path,
    *,
    spec_id: str | None = "spec-1",
    spec_name: str | None = "Usuarios",
    retention: str = "delete",
    sync_github: bool = True,
    is_regeneration: bool = False,
    implemented_spec_ids: set[str] | None = None,
    specs: list[dict] | None = None,
    documents: dict | None = None,
    regeneration_spec_changes: list | None = None,
) -> CodegenTask:
    return CodegenTask(
        user_id=str(uuid.uuid4()),
        access_token="tok",
        project_id=str(uuid.uuid4()),
        project_name="Demo",
        spec_id=spec_id,
        spec_name=spec_name,
        level="static-lint",
        retention=retention,
        sync_github=sync_github,
        stack="fastapi-react",
        provider="openai",
        model="gpt-5.4",
        api_keys={"openai": "sk-test", "github": "ghp-test"},
        repo_name="acme/demo",
        branch="main",
        workspace_dir=workspace,
        specs=specs
        or [
            {"id": "spec-1", "name": "Usuarios", "position": 0, "dependencies": []},
            {"id": "spec-2", "name": "Pedidos", "position": 1, "dependencies": ["spec-1"]},
            {"id": "spec-3", "name": "Reportes", "position": 2, "dependencies": ["spec-2"]},
        ],
        implemented_spec_ids=implemented_spec_ids or set(),
        documents=documents or {"project": {}, "specs": {}},
        is_regeneration=is_regeneration,
        regeneration_changed_spec_ids=[item.spec_id for item in (regeneration_spec_changes or [])],
        regeneration_spec_changes=regeneration_spec_changes or [],
    )


def test_spec_hash_normalization_avoids_whitespace_false_positives() -> None:
    base = "# Overview\r\nLinea 1   \r\n\r\nLinea 2\t\r\n"
    reformatted = "\n# Overview\nLinea 1\n\nLinea 2\n\n"
    assert normalize_spec_document_text(base) == normalize_spec_document_text(reformatted)
    assert spec_document_hash(base) == spec_document_hash(reformatted)
    assert spec_document_hash(base) != spec_document_hash("# Overview\nLinea 1\nLinea 2 modificada")


def test_regeneration_changes_classify_added_modified_removed_unchanged() -> None:
    prev_req = (
        "# Requisitos\n\n"
        "### Requisito 1: Registro\nEl sistema debe registrar usuarios.\n\n"
        "### Requisito 2: Perfil\nEl sistema debe mostrar perfil.\n\n"
        "### Requisito 3: Exportar CSV\nEl sistema debe exportar CSV."
    )
    curr_req = (
        "# Requisitos\n\n"
        "### Requisito 1: Registro\nEl sistema debe registrar usuarios.\n\n"
        "### Requisito 2: Perfil\nEl sistema debe editar perfil y avatar.\n\n"
        "### Requisito 4: Auditoría\nEl sistema debe registrar auditoría."
    )
    changes = analyze_spec_changes_for_regeneration(
        spec_id="spec-1",
        spec_name="Usuarios",
        previous_overview="Visión v1",
        current_overview="Visión v2",
        previous_requirements=prev_req,
        current_requirements=curr_req,
    )
    assert changes.overview_changed is True
    assert changes.requirements_changed is True
    assert changes.unchanged_requirements == ["REQ-01"]
    assert [rid for rid, _ in changes.added_requirements] == ["REQ-04"]
    assert [rid for rid, _, _ in changes.modified_requirements] == ["REQ-02"]
    assert [rid for rid, _ in changes.removed_requirements] == ["REQ-03"]

    rendered = format_regeneration_changes_for_prompt(
        [changes], frozen_specs=[("Pedidos", "pedidos")]
    )
    assert "INCREMENTAL REGENERATION MODE" in rendered
    assert "FROZEN MODULES" in rendered and "`pedidos`" in rendered
    assert "UNCHANGED REQUIREMENTS" in rendered and "REQ-01" in rendered
    assert "[REQ-04 ADDED]" in rendered
    assert "[REQ-02 MODIFIED]" in rendered
    assert "[REQ-03 REMOVED]" in rendered


def test_eligibility_frontier_authority_and_pending_locks() -> None:
    specs = [
        {"id": "spec-1", "name": "Usuarios", "position": 0, "dependencies": []},
        {"id": "spec-2", "name": "Pedidos", "position": 1, "dependencies": ["spec-1"]},
        {"id": "spec-3", "name": "Reportes", "position": 2, "dependencies": ["spec-2"]},
    ]

    # Caso A: Spec 1 tiene código, Spec 2 solo tiene overview -> Spec 1 mantiene autoridad
    snapshots_s1 = {
        "spec-1": {
            "overview_hash": spec_document_hash("ov-1"),
            "requirements_hash": spec_document_hash("req-1"),
        }
    }
    docs_no_change = {
        "spec-1": {"overview": "ov-1", "requirements": "req-1"},
        "spec-2": {"overview": "ov-2-borrador", "requirements": ""},
    }
    with (
        patch.object(settings, "codegen_strict_spec_order", True),
        patch.object(CodegenLock, "specs", return_value=specs),
        patch.object(CodegenLock, "implemented", return_value={"spec-1"}),
        patch.object(CodegenLock, "spec_documents_map", return_value=docs_no_change),
        patch.object(CodegenLock, "compiled_snapshots_map", return_value=snapshots_s1),
    ):
        lock = CodegenLock("proj-1")
        elig = lock.evaluate_eligibility()
        assert elig.active_frontier_spec_id == "spec-1"
        assert elig.specs["spec-1"].role == "active_frontier"
        assert elig.specs["spec-1"].can_regenerate is False
        assert elig.specs["spec-1"].blocked_reason == "no_spec_changes"
        assert elig.specs["spec-2"].role == "next_pending"
        assert elig.specs["spec-2"].can_generate is True
        assert elig.specs["spec-3"].role == "locked_future"
        assert elig.specs["spec-3"].can_generate is False

        with pytest.raises(LockedError) as exc_no_chg:
            lock.assert_codegen_allowed("spec-1", False, mode="regenerate")
        assert exc_no_chg.value.code == "no_spec_changes"

    # Caso B: Spec 1 cambia mientras Spec 2 solo tiene overview -> Spec 1 regenera y Spec 2 espera
    docs_s1_edited = {
        "spec-1": {"overview": "ov-1 editado", "requirements": "req-1"},
        "spec-2": {"overview": "ov-2-borrador", "requirements": ""},
    }
    with (
        patch.object(settings, "codegen_strict_spec_order", True),
        patch.object(CodegenLock, "specs", return_value=specs),
        patch.object(CodegenLock, "implemented", return_value={"spec-1"}),
        patch.object(CodegenLock, "spec_documents_map", return_value=docs_s1_edited),
        patch.object(CodegenLock, "compiled_snapshots_map", return_value=snapshots_s1),
    ):
        lock = CodegenLock("proj-1")
        elig = lock.evaluate_eligibility()
        assert elig.specs["spec-1"].can_regenerate is True
        assert elig.specs["spec-2"].can_generate is False
        assert elig.specs["spec-2"].blocked_reason == "pending_frontier_regeneration"
        assert lock.assert_codegen_allowed("spec-1", False, mode="auto") is True
        with pytest.raises(LockedError) as exc_wait:
            lock.assert_codegen_allowed("spec-2", False, mode="generate")
        assert exc_wait.value.code == "pending_frontier_regeneration"

    # Caso C: Spec 1 y Spec 2 ya tienen código; se edita Spec 1 -> Spec 2 hereda la autoridad y Spec 3 se bloquea
    snapshots_s1_s2 = {
        **snapshots_s1,
        "spec-2": {
            "overview_hash": spec_document_hash("ov-2"),
            "requirements_hash": spec_document_hash("req-2"),
        },
    }
    docs_s1_changed_after_s2 = {
        "spec-1": {"overview": "ov-1", "requirements": "req-1 modificado"},
        "spec-2": {"overview": "ov-2", "requirements": "req-2"},
    }
    with (
        patch.object(settings, "codegen_strict_spec_order", True),
        patch.object(CodegenLock, "specs", return_value=specs),
        patch.object(CodegenLock, "implemented", return_value={"spec-1", "spec-2"}),
        patch.object(CodegenLock, "spec_documents_map", return_value=docs_s1_changed_after_s2),
        patch.object(CodegenLock, "compiled_snapshots_map", return_value=snapshots_s1_s2),
    ):
        lock = CodegenLock("proj-1")
        elig = lock.evaluate_eligibility()
        assert elig.active_frontier_spec_id == "spec-2"
        assert elig.specs["spec-1"].role == "implemented_superseded"
        assert elig.specs["spec-1"].can_regenerate is False
        assert elig.specs["spec-1"].blocked_reason == "spec_superseded_by_frontier"
        assert elig.specs["spec-2"].role == "active_frontier"
        assert elig.specs["spec-2"].can_regenerate is True
        assert [item.id for item in elig.specs["spec-2"].pending_changed_specs] == ["spec-1"]
        assert elig.specs["spec-3"].blocked_reason == "pending_frontier_regeneration"
        with pytest.raises(LockedError) as exc_sup:
            lock.assert_codegen_allowed("spec-1", False, mode="regenerate")
        assert exc_sup.value.code == "spec_superseded_by_frontier"
        assert lock.assert_codegen_allowed("spec-2", False, mode="regenerate") is True


def test_contract_extra_slugs_and_delta_task_validation() -> None:
    contract = ArchitectureContract.for_spec(
        "Pedidos", "spec-2", extra_module_slugs=("usuarios",)
    )
    assert contract.is_allowed_path("src/backend/backend/usuarios/routes.py")
    assert contract.is_allowed_path("src/frontend/src/views/usuarios/UsersPage.tsx")
    assert not contract.is_allowed_path("src/backend/backend/reportes/routes.py")

    tasks_md = (
        "### TASK-01: Actualizar filtro en Usuarios\n"
        "- **Requisito Satisfecho:** REQ-02\n"
        "- **Archivo:** `src/backend/backend/usuarios/routes.py`\n"
        "- **Criterio de Aceptación:** Soporta filtro por rol activo.\n"
        "- **Dependencias:** Ninguna\n"
    )
    # Solo REQ-02 cambió; REQ-01 y REQ-03 no deben bloquear validación delta
    issues = validate_task_plan(
        tasks_md,
        "### Requisito 1\nx\n### Requisito 2\ny\n### Requisito 3\nz",
        contract,
        required_requirement_ids={"REQ-02"},
    )
    assert issues == []


def test_workspace_isolates_future_draft_specs_and_renders_regen_prompt(tmp_path: Path) -> None:
    stale_s2_dir = tmp_path / "specs" / "spec-2"
    stale_s2_dir.mkdir(parents=True)
    (stale_s2_dir / "overview.md").write_text("Borrador futuro", encoding="utf-8")

    # Simular código previo de spec-1 en disco
    mod_dir = tmp_path / "src" / "backend" / "backend" / "usuarios"
    mod_dir.mkdir(parents=True)
    (mod_dir / "models.py").write_text("class Usuario(Base):\n    pass\n", encoding="utf-8")

    spec_changes = analyze_spec_changes_for_regeneration(
        spec_id="spec-1",
        spec_name="Usuarios",
        previous_overview="ov v1",
        current_overview="ov v2",
        previous_requirements="### Requisito 1: Alta\nv1",
        current_requirements="### Requisito 1: Alta\nv2",
    )
    docs = {
        "project": {"steering": "FastAPI + React"},
        "specs": {
            "spec-1": {
                "overview": "ov v2",
                "requirements": "### Requisito 1: Alta\nv2",
                "technical_requirements": json.dumps({"module": "usuarios", "requirements": []}),
            },
            "spec-2": {
                "overview": "Solo overview de spec 2 aun sin codigo",
            },
        },
    }
    task = _make_task(
        tmp_path,
        spec_id="spec-1",
        spec_name="Usuarios",
        is_regeneration=True,
        implemented_spec_ids={"spec-1"},
        documents=docs,
        regeneration_spec_changes=[spec_changes],
    )

    templates.write_workspace(tmp_path, task, docs)
    assert (tmp_path / "specs" / "spec-1" / "overview.md").exists()
    assert not (tmp_path / "specs" / "spec-2").exists()

    ctx = build_project_context_from_docs(
        docs,
        task.specs,
        {"spec-1"},
        "spec-1",
        tmp_path,
        include_current_spec_on_regeneration=True,
    )
    assert "Usuario" in ctx

    prompt = templates.build_prompt(task)
    assert "INCREMENTAL REGENERATION MODE" in prompt
    assert "SPECIFICATION CHANGES SINCE LAST GENERATION" in prompt
    assert "ALEMBIC" in prompt.upper()


def test_regeneration_failure_preserves_previous_code_doc_and_first_gen_purges_disk(
    tmp_path: Path,
) -> None:
    # 1. save_code_generation_document en regeneración fallida mantiene generated=True y commit_sha
    existing_doc = SimpleNamespace(
        content=json.dumps(
            {
                "status": "completed",
                "commit_sha": "abc1234",
                "repo_url": "https://github.com/acme/demo",
                "files_count": 12,
                "summary": "ok",
            }
        ),
        generated=True,
        updated_at=None,
    )
    fake_session = MagicMock()
    fake_session.execute.return_value.scalar_one_or_none.return_value = existing_doc
    fake_cm = MagicMock()
    fake_cm.__enter__.return_value = fake_session
    fake_cm.__exit__.return_value = False

    spec_uuid_str = str(uuid.uuid4())
    task_regen = _make_task(tmp_path, spec_id=spec_uuid_str, is_regeneration=True, implemented_spec_ids={spec_uuid_str})
    with patch.object(telemetry_and_persistence, "get_sync_session", return_value=fake_cm):
        telemetry_and_persistence.save_code_generation_document(
            task_regen,
            CodegenArtifacts(),
            {},
            status="insufficient_balance",
            generated=False,
            error="Sin créditos",
        )
    assert existing_doc.generated is True
    saved_payload = json.loads(existing_doc.content)
    assert saved_payload["status"] == "completed"
    assert saved_payload["commit_sha"] == "abc1234"
    assert saved_payload["regeneration_status"] == "insufficient_balance"
    assert saved_payload["regeneration_error"] == "Sin créditos"

    # 2. _cleanup_after_pipeline purga workspace en disco cuando primera generación falla con retention=delete
    partial_dir = tmp_path / "src" / "backend"
    partial_dir.mkdir(parents=True)
    (partial_dir / "broken.py").write_text("partial", encoding="utf-8")

    task_first = _make_task(tmp_path, retention="delete", is_regeneration=False)
    strategy = MagicMock()
    handle = SimpleNamespace(workspace_dir=tmp_path)

    async def _run_cleanup() -> None:
        await CodegenService()._cleanup_after_pipeline(
            task_first,
            strategy=strategy,
            handle=handle,
            shared_db_sandbox=None,
            prior_git_head=None,
            push_ok=False,
            outcome="insufficient_balance",
            started_monotonic=0.0,
            artifacts=CodegenArtifacts(),
            commit_info={},
            delivery_warnings=[],
        )

    asyncio.run(_run_cleanup())
    strategy.cleanup.assert_called_once_with(handle, retain_files=False)
    assert not tmp_path.exists()


def test_eligibility_endpoint_and_cancel_preserves_implemented_spec() -> None:
    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.auth.dependencies import CurrentUser, get_current_user
    from app.modules.projects.guards import get_authorized_project

    user_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    spec_1 = str(uuid.uuid4())
    mock_project = MagicMock(id=uuid.UUID(project_id), owner_id=uuid.UUID(user_id))

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id, email="u@example.com", access_token="token"
    )
    app.dependency_overrides[get_authorized_project] = lambda: mock_project
    try:
        specs = [{"id": spec_1, "name": "Usuarios", "position": 0, "dependencies": []}]
        with (
            patch.object(CodegenLock, "specs", return_value=specs),
            patch.object(CodegenLock, "implemented", return_value={spec_1}),
            patch.object(
                CodegenLock,
                "spec_documents_map",
                return_value={spec_1: {"overview": "ov nuevo", "requirements": "req"}},
            ),
            patch.object(
                CodegenLock,
                "compiled_snapshots_map",
                return_value={
                    spec_1: {
                        "overview_hash": spec_document_hash("ov viejo"),
                        "requirements_hash": spec_document_hash("req"),
                    }
                },
            ),
            patch("app.modules.codegen.router.CodegenService.get_active_generation", return_value=None),
        ):
            elig_resp = TestClient(app).get(
                f"/api/v1/codegen/projects/{project_id}/eligibility"
            )
            assert elig_resp.status_code == 200
            body = elig_resp.json()
            assert body["active_frontier_spec_id"] == spec_1
            assert body["specs"][spec_1]["can_regenerate"] is True

            with (
                patch(
                    "app.modules.codegen.router.CodegenService.find_persisted_spec_id_for_generation",
                    return_value=spec_1,
                ),
                patch("app.modules.codegen.router.CodegenService.reset_project_code") as reset_mock,
            ):
                cancel_resp = TestClient(app).post(
                    f"/api/v1/codegen/projects/{project_id}/cancel",
                    json={"run_id": "expired-regen-run"},
                )
            assert cancel_resp.status_code == 200
            reset_mock.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_remediation_insufficient_balance_fails_without_partial_checkpoint_push(
    tmp_path: Path,
) -> None:
    from app.modules.codegen import verification_orchestrator, workspace_git

    task = _make_task(tmp_path, retention="delete", is_regeneration=False)
    service = CodegenService()
    handle = SimpleNamespace(workspace_dir=tmp_path)
    engine = MagicMock()
    strategy = MagicMock()

    async def _run_remediation() -> tuple[list[str], tuple[str, str] | None]:
        with (
            patch.object(
                verification_orchestrator,
                "run_verification_and_collect_issues",
                return_value=(["pytest failed"], []),
            ),
            patch.object(workspace_git, "create_git_checkpoint", return_value="chk123"),
            patch.object(workspace_git, "restore_git_checkpoint") as restore_chk,
            patch.object(
                service,
                "_consume_execution_stream",
                return_value={"code": "insufficient_balance", "message": "Créditos agotados"},
            ),
        ):
            res = await service._run_remediation_loop(
                task,
                handle=handle,
                engine=engine,
                strategy=strategy,
                shared_db_sandbox=None,
                baseline_migrations=set(),
                prior_git_head=None,
            )
            restore_chk.assert_not_called()
            return res

    warnings, terminal_err = asyncio.run(_run_remediation())
    assert warnings == []
    assert terminal_err == ("insufficient_balance", "Créditos agotados")

