"""Tests unitarios y de integración para regeneración incremental agéntica en 2 fases."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.modules.codegen import (
    regeneration_plan,
    regeneration_prompts,
    requirements_audit,
    static_gates,
    technical_planning,
    verification_orchestrator,
)
from app.modules.codegen.events import event, status_event
from app.modules.codegen.regeneration_changes import analyze_spec_changes_for_regeneration
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService


def _build_regen_task(
    workspace: Path,
    *,
    spec_id: str = "spec-3",
    spec_name: str = "Apuntes",
    changed_spec_id: str = "spec-1",
    changed_spec_name: str = "Acceso",
) -> CodegenTask:
    changes = analyze_spec_changes_for_regeneration(
        spec_id=changed_spec_id,
        spec_name=changed_spec_name,
        previous_overview="ov v1",
        current_overview="ov v2",
        previous_requirements="### Requisito 1: Login\nv1",
        current_requirements="### Requisito 1: Login\nv2 con username",
    )
    return CodegenTask(
        user_id="user-1",
        access_token="tok",
        project_id="proj-1",
        project_name="Demo",
        spec_id=spec_id,
        spec_name=spec_name,
        level="full",
        retention="delete",
        sync_github=False,
        stack="fastapi-react",
        provider="deepseek",
        model="deepseek-chat",
        api_keys={"deepseek": "sk-test"},
        repo_name=None,
        branch="main",
        workspace_dir=workspace,
        specs=[
            {"id": "spec-1", "name": "Acceso", "description": "Auth", "dependencies": []},
            {"id": "spec-2", "name": "Materias", "description": "Catalogo", "dependencies": ["spec-1"]},
            {"id": "spec-3", "name": "Apuntes", "description": "Notas", "dependencies": ["spec-1", "spec-2"]},
        ],
        implemented_spec_ids={"spec-1", "spec-2", "spec-3"},
        documents={
            "project": {"steering": "FastAPI + React"},
            "specs": {
                "spec-1": {
                    "overview": "ov v2",
                    "requirements": "### Requisito 1: Login\nv2 con username",
                    "technical_requirements": json.dumps(
                        {
                            "module": "acceso",
                            "requirements": [{"id": "REQ-01", "required_tests": ["test_login_username"]}],
                        }
                    ),
                },
                "spec-3": {
                    "overview": "apuntes ov",
                    "requirements": "### Requisito 1: Notas\nv1",
                    "technical_requirements": json.dumps(
                        {
                            "module": "apuntes",
                            "requirements": [{"id": "REQ-01", "required_tests": ["test_notes_owner"]}],
                        }
                    ),
                },
            },
        },
        is_regeneration=True,
        regeneration_changed_spec_ids=[changed_spec_id],
        regeneration_spec_changes=[changes],
    )


def test_regeneration_plan_parser_validator_and_cross_spec_paths(tmp_path: Path) -> None:
    (tmp_path / "src" / "backend" / "backend" / "acceso").mkdir(parents=True)
    (tmp_path / "src" / "backend" / "backend" / "materias").mkdir(parents=True)
    (tmp_path / "src" / "backend" / "backend" / "acceso" / "models.py").write_text("class User: pass\n", encoding="utf-8")
    (tmp_path / "src" / "backend" / "backend" / "materias" / "services.py").write_text("def f(): pass\n", encoding="utf-8")

    task = _build_regen_task(tmp_path)
    brief_path = regeneration_plan.write_regeneration_changes_brief(tmp_path, task, "### Estado real\n- User")
    assert brief_path.exists()
    brief_text = brief_path.read_text(encoding="utf-8")
    assert "CHANGES FOR SPEC 'Acceso'" in brief_text
    assert "`acceso` — Acceso (`spec-1`): **MODIFICADA**" in brief_text

    bad_plan = """# Plan
## Análisis de Impacto
- **Specs modificadas:** Acceso

### REGEN-TASK-01: Archivo inexistente
- **Spec:** Acceso
- **Requisito:** REQ-01
- **Acción:** modify
- **Archivo:** src/backend/backend/acceso/no_existe.py
- **Criterio de Aceptación:** Actualiza campo
"""
    issues = regeneration_plan.validate_regeneration_plan(bad_plan, task, tmp_path)
    assert any("Consumidores cruzados detectados" in i for i in issues)
    assert any("no existe en disco" in i for i in issues)

    valid_plan = """# Plan de Regeneración Incremental

## Análisis de Impacto
- **Specs modificadas:** Acceso (`spec-1`)
- **Consumidores cruzados detectados:** `src/backend/backend/materias/services.py`
- **Requiere cambio de esquema BD:** sí

