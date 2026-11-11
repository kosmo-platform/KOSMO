from pathlib import Path

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.tasks_contract import (
    parse_task_plan,
    requirement_ids_from_text,
    tasks_as_json,
    validate_task_plan,
    verify_task_files,
)
from app.modules.codegen.templates import write_manifest

REQUIREMENTS = """# Requisitos: Catálogo
### Requisito 1: Alta
### Requisito 2: Edición
### Requisito 3: Consulta
"""

VALID_TASKS = """# Plan de Tareas: Catálogo
### TASK-01: Modelo
- **Requisito Satisfecho:** REQ-01, REQ-02
- **Archivo:** `src/backend/backend/catalogo/models.py`
- **Capa:** models
- **Descripción:** Crear el modelo.
- **Criterio de Aceptación:** El modelo compila.
- **Dependencias:** Ninguna

### TASK-02: API
- **Requisito Satisfecho:** REQ-02, REQ-03
- **Archivo:** `src/backend/backend/catalogo/routes.py`, `src/backend/tests/test_catalogo.py`
- **Capa:** routes
- **Descripción:** Crear las rutas.
- **Criterio de Aceptación:** pytest pasa.
- **Dependencias:** TASK-01
"""


def _insert_file(root: Path, path: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("content", encoding="utf-8")


def test_architecture_contract_rejects_legacy_paths():
    contract = ArchitectureContract.for_spec("Catálogo de Libros", "spec-1")
    assert contract.module_slug == "cat_logo_de_libros"
    assert contract.is_allowed_path("src/backend/backend/cat_logo_de_libros/models.py")
    assert not contract.is_allowed_path("src/backend/models/libro.py")
    assert not contract.is_allowed_path("src/frontend/src/pages/CatalogoPage.tsx")
    assert "PROHIBIDO crear rutas de compatibilidad" in contract.render_for_prompt()


def test_valid_task_plan_detects_all_requirements_and_canonical_paths():
    contract = ArchitectureContract.for_spec("Catalogo", "spec-1")
    issues = validate_task_plan(VALID_TASKS, REQUIREMENTS, contract)
    assert issues == []
    tasks = parse_task_plan(VALID_TASKS)
    assert [task.task_id for task in tasks] == ["TASK-01: Modelo", "TASK-02: API"]
    assert tasks_as_json(VALID_TASKS)[0]["requirement_ids"] == ["REQ-01", "REQ-02"]
    assert requirement_ids_from_text(REQUIREMENTS) == {"REQ-01", "REQ-02", "REQ-03"}


def test_task_plan_rejects_legacy_paths_and_missing_requirements():
    contract = ArchitectureContract.for_spec("Catalogo", "spec-1")
    invalid = (
        VALID_TASKS
        .replace("src/backend/backend/catalogo/models.py", "src/backend/models/libro.py")
        .replace("REQ-03", "REQ-99")
    )
    issues = validate_task_plan(invalid, REQUIREMENTS, contract)
    assert any("compatibilidad prohibida" in issue for issue in issues)
    assert any("Requisitos sin tarea" in issue for issue in issues)


def test_verify_task_files_checks_declared_outputs(tmp_path):
    contract = ArchitectureContract.for_spec("Catalogo", "spec-1")
    assert verify_task_files(tmp_path, VALID_TASKS, contract)
    _insert_file(tmp_path, "src/backend/backend/catalogo/models.py")
    _insert_file(tmp_path, "src/backend/backend/catalogo/routes.py")
    _insert_file(tmp_path, "src/backend/tests/test_catalogo.py")
    assert verify_task_files(tmp_path, VALID_TASKS, contract) == []


def test_write_manifest_marks_current_spec_implemented(tmp_path):
    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-2",
        spec_name="Catálogo de Libros",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="",
        model="",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        specs=[
            {"id": "spec-1", "name": "Clientes", "position": 0, "dependencies": []},
            {"id": "spec-2", "name": "Catálogo", "position": 1, "dependencies": ["spec-1"]},
        ],
        implemented_spec_ids={"spec-1"},
    )
    write_manifest(tmp_path, task, {"spec-1", "spec-2"})
    manifest = (tmp_path / "specs" / "project" / "manifest.json").read_text(encoding="utf-8")
    assert '"implemented": true' in manifest
    assert manifest.count('"implemented": true') == 2


def test_generation_prompt_includes_canonical_contract():
    from app.modules.codegen.templates import build_prompt

    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Catálogo de Libros",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="",
        model="",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=Path("/tmp"),
        documents={"project": {}, "specs": {"spec-1": {"requirements": REQUIREMENTS}}},
        specs=[{"id": "spec-1", "name": "Catálogo", "dependencies": []}],
    )
    prompt = build_prompt(task)
    assert "src/backend/backend/cat_logo_de_libros" in prompt
    assert "src/frontend/src/views/cat_logo_de_libros" in prompt
    assert "PROHIBIDO crear rutas de compatibilidad" in prompt


def test_descriptions_do_not_invalidate_canonical_target_paths():
    contract = ArchitectureContract.for_spec("Catalogo", "spec-1")
    tasks = VALID_TASKS.replace(
        "- **Descripción:** Crear el modelo.",
        "- **Descripción:** Crear el modelo dentro de src/backend/ y src/frontend/src/; "
        "no usar src/backend/database.py ni src/frontend/src/pages/.",
    )
    assert validate_task_plan(tasks, REQUIREMENTS, contract) == []


def test_task_plan_normalizes_legacy_target_paths():
    from app.modules.codegen.tasks_contract import normalize_task_plan

    contract = ArchitectureContract.for_spec("Catalogo", "spec-1")
    legacy = VALID_TASKS.replace(
        "src/backend/backend/catalogo/models.py", "src/backend/database.py"
    )
    normalized = normalize_task_plan(legacy, contract)
    assert "src/backend/backend/database.py" in normalized
    assert validate_task_plan(normalized, REQUIREMENTS, contract) == []


def test_write_workspace_serializes_structured_tasks(tmp_path):
    from app.modules.codegen.templates import write_workspace

    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Catalog",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="",
        model="",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        documents={
            "project": {},
            "specs": {
                "spec-1": {
                    "requirements": REQUIREMENTS,
                    "tasks": VALID_TASKS,
                    "tasks_json": [{"task_id": "TASK-01"}],
                }
            },
        },
        specs=[{"id": "spec-1", "name": "Catalog", "dependencies": []}],
    )
    write_workspace(tmp_path, task, task.documents)
    written = (tmp_path / "specs" / "spec-1" / "tasks.json").read_text(encoding="utf-8")
    assert '"task_id": "TASK-01"' in written
