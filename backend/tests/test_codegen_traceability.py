from pathlib import Path

from app.modules.codegen.traceability import build_traceability


def _technical():
    return {
        "spec_id": "spec-1",
        "requirements": [
            {
                "id": "REQ-01",
                "required_tests": ["test_req_01_alta", "test_req_01_rechazo"],
            }
        ],
    }


def _tasks():
    return (
        "# Plan de Tareas\n"
        "### TASK-01: Crear rutas\n"
        "- **Requisito Satisfecho:** REQ-01\n"
        "- **Archivo:** src/backend/backend/catalogo/routes.py\n"
        "- **Capa:** routes\n"
        "- **Descripción:** Crear rutas.\n"
        "- **Criterio de Aceptación:** Las rutas responden.\n"
        "- **Dependencias:** Ninguna\n"
    )


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "src/backend/backend/catalogo").mkdir(parents=True)
    (tmp_path / "src/backend/backend/catalogo/routes.py").write_text(
        "def router():\n    return None\n", encoding="utf-8"
    )
    (tmp_path / "src/backend/tests").mkdir(parents=True)
    (tmp_path / "src/backend/tests/test_contract.py").write_text(
        "def test_req_01_alta():\n    resultado = 2\n    assert resultado == 2\n\n"
        "def test_req_01_rechazo():\n    resultado = 0\n    assert resultado == 0\n",
        encoding="utf-8",
    )
    return tmp_path


def test_traceability_maps_requirements_tasks_tests_and_files(tmp_path):
    workspace = _workspace(tmp_path)
    report = build_traceability(workspace, _technical(), _tasks())
    assert report.issues == []
    assert report.requirements["REQ-01"].tasks == ["TASK-01: Crear rutas"]
    assert report.requirements["REQ-01"].tests == ["test_req_01_alta", "test_req_01_rechazo"]
    assert report.tasks["TASK-01: Crear rutas"]["files"] == [
        "src/backend/backend/catalogo/routes.py"
    ]
    assert all(entry["found"] and entry["assertive"] for entry in report.tests.values())


def test_traceability_rejects_missing_test_file(tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "src/backend/tests/test_contract.py").unlink()
    report = build_traceability(workspace, _technical(), _tasks())
    assert any("test_req_01_alta: test requerido no encontrado" in issue for issue in report.issues)


def test_traceability_rejects_empty_tests(tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "src/backend/tests/test_contract.py").write_text(
        "def test_req_01_alta():\n    pass\n\n"
        "def test_req_01_rechazo():\n    pass\n",
        encoding="utf-8",
    )
    report = build_traceability(workspace, _technical(), _tasks())
    assert any("no contiene una assertion verificable" in issue for issue in report.issues)


def test_traceability_rejects_requirement_without_task_or_test(tmp_path):
    technical = _technical()
    technical["requirements"].append({"id": "REQ-02", "required_tests": []})
    report = build_traceability(_workspace(tmp_path), technical, _tasks())
    assert "REQ-02: sin tarea asociada" in report.issues
    assert "REQ-02: no declara tests ejecutables test_..." in report.issues


def test_traceability_can_defer_artifact_checks_until_codegen(tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "src/backend/backend/catalogo/routes.py").unlink()
    report = build_traceability(workspace, _technical(), _tasks(), check_artifacts=False)
    assert report.issues == []


def test_traceability_rejects_tautological_tests(tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "src/backend/tests/test_contract.py").write_text(
        "def test_req_01_alta():\n    assert True\n\n"
        "def test_req_01_rechazo():\n    assert True\n",
        encoding="utf-8",
    )
    report = build_traceability(workspace, _technical(), _tasks())
    assert any("assertion verificable" in issue for issue in report.issues)


def test_traceability_checks_frontend_test_bodies(tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "src/frontend/src").mkdir(parents=True)
    (workspace / "src/frontend/src/catalogo.test.tsx").write_text(
        "it('test_ui_alta', () => { expect(screen.getByText('Alta')).toBeTruthy(); });\n"
        "it('test_ui_rechazo', () => { expect(true).toBe(true); });\n",
        encoding="utf-8",
    )
    report = build_traceability(
        workspace,
        {
            "spec_id": "spec-1",
            "requirements": [
                {"id": "REQ-01", "required_tests": ["test_ui_alta", "test_ui_rechazo"]}
            ],
        },
        _tasks(),
    )
    assert any("test_ui_rechazo" in issue and "assertion" in issue for issue in report.issues)
