from unittest.mock import MagicMock, patch

from app.modules.agents.prompts.tasks_prompts import build_tasks_prompt_messages
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenService
from app.modules.codegen.templates import build_prompt


def test_build_tasks_prompt_messages_headless():
    spec_info = {"id": "spec-123", "name": "Catálogo de Productos", "description": "Gestión de artículos"}
    overview = "# Visión\nGestión de inventario para bodegas."
    requirements = "# Requisitos\n- REQ-01: Cuando el usuario ingrese código, el sistema debe registrar el producto."

    messages = build_tasks_prompt_messages(
        spec_info=spec_info,
        overview_text=overview,
        requirements_text=requirements,
        steering_text="FastAPI + React",
    )

    assert len(messages) == 2
    system_msg = messages[0].content
    human_msg = messages[1].content

    # System prompt checks
    assert "Principal Software Architect" in system_msg
    assert "Phase 1: Base Infrastructure, Configuration, and Data Models" in system_msg
    assert "Phase 2: Business Logic, Schemas, and API Endpoints" in system_msg
    assert "Phase 3: User Interface and Frontend Components" in system_msg
    assert "Phase 4: Integration, Verification, and Automated Tests" in system_msg
    assert "DOMAIN FLEXIBILITY" in system_msg

    # Human prompt checks
    assert "Catálogo de Productos" in human_msg
    assert "REQ-01" in human_msg
    assert "FORMATO EARS" in human_msg
    assert "[Satisface REQ-XX]" in human_msg


def test_ensure_headless_tasks_generates_when_missing():
    service = CodegenService()
    project_id = "proj-456"
    spec_id = "spec-789"
    documents = {
        "project": {"steering": "FastAPI React"},
        "specs": {
            spec_id: {
                "overview": "Visión general",
                "requirements": "- REQ-01: El sistema debe validar código único.",
            }
        },
    }
    api_keys = {"openai": "sk-mock-key"}

    mock_llm_response = MagicMock()
    mock_llm_response.content = (
        "```markdown\n"
        "# Plan de Tareas: Catálogo\n"
        "### TASK-01.1: Crear modelo Product\n"
        "- **Requisito Satisfecho:** REQ-01\n"
        "- **Archivo:** src/backend/backend/cat_logo/models.py\n"
        "- **Capa:** models\n"
        "- **Descripción:** Crear el modelo Product.\n"
        "- **Criterio de Aceptación:** El modelo importa y crea la tabla.\n"
        "- **Dependencias:** Ninguna\n"
        "```"
    )

    with patch("app.modules.agents.common.model_factory.get_chat_model") as mock_get_model, \
         patch("app.modules.agents.tools._save_document") as mock_save_doc:
        mock_chat_instance = MagicMock()
        mock_chat_instance.invoke.return_value = mock_llm_response
        mock_get_model.return_value = mock_chat_instance

        service._ensure_headless_tasks(
            project_id=project_id,
            user_id="user-456",
            spec_id=spec_id,
            spec_name="Catálogo",
            spec_description="Catálogo",
            spec_dependencies=[],
            documents=documents,
            provider="openai",
            model="gpt-4o",
            api_keys=api_keys,
            specs=[{"id": spec_id, "name": "Catálogo", "dependencies": []}],
            implemented_spec_ids=set(),
        )

        mock_get_model.assert_called_once_with("openai", "gpt-4o", "sk-mock-key", temperature=0.0)
        mock_chat_instance.invoke.assert_called_once()
        mock_save_doc.assert_called_once_with(project_id, "tasks", mock_llm_response.content.replace("```markdown\n", "").replace("\n```", "").strip(), spec_id)
        assert "tasks" in documents["specs"][spec_id]
        assert "TASK-01.1" in documents["specs"][spec_id]["tasks"]
        assert documents["specs"][spec_id]["tasks_json"][0]["task_id"].startswith("TASK-01.1")