### REGEN-TASK-01: Añadir username en modelo Acceso
- **Spec:** Acceso
- **Requisito:** REQ-01
- **Acción:** modify
- **Archivo:** src/backend/backend/acceso/models.py
- **Descripción:** Añadir columna username única.
- **Criterio de Aceptación:** Usuario puede registrarse con username único.

### REGEN-TASK-02: Ajustar consumidor en Materias
- **Spec:** Materias
- **Requisito:** REQ-01
- **Acción:** modify
- **Archivo:** src/backend/backend/materias/services.py
- **Descripción:** Ajustar import o tipo si aplica.
- **Criterio de Aceptación:** Pytest de Materias sigue verde.
"""
    assert regeneration_plan.validate_regeneration_plan(valid_plan, task, tmp_path) == []

    no_impact_plan = """# Plan de Regeneración Incremental
## Análisis de Impacto
- **Specs modificadas:** Acceso
- **Consumidores cruzados detectados:** Ninguno
- **Requiere cambio de esquema BD:** no (`NO_CODE_IMPACT`)
"""
    assert regeneration_plan.validate_regeneration_plan(no_impact_plan, task, tmp_path) == []


def test_pending_regeneration_tasks_detects_early_phase1_and_unmodified_targets(tmp_path: Path) -> None:
    mod_dir = tmp_path / "src" / "backend" / "backend" / "acceso"
    mod_dir.mkdir(parents=True)
    models_py = mod_dir / "models.py"
    routes_py = mod_dir / "routes.py"
    models_py.write_text("v1\n", encoding="utf-8")
    routes_py.write_text("v1\n", encoding="utf-8")

    baseline_hashes = regeneration_plan.capture_workspace_file_hashes(tmp_path)

    # Simular que Fase 1 se adelantó editando models.py, pero routes.py y vista.tsx siguen pendientes
    models_py.write_text("v2_early\n", encoding="utf-8")
    plan_text = """# Plan
## Análisis de Impacto
- **Specs modificadas:** Acceso
- **Consumidores cruzados detectados:** Ninguno

### REGEN-TASK-01: Modelo
- **Spec:** Acceso
- **Requisito:** REQ-01
- **Acción:** modify
- **Archivo:** src/backend/backend/acceso/models.py
- **Criterio de Aceptación:** Columna agregada.

### REGEN-TASK-02: Rutas
- **Spec:** Acceso
- **Requisito:** REQ-01
- **Acción:** modify
- **Archivo:** src/backend/backend/acceso/routes.py
- **Criterio de Aceptación:** Login acepta username.

