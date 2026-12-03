"""Tests for Citizen Developer Refactor (Phases, Prompts, Codegen and DAG)."""
import inspect

from app.modules.agents.prompts.roadmap_prompts import build_roadmap_prompt_messages
from app.modules.agents.prompts.templates import ROADMAP_CREATOR_TEMPLATE
from app.modules.agents.propagation import downstream_fetcher
from app.modules.agents.system_prompts import (
    DISCOVERY_CREATOR_SYSTEM,
    OVERVIEW_CREATOR_SYSTEM,
    REQUIREMENTS_CREATOR_SYSTEM,
    ROADMAP_CREATOR_SYSTEM,
    SPECS_CREATOR_SYSTEM,
)
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.templates import build_prompt


def test_system_prompts_language_and_business_domain():
    """System prompts must be in English with output directives in Spanish, without tech jargon."""
    assert "You are an expert" in ROADMAP_CREATOR_SYSTEM
    assert "You are an expert" in DISCOVERY_CREATOR_SYSTEM
    assert "You are a high-precision extraction" in SPECS_CREATOR_SYSTEM
    assert "You are a Senior Product Owner" in OVERVIEW_CREATOR_SYSTEM
    assert "You are a Principal Business Requirements Analyst" in REQUIREMENTS_CREATOR_SYSTEM

    forbidden_terms = [
        "monolito modular",
        "modular monolith",
        "vertical slicing",
        "feature_slice",
        "acoplamiento fuerte",
        "acoplamiento debil",
        "router",
        "ast",
    ]
    for term in forbidden_terms:
        body = ROADMAP_CREATOR_SYSTEM.split("## Critical Workflow")[1]
        assert term not in body.lower(), f"Forbidden term '{term}' found in Roadmap workflow"


def test_roadmap_template_business_structure():
    """Roadmap template must use business functional areas and implementation milestones."""
    assert "## 1. Visión General de la Solución" in ROADMAP_CREATOR_TEMPLATE
    assert "## 2. Áreas Funcionales del Sistema (Specs)" in ROADMAP_CREATOR_TEMPLATE
    assert "## 3. Secuencia de Hitos de Implementación" in ROADMAP_CREATOR_TEMPLATE
    assert "Área Funcional | Áreas Previas Requeridas | Justificación de Negocio" in ROADMAP_CREATOR_TEMPLATE

    assert "core_foundation" not in ROADMAP_CREATOR_TEMPLATE
    assert "feature_slice" not in ROADMAP_CREATOR_TEMPLATE
    assert "Tipo de Acoplamiento" not in ROADMAP_CREATOR_TEMPLATE


def test_build_roadmap_prompt_messages_citizen():
    """Prompt builder must inject citizen developer instructions."""
    messages = build_roadmap_prompt_messages("Brief content", "Template content")
    assert len(messages) == 2
    human_text = messages[1].content
    assert "Visión General de la Solución" in human_text
    assert "Áreas Funcionales del Sistema" in human_text
    assert "Secuencia de Hitos de Implementación" in human_text
    assert "monolito modular" not in human_text


def test_codegen_build_prompt_citizen_architecture(tmp_path):
    """Codegen build_prompt must not reference design.json or tasks.md, and inspect src/ models."""
    task = CodegenTask(
        user_id="user-1",
        access_token="",
        run_id="run-1",
        project_id="proj-1",
        project_name="Veterinaria",
        spec_id="spec-2",
        spec_name="Citas Medicas",
        level="spec",
        stack="fastapi-react",
        prompt="",
        provider="anthropic",
        model="claude-sonnet-4-5",
        api_keys={},
        repo_name=None,
        branch="main",
        retention="keep",
        sync_github=False,
        workspace_dir=tmp_path,
        documents={
            "project": {"brief": "Brief", "roadmap": "Roadmap", "steering": "Steering"},
            "specs": {
                "spec-1": {"overview": "Visión 1", "requirements": "Requisitos 1"},
                "spec-2": {"overview": "Visión 2", "requirements": "Requisitos 2"},
            },
        },
        specs=[
            {"id": "spec-1", "name": "Pacientes y Mascotas", "dependencies": []},
            {"id": "spec-2", "name": "Citas Medicas", "dependencies": ["spec-1"]},
        ],
        implemented_spec_ids=["spec-1"],
    )

    prompt = build_prompt(task)

    assert "design_files.md" not in prompt
    assert "design.json" not in prompt
    assert "tasks.md" not in prompt

    assert "src/backend/backend/pacientes_y_mascotas/" in prompt
    assert "models.py" in prompt
    assert "ForeignKeys" in prompt

    assert "src/backend/backend/citas_medicas/" in prompt
    assert "src/frontend/src/views/citas_medicas/" in prompt
    assert "apiRequest" in prompt
    assert "AUTO-PLANIFICACIÓN" in prompt


def test_downstream_fetcher_requirements_propagates_to_dependent_specs():
    """When requirements change, downstream fetcher propagates dependent specs' requirements and own design."""
    source = inspect.getsource(downstream_fetcher.fetch_downstream_generated_artifacts)
    assert 'if dk == "requirements" and source_spec_id:' in source
    assert 'source_spec_id in (s.get("dependencies") or [])' in source
    case_e = source.split('if dk == "requirements"')[1]
    assert 'docs_by_key_and_spec.get(("design", s_id))' not in case_e
    assert 'docs_by_key_and_spec.get(("design", str(source_spec_id)))' in case_e


def test_roadmap_prompt_uses_balanced_domain_partitioning():
    """Roadmap prompt and rubric must guide adaptive domain-owned specs without bloating Area 1."""
    from app.modules.agents.prompts.templates import ROADMAP_RUBRIC

    assert "between 2 and 5" not in ROADMAP_CREATOR_SYSTEM
    assert "3 to 5" in ROADMAP_CREATOR_SYSTEM
    assert "4 to 7" in ROADMAP_CREATOR_SYSTEM
    assert "Domain Ownership & Lean Foundation" in ROADMAP_CREATOR_SYSTEM
    assert "ANTI-FRAGMENTATION RULE" in ROADMAP_CREATOR_SYSTEM
    assert "granularidad equilibrada" in ROADMAP_RUBRIC
    assert "sobrecargar el Área 1" in ROADMAP_RUBRIC
