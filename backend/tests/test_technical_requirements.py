"""Contrato técnico oculto: generación tolerante y uso por codegen."""

from unittest.mock import patch

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.technical_requirements import (
    content_hash,
    fallback,
    render_markdown,
    validate,
    verify_required_tests,
    with_generation_state,
)
from app.modules.codegen.templates import build_prompt

REQUIREMENTS = """# Requisitos: Catálogo
### Requisito 1: Alta
**Objetivo:** Registrar libros.
### Requisito 2: Baja
**Objetivo:** Dar de baja libros.
"""


def _contract() -> str:
    return (
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"required_tests":["test_alta"]},'
        '{"id":"REQ-02","business_goal":"Baja","data_rules":["baja logica"],'
        '"required_tests":["test_baja"]}]}'
    )


def test_technical_contract_validates_every_requirement():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    value, issues = validate(_contract(), REQUIREMENTS, contract)
    assert value is not None
    assert issues == []
    rendered = render_markdown(value)
    assert "REQ-01" in rendered
    assert "REQ-02" in rendered


def test_technical_contract_reports_missing_requirement():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    only_one = (
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"required_tests":["test_alta"]}]}'
    )
    _value, issues = validate(only_one, REQUIREMENTS, contract)
    assert any("REQ-02" in issue for issue in issues)


def test_technical_contract_fallback_is_usable_and_never_blocks():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    value = fallback(REQUIREMENTS, contract)
    assert {item["id"] for item in value["requirements"]} == {"REQ-01", "REQ-02"}
    assert value["fallback"] is True


def test_codegen_never_stops_when_technical_contract_generation_fails():
    service = CodegenService()
    documents = {
        "project": {},
        "specs": {
            "spec-1": {
                "overview": "Overview",
                "requirements": REQUIREMENTS,
            }
        },
    }
    with (
        patch.object(
            CodegenService,
            "_generate_technical_contract",
            return_value="no es json",
        ),
        patch("app.modules.agents.tools._save_document") as save_document,
    ):
        service._ensure_technical_requirements(
            project_id="project-1",
            user_id="user-1",
            spec_id="spec-1",
            spec_name="Catálogo",
            spec_description="Catálogo",
            spec_dependencies=[],
            documents=documents,
            provider="openai",
            model="gpt-4o",
            api_keys={"openai": "key"},
            specs=[],
            implemented_spec_ids=set(),
        )
    assert "technical_requirements" in documents["specs"]["spec-1"]
    assert documents["specs"]["spec-1"]["technical_requirements_valid"] is False
    save_document.assert_called_once()
    assert fallback(REQUIREMENTS, ArchitectureContract.for_spec("Catálogo", "spec-1"))["module"] == "cat_logo"


def test_codegen_prompt_contains_hidden_technical_contract(tmp_path):
    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Catálogo",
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
                    "technical_requirements": _contract(),
                }
            },
        },
        specs=[{"id": "spec-1", "name": "Catálogo", "dependencies": []}],
    )
    prompt = build_prompt(task)
    assert "CONTRATO TÉCNICO OCULTO" in prompt
    assert "POST /libros" in prompt


def test_write_workspace_keeps_technical_contract_out_of_visible_specs(tmp_path):
    from app.modules.codegen.templates import write_workspace

    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Catálogo",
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
            "specs": {"spec-1": {"technical_requirements": _contract()}},
        },
        specs=[{"id": "spec-1", "name": "Catálogo", "dependencies": []}],
    )
    write_workspace(tmp_path, task, task.documents)
    assert (tmp_path / ".kosmo" / "specs" / "spec-1" / "technical_requirements.json").exists()
    assert not (tmp_path / "specs" / "spec-1" / "technical_requirements.json").exists()
    assert (tmp_path / ".kosmo" / "e2e" / "runner.mjs").exists()
    assert ".kosmo/" in (tmp_path / ".gitignore").read_text(encoding="utf-8")


def test_hash_state_changes_when_requirements_change():
    first = content_hash("### Requisito 1: Alta")
    second = content_hash("### Requisito 1: Alta\n\nNuevo detalle")
    assert first != second
    state = with_generation_state(
        {"module": "catalogo", "requirements": []},
        requirements_text="### Requisito 1: Alta",
        tasks_text="### TASK-01",
    )
    assert state["requirements_hash"] == first
    assert state["tasks_hash"] == content_hash("### TASK-01")


def test_required_technical_tests_must_exist_in_generated_files(tmp_path):
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    value, issues = validate(_contract(), REQUIREMENTS, contract)
    assert value is not None and not issues
    assert verify_required_tests(tmp_path, value) == ["test_alta", "test_baja"]
    tests = tmp_path / "src" / "backend" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_contract.py").write_text(
        "def test_alta():\n    pass\n\ndef test_baja():\n    pass\n",
        encoding="utf-8",
    )
    assert verify_required_tests(tmp_path, value) == []


def test_technical_contract_requires_executable_test_names():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    no_names = (
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"required_tests":["probar el alta"]},'
        '{"id":"REQ-02","business_goal":"Baja","data_rules":["baja"],'
        '"required_tests":["test_baja"]}]}'
    )
    _value, issues = validate(no_names, REQUIREMENTS, contract)
    assert any("no declara nombres test_" in issue for issue in issues)


def test_technical_contract_requires_negative_test_for_error_cases():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    one_test = (
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"error_cases":[{"case":"duplicado","expected":"409"}],'
        '"required_tests":["test_alta"]},'
        '{"id":"REQ-02","business_goal":"Baja","data_rules":["baja"],'
        '"required_tests":["test_baja"]}]}'
    )
    _value, issues = validate(one_test, REQUIREMENTS, contract)
    assert any("test positivo y uno negativo" in issue for issue in issues)


def test_write_workspace_persists_hidden_traceability_matrix(tmp_path):
    import json

    from app.modules.codegen.templates import write_workspace

    technical = json.loads(_contract())
    technical["traceability"] = {
        "spec_id": "spec-1",
        "requirements": {"REQ-01": {"tasks": ["TASK-01"], "tests": ["test_alta"], "files": ["src/backend/backend/cat_logo/routes.py"]}},
        "tasks": {"TASK-01": {"requirements": ["REQ-01"], "files": ["src/backend/backend/cat_logo/routes.py"]}},
        "tests": {"test_alta": {"requirements": ["REQ-01"], "found": True, "assertive": True}},
        "issues": [],
    }
    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Catálogo",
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
        documents={"project": {}, "specs": {"spec-1": {"technical_requirements": json.dumps(technical)}}},
        specs=[{"id": "spec-1", "name": "Catálogo", "dependencies": []}],
    )
    write_workspace(tmp_path, task, task.documents)
    path = tmp_path / ".kosmo" / "specs" / "spec-1" / "traceability.json"
    assert path.exists()
    assert json.loads(path.read_text(encoding="utf-8"))["issues"] == []