def test_ensure_headless_tasks_noop_if_already_exists():
    service = CodegenService()
    spec_id = "spec-existing"
    existing_tasks = (
        "# Plan de Tareas\n"
        "### TASK-01: Ya existente\n"
        "- **Requisito Satisfecho:** REQ-01\n"
        "- **Archivo:** src/backend/backend/m_dulo/models.py\n"
        "- **Capa:** models\n"
        "- **Descripción:** Modelo existente.\n"
        "- **Criterio de Aceptación:** El modelo existe y compila.\n"
        "- **Dependencias:** Ninguna\n"
    )
    documents = {
        "project": {},
        "specs": {
            spec_id: {
                "overview": "Visión",
                "requirements": "Requisitos",
                "tasks": existing_tasks,
            }
        },
    }

    with patch("app.modules.agents.common.model_factory.get_chat_model") as mock_get_model:
        service._ensure_headless_tasks(
            project_id="proj-1",
            user_id="user-1",
            spec_id=spec_id,
            spec_name="Módulo",
            spec_description="Módulo",
            spec_dependencies=[],
            documents=documents,
            provider="openai",
            model="gpt-4o",
            api_keys={"openai": "key"},
            specs=[{"id": spec_id, "name": "Módulo", "dependencies": []}],
            implemented_spec_ids=set(),
        )
        mock_get_model.assert_not_called()


def test_build_prompt_includes_tasks_rule_when_tasks_present(tmp_path):
    task = CodegenTask(
        user_id="user-1",
        access_token="tok",
        project_id="proj-1",
        project_name="Test Project",
        spec_id="spec-auth",
        spec_name="Autenticación",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="anthropic",
        model="claude-3-5-sonnet",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
        documents={
            "project": {},
            "specs": {
                "spec-auth": {
                    "overview": "Overview de auth",
                    "requirements": "Requisitos de auth",
                    "tasks": "# Plan de Tareas\n### TASK-01: Crear User",
                }
            },
        },
        specs=[{"id": "spec-auth", "name": "Autenticación", "dependencies": []}],
    )

    prompt = build_prompt(task)
    assert "PLAN DE TAREAS PRESCRIPTIVO Y SECUENCIAL (specs/spec-auth/tasks.md)" in prompt
    assert "FLEXIBILIDAD ESTRUCTURAL" in prompt
    assert "Fase 1" in prompt
    assert "EJECUCIÓN ESTRICTA DEL PLAN DE TAREAS" in prompt
    assert "No requieres listas de tareas externas" not in prompt


def test_invalid_existing_tasks_are_regenerated_with_canonical_contract():
    service = CodegenService()
    spec_id = "spec-invalid"
    documents = {
        "project": {},
        "specs": {
            spec_id: {
                "overview": "Visión",
                "requirements": "### Requisito 1: Alta",
                "tasks": (
                    "# Plan anterior\n"
                    "### TASK-01: Viejo\n"
                    "- **Requisito Satisfecho:** REQ-01\n"
                    "- **Archivo:** src/backend/custom/libro.py\n"
                    "- **Criterio de Aceptación:** existe\n"
                ),
            }
        },
    }
    response = MagicMock()
    response.content = (
        "# Plan de Tareas: Módulo\n"
        "### TASK-01: Modelo\n"
        "- **Requisito Satisfecho:** REQ-01\n"
        "- **Archivo:** src/backend/backend/modulo/models.py\n"
        "- **Criterio de Aceptación:** pytest pasa\n"
    )

    with (
        patch("app.modules.agents.common.model_factory.get_chat_model") as get_model,
        patch("app.modules.agents.tools._save_document") as save_document,
    ):
        chat = MagicMock()
        chat.invoke.return_value = response
        get_model.return_value = chat
        service._ensure_headless_tasks(
            project_id="proj-invalid",
            user_id="user-invalid",
            spec_id=spec_id,
            spec_name="Modulo",
            spec_description="Módulo",
            spec_dependencies=[],
            documents=documents,
            provider="openai",
            model="gpt-4o",
            api_keys={"openai": "key"},
            specs=[{"id": spec_id, "name": "Modulo", "dependencies": []}],
            implemented_spec_ids=set(),
        )

    chat.invoke.assert_called_once()
    save_document.assert_called_once()
    assert "src/backend/backend/modulo/models.py" in documents["specs"][spec_id]["tasks"]
    assert "src/backend/custom/libro.py" not in documents["specs"][spec_id]["tasks"]