### REGEN-TASK-03: Vista nueva
- **Spec:** Acceso
- **Requisito:** REQ-01
- **Acción:** create
- **Archivo:** src/frontend/src/views/acceso/UsernameField.tsx
- **Criterio de Aceptación:** Campo visible.
"""
    pending = regeneration_plan.pending_regeneration_tasks(tmp_path, plan_text, baseline_hashes, set())
    assert len(pending) == 2
    assert any("REGEN-TASK-02" in item for item in pending)
    assert any("REGEN-TASK-03" in item for item in pending)
    assert not any("REGEN-TASK-01" in item for item in pending)


def test_run_planning_bundle_skips_headless_tasks_on_regen_and_refreshes_changed_specs(tmp_path: Path) -> None:
    task = _build_regen_task(tmp_path)
    planning_kwargs = {
        "project_id": task.project_id,
        "user_id": task.user_id,
        "spec_id": task.spec_id,
        "spec_name": task.spec_name,
        "spec_description": "Notas",
        "spec_dependencies": ["spec-1", "spec-2"],
        "documents": task.documents,
        "provider": task.provider,
        "model": task.model,
        "api_keys": task.api_keys,
        "specs": task.specs,
        "implemented_spec_ids": task.implemented_spec_ids,
        "workspace": tmp_path,
        "content_language": "es",
        "is_regeneration": True,
        "regeneration_spec_changes": task.regeneration_spec_changes,
    }

    with (
        patch.object(technical_planning, "ensure_technical_requirements") as ensure_tech,
        patch.object(technical_planning, "ensure_headless_tasks") as ensure_tasks,
    ):
        CodegenService._run_planning_bundle(planning_kwargs)
        ensure_tasks.assert_not_called()
        ensure_tech.assert_called_once()
        assert ensure_tech.call_args.kwargs["spec_id"] == "spec-1"

        # Generación inicial mantiene exactamente el flujo completo anterior
        initial_kwargs = {**planning_kwargs, "is_regeneration": False, "regeneration_spec_changes": None}
        CodegenService._run_planning_bundle(initial_kwargs)
        assert ensure_tasks.call_count == 1
        assert ensure_tech.call_count == 2


def test_two_phase_regeneration_retries_phase1_uses_same_session_and_continues_phase2(tmp_path: Path) -> None:
    mod_dir = tmp_path / "src" / "backend" / "backend" / "acceso"
    mod_dir.mkdir(parents=True)
    models_py = mod_dir / "models.py"
    models_py.write_text("v1\n", encoding="utf-8")

    task = _build_regen_task(tmp_path, spec_id="spec-1", spec_name="Acceso")
    service = CodegenService()
    handle = SimpleNamespace(workspace_dir=tmp_path)
    engine = MagicMock()

    calls: list[dict] = []

    class _TwoPhaseStrategy:
        async def execute(
            self,
            _handle,
            _engine,
            current_task: CodegenTask,
            prompt_override: str | None = None,
            *,
            prepare_workspace: bool | None = None,
            status_message: str | None = None,
        ):
            call_num = len(calls) + 1
            calls.append(
                {
                    "call_num": call_num,
                    "session_id": current_task.session_id,
                    "prepare_workspace": prepare_workspace,
                    "status_message": status_message,
                    "prompt": prompt_override or "",
                }
            )
            yield status_event("running", status_message or "running")
            if call_num == 1:
                # Turno 1: sale solo con texto sin crear el plan -> debe disparar reintento con --session
                yield event("session", session_id="sess-regen-1")
            elif call_num == 2:
                # Reintento Fase 1: escribe .kosmo/regeneration_plan.md
                plan_file = tmp_path / regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH
                plan_file.parent.mkdir(parents=True, exist_ok=True)
                plan_file.write_text(
                    "# Plan de Regeneración Incremental\n\n"
                    "## Análisis de Impacto\n"
                    "- **Specs modificadas:** Acceso\n"
                    "- **Consumidores cruzados detectados:** Ninguno\n"
                    "- **Requiere cambio de esquema BD:** sí\n\n"
                    "### REGEN-TASK-01: Actualizar modelo\n"
                    "- **Spec:** Acceso\n"
                    "- **Requisito:** REQ-01\n"
                    "- **Acción:** modify\n"
                    "- **Archivo:** src/backend/backend/acceso/models.py\n"
                    "- **Descripción:** Añadir username.\n"
                    "- **Criterio de Aceptación:** Existe username.\n",
                    encoding="utf-8",
                )
            elif call_num == 3:
                # Turno 3 (Fase 2): se corta sin editar models.py -> dispara continuación!
                pass
            elif call_num == 4:
                # Turno 4 (Continuación Fase 2): aplica el edit en models.py
                models_py.write_text("v2_updated\n", encoding="utf-8")

    baseline_hashes = regeneration_plan.capture_workspace_file_hashes(tmp_path)
    err = asyncio.run(
        service._run_two_phase_regeneration(
            handle=handle,
            engine=engine,
            task=task,
            strategy=_TwoPhaseStrategy(),
            baseline_hashes=baseline_hashes,
            baseline_migrations=set(),
        )
    )
    assert err is None
    assert len(calls) == 4
    assert calls[0]["prepare_workspace"] is True and calls[0]["session_id"] is None
    assert "PHASE 1: CODE IMPACT ANALYSIS" in calls[0]["prompt"]
    assert calls[1]["prepare_workspace"] is False and calls[1]["session_id"] == "sess-regen-1"
    assert "PREVIOUS PLAN VALIDATION ERRORS" in calls[1]["prompt"]
    assert calls[2]["prepare_workspace"] is False and calls[2]["session_id"] == "sess-regen-1"
    assert "PHASE 2: EXECUTION" in calls[2]["prompt"]
    assert calls[3]["prepare_workspace"] is False and calls[3]["session_id"] == "sess-regen-1"
    assert "INCOMPLETE REGENERATION" in calls[3]["prompt"]


def test_two_phase_regeneration_clean_session_fallback_when_token_budget_exceeded(tmp_path: Path) -> None:
    mod_dir = tmp_path / "src" / "backend" / "backend" / "acceso"
    mod_dir.mkdir(parents=True)
    models_py = mod_dir / "models.py"
    models_py.write_text("v1\n", encoding="utf-8")

    task = _build_regen_task(tmp_path, spec_id="spec-1", spec_name="Acceso")
    task.input_tokens = 6_500_000
    service = CodegenService()
    handle = SimpleNamespace(workspace_dir=tmp_path)
    engine = MagicMock()
    captured_prompts: list[tuple[str | None, str]] = []

    class _HighTokenStrategy:
        async def execute(
            self,
            _handle,
            _engine,
            current_task: CodegenTask,
            prompt_override: str | None = None,
            **_kwargs,
        ):
            captured_prompts.append((current_task.session_id, prompt_override or ""))
            if len(captured_prompts) == 1:
                yield event("session", session_id="sess-heavy")
                plan_file = tmp_path / regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH
                plan_file.parent.mkdir(parents=True, exist_ok=True)
                plan_file.write_text(
                    "# Plan\n## Análisis de Impacto\n- **Consumidores cruzados detectados:** Ninguno\n\n"
                    "### REGEN-TASK-01: Modelo\n- **Spec:** Acceso\n- **Requisito:** REQ-01\n"
                    "- **Acción:** modify\n- **Archivo:** src/backend/backend/acceso/models.py\n"
                    "- **Criterio de Aceptación:** Listo.\n",
                    encoding="utf-8",
                )
            else:
                models_py.write_text("v2\n", encoding="utf-8")

    baseline_hashes = regeneration_plan.capture_workspace_file_hashes(tmp_path)
    err = asyncio.run(
        service._run_two_phase_regeneration(
            handle=handle,
            engine=engine,
            task=task,
            strategy=_HighTokenStrategy(),
            baseline_hashes=baseline_hashes,
            baseline_migrations=set(),
        )
    )
    assert err is None
    assert len(captured_prompts) == 2
    assert captured_prompts[1][0] is None
    assert "fresh execution session" in captured_prompts[1][1]


def test_traceability_and_requirements_audit_support_cross_spec_regeneration(tmp_path: Path) -> None:
    task = _build_regen_task(tmp_path)
    regeneration_plan.write_regeneration_changes_brief(tmp_path, task, "")
    plan_file = tmp_path / regeneration_plan.REGENERATION_PLAN_RELATIVE_PATH
    plan_file.parent.mkdir(parents=True, exist_ok=True)
    plan_file.write_text(
        "# Plan\n## Análisis de Impacto\n- **Consumidores cruzados detectados:** Ninguno\n\n"
        "### REGEN-TASK-01: Login\n- **Spec:** Acceso\n- **Requisito:** REQ-01\n"
        "- **Acción:** modify\n- **Archivo:** src/backend/backend/acceso/routes.py\n"
        "- **Criterio de Aceptación:** Ok.\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "backend" / "backend" / "acceso").mkdir(parents=True)
    (tmp_path / "src" / "backend" / "backend" / "acceso" / "routes.py").write_text("# ok", encoding="utf-8")
    (tmp_path / "src" / "backend" / "tests").mkdir(parents=True)
    (tmp_path / "src" / "backend" / "tests" / "test_all.py").write_text(
        "def test_login_username():\n    assert 1 == 1\n\ndef test_notes_owner():\n    assert 2 == 2\n",
        encoding="utf-8",
    )
    for sid in ("spec-1", "spec-3"):
        sdir = tmp_path / ".kosmo" / "specs" / sid
        sdir.mkdir(parents=True)
        (sdir / "technical_requirements.json").write_text(
            task.documents["specs"][sid]["technical_requirements"], encoding="utf-8"
        )

    assert static_gates.standalone_traceability_issues(tmp_path, "spec-3") == []
    with (
        patch.object(verification_orchestrator, "deploy_contract_fatal", return_value=[]),
        patch.object(verification_orchestrator, "deploy_contract_warnings", return_value=[]),
        patch.object(verification_orchestrator, "quality_contract_issues", return_value=[]),
        patch.object(verification_orchestrator, "security_contract_issues", return_value=[]),
        patch.object(verification_orchestrator, "auth_contract_issues", return_value=[]),
        patch.object(verification_orchestrator, "check_spec_implementation", return_value=[]),
        patch.object(verification_orchestrator.telemetry_and_persistence, "persist_traceability"),
    ):
        structural, non_blocking, warnings = verification_orchestrator.collect_static_and_contract_issues(task)
        assert structural == []
        assert non_blocking == []
        assert warnings == []

    audit_targets = requirements_audit._target_audit_specs(task)
    assert [t[0] for t in audit_targets] == ["spec-1", "spec-3"]

    task.is_regeneration = False
    initial_targets = requirements_audit._target_audit_specs(task)
    assert [t[0] for t in initial_targets] == ["spec-3"]

    # Smoke check prompt builders
    analysis_prompt = regeneration_prompts.build_regeneration_analysis_prompt(task)
    assert "PHASE 1: CODE IMPACT ANALYSIS" in analysis_prompt
    assert "CONSUMIDORES" in analysis_prompt.upper()
