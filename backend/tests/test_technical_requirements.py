"""Contrato técnico oculto: generación tolerante y uso por codegen."""

from unittest.mock import patch

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.technical_requirements import (
    content_hash,
    fallback,
    normalize_quality,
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
        '"required_tests":["test_alta_positivo","test_alta_negativo"]},'
        '{"id":"REQ-02","business_goal":"Baja","data_rules":["baja logica"],'
        '"required_tests":["test_baja_positivo","test_baja_negativo"]}]}'
    )


def test_technical_contract_validates_every_requirement():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    value, issues = validate(_contract(), REQUIREMENTS, contract)
    assert value is not None
    assert issues == []
    rendered = render_markdown(value)
    assert "REQ-01" in rendered
    assert "REQ-02" in rendered


def test_quality_contract_is_derived_for_ui_projects():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    value, issues = validate(
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"security_rules":["login requerido"],"required_tests":["test_alta_positivo","test_alta_negativo"]},'
        '{"id":"REQ-02","business_goal":"Baja","data_rules":["baja"],'
        '"required_tests":["test_baja_positivo","test_baja_negativo"]}],'
        '"ui":{"routes":["/libros"],"flows":[{"id":"alta","steps":[]}]}}',
        REQUIREMENTS,
        contract,
    )
    assert value is not None and not issues
    quality = value["quality"]
    assert quality["has_ui"] is True
    assert quality["has_api"] is True
    assert quality["has_database"] is True
    assert quality["frontend_component_tests"] is True
    assert quality["e2e"]["required"] is True


def test_quality_contract_skips_e2e_without_ui():
    quality = normalize_quality({
        "requirements": [{"id": "REQ-01", "required_tests": ["test_one"]}],
    })
    assert quality["has_ui"] is False
    assert quality["e2e"]["required"] is False


def test_technical_contract_reports_missing_requirement():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    only_one = (
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"required_tests":["test_alta_positivo","test_alta_negativo"]}]}'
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
    assert "CONTEXTO DEL PROYECTO" in prompt


def test_write_workspace_publishes_technical_contract_copy_in_specs(tmp_path):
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
    visible_contract = tmp_path / "specs" / "spec-1" / "technical_requirements.md"
    assert visible_contract.exists()
    assert "REQ-01" in visible_contract.read_text(encoding="utf-8")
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
    assert verify_required_tests(tmp_path, value) == [
        "test_alta_negativo",
        "test_alta_positivo",
        "test_baja_negativo",
        "test_baja_positivo",
    ]
    tests = tmp_path / "src" / "backend" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_contract.py").write_text(
        "def test_alta_positivo():\n    pass\n\ndef test_alta_negativo():\n    pass\n\n"
        "def test_baja_positivo():\n    pass\n\ndef test_baja_negativo():\n    pass\n",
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
    assert any("al menos dos tests" in issue for issue in issues)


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

def test_write_base_scaffold_adds_quality_tooling_and_ci(tmp_path):
    import json

    from app.modules.codegen.templates import write_base_scaffold

    task = CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id=None,
        spec_name=None,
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
    )
    write_base_scaffold(tmp_path, task)
    frontend = tmp_path / "src" / "frontend"
    package = json.loads((frontend / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["test"].startswith("vitest")
    assert "vitest" in package["devDependencies"]
    assert (frontend / "vitest.config.ts").exists()
    assert (frontend / "src" / "test" / "setup.ts").exists()
    tsconfig = json.loads((frontend / "tsconfig.json").read_text(encoding="utf-8"))
    assert tsconfig["compilerOptions"]["strict"] is True
    assert (tmp_path / ".github" / "workflows" / "ci.yml").exists()

def test_write_workspace_generates_quality_and_real_e2e_orchestrator(tmp_path):
    import json

    from app.modules.codegen.templates import write_workspace

    technical = json.loads(
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"required_tests":["test_alta"]}],'
        '"quality":{"has_ui":true,"frontend_component_tests":true,'
        '"e2e":{"required":true,"flows":["alta"]}},'
        '"ui":{"routes":["/libros"],"flows":[{"id":"alta","steps":[]}]}}'
    )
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
        documents={"project": {}, "specs": {"spec-1": {"technical_requirements": technical}}},
        specs=[{"id": "spec-1", "name": "Catálogo", "dependencies": []}],
    )
    write_workspace(tmp_path, task, task.documents)
    assert (tmp_path / ".kosmo" / "specs" / "spec-1" / "quality.json").exists()
    assert (tmp_path / ".kosmo" / "e2e" / "run-real.sh").exists()
    assert (tmp_path / "specs" / "spec-1" / "technical_requirements.md").exists()

def test_quality_tooling_merges_into_existing_frontend_package(tmp_path):
    import json

    from app.modules.codegen.templates import write_base_scaffold

    frontend = tmp_path / "src" / "frontend"
    frontend.mkdir(parents=True)
    (frontend / "package.json").write_text(
        '{"scripts":{"dev":"vite"},"devDependencies":{"vite":"^5.1.4"}}',
        encoding="utf-8",
    )
    (frontend / "tsconfig.json").write_text(
        '{"compilerOptions":{"strict":false},"include":["src"]}',
        encoding="utf-8",
    )
    task = CodegenTask(
        user_id="user", access_token="", project_id="project", project_name="Demo",
        spec_id=None, spec_name=None, level="full", retention="keep", sync_github=False,
        stack="fastapi-react", prompt="", provider="", model="", api_keys={},
        repo_name=None, branch="main", workspace_dir=tmp_path,
    )
    write_base_scaffold(tmp_path, task)
    package = json.loads((frontend / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["test"].startswith("vitest")
    assert "vitest" in package["devDependencies"]
    tsconfig = json.loads((frontend / "tsconfig.json").read_text(encoding="utf-8"))
    assert tsconfig["compilerOptions"]["strict"] is True

def test_technical_contract_allows_extra_critical_tests():
    contract = ArchitectureContract.for_spec("Catálogo", "spec-1")
    value, issues = validate(
        '{"module":"catalogo","requirements":['
        '{"id":"REQ-01","business_goal":"Alta","api_contracts":["POST /libros"],'
        '"required_tests":["test_alta_positivo","test_alta_negativo","test_alta_sin_auth"]},'
        '{"id":"REQ-02","business_goal":"Baja","data_rules":["baja"],'
        '"required_tests":["test_baja_positivo","test_baja_negativo"]}]}',
        REQUIREMENTS,
        contract,
    )
    assert value is not None
    assert not issues
