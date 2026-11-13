"""Contexto incremental: contratos previos y estado real del código."""

from __future__ import annotations

import json
from pathlib import Path

from app.modules.codegen.project_context import build_project_context
from app.modules.codegen.schemas import CodegenTask


def _task(workspace: Path, *, has_auth: bool = False) -> CodegenTask:
    previous_id = "spec-libros"
    current_id = "spec-prestamos"
    return CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Biblioteca",
        spec_id=current_id,
        spec_name="Préstamos",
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
        workspace_dir=workspace,
        specs=[
            {"id": previous_id, "name": "Libros", "dependencies": []},
            {"id": current_id, "name": "Préstamos", "dependencies": [previous_id]},
        ],
        implemented_spec_ids={previous_id},
        documents={
            "project": {},
            "specs": {
                previous_id: {
                    "technical_requirements": json.dumps(
                        {
                            "module": "libros",
                            "requirements": [
                                {
                                    "id": "REQ-01",
                                    "business_goal": "Registrar libros",
                                    "api_contracts": ["POST /api/libros", "GET /api/libros"],
                                    "data_rules": ["isbn único"],
                                    "security_rules": ["solo bibliotecario"],
                                    "required_tests": ["test_alta_libro"],
                                }
                            ],
                            "quality": {
                                "has_ui": True,
                                "has_api": True,
                                "has_database": True,
                                "has_auth": has_auth,
                                "e2e": {"required": True},
                            },
                            "ui": {"routes": ["/libros"]},
                        }
                    )
                }
            },
        },
    )


def test_project_context_summarizes_previous_contracts_and_real_code(tmp_path):
    backend = tmp_path / "src" / "backend" / "backend" / "libros"
    backend.mkdir(parents=True)
    (backend / "routes.py").write_text(
        "@router.get('/libros')\ndef listar(): pass\n"
        "@router.post('/libros')\ndef crear(): pass\n",
        encoding="utf-8",
    )
    (backend / "models.py").write_text(
        "class Libro(Base):\n    __tablename__ = 'libros'\n", encoding="utf-8"
    )
    frontend = tmp_path / "src" / "frontend" / "src"
    frontend.mkdir(parents=True)
    (frontend / "App.tsx").write_text('<Route path="/libros" />', encoding="utf-8")

    context = build_project_context(_task(tmp_path), tmp_path)

    assert "Libros" in context
    assert "POST /api/libros" in context
    assert "isbn único" in context
    assert "GET /libros" in context
    assert "Libro" in context
    assert "/libros" in context
    assert "Seguridad:" not in context
    assert "PRÉSTAMOS" not in context.upper()


def test_project_context_only_includes_security_when_auth_is_declared(tmp_path):
    context = build_project_context(_task(tmp_path, has_auth=True), tmp_path)
    assert "Seguridad:" in context
    assert "solo bibliotecario" in context


def test_project_context_explains_first_spec_without_previous_modules(tmp_path):
    task = _task(tmp_path)
    task.implemented_spec_ids = set()
    context = build_project_context(task, tmp_path)
    assert "primera spec" in context
    assert "No hay specs implementadas" in context
