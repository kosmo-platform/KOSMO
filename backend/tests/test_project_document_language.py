"""Language boundaries with fake providers. No API keys or external LLM calls."""

import asyncio
import json
from unittest.mock import MagicMock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage
from pydantic import ValidationError

from app.modules.agents.common.document_language import (
    DocumentLanguageModel,
    document_messages,
    project_document_model,
)
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.phase_graph import (
    RubricReviewResult,
    execute_phase_creator_reviewer_graph,
)
from app.modules.agents.prompts.discovery_prompts import build_discovery_prompt_messages
from app.modules.agents.prompts.overview_prompts import build_overview_prompt_messages
from app.modules.agents.prompts.requirements_prompts import build_requirements_prompt_messages
from app.modules.agents.prompts.roadmap_prompts import build_roadmap_prompt_messages
from app.modules.agents.prompts.specs_prompts import build_specs_prompt_messages
from app.modules.projects.schemas import ProjectCreateRequest, ProjectUpdateRequest
from app.modules.quality_gates.utils import (
    clean_integrated_document,
    get_canonical_integration_prompt,
)


@pytest.mark.parametrize("language,name", [("en", "English"), ("es", "Spanish")])
def test_every_active_phase_obeys_project_setting_and_preserves_source(language, name):
    source = "# Gestión de productos\nREQ-001: usar `product_id` y https://example.test/api."
    info = {"name": "Gestión de productos", "description": source, "dependencies": "Catálogo"}
    builders = [
        lambda: build_discovery_prompt_messages(info, content_language=language),
        lambda: build_roadmap_prompt_messages(source, content_language=language),
        lambda: build_specs_prompt_messages(source, content_language=language),
        lambda: build_overview_prompt_messages(info, source, content_language=language),
        lambda: build_requirements_prompt_messages(info, source, "", content_language=language),
    ]
    for build in builders:
        messages = build()
        assert f"PROJECT DOCUMENT LANGUAGE: {name} ({language})" in messages[0].content
        assert source in messages[1].content
        assert "MUST be written in Spanish" not in messages[0].content

    requirements = builders[-1]()[1].content
    assert ("# Requirements:" if language == "en" else "# Requisitos:") in requirements
    roadmap = builders[1]()[0].content
    assert ("System Functional Areas" if language == "en" else "Áreas Funcionales") in roadmap


def test_legacy_template_language_does_not_override_project_and_no_policy_accumulation():
    messages = [
        SystemMessage(content="Resumen de 1 frase en español. ## Criterios de Aceptación"),
        HumanMessage(content="No traduzcas `name`, REQ-001 ni /api/products"),
    ]
    once = document_messages(messages, "en")
    twice = document_messages(once, "en")
    assert once == twice
    assert "en español" not in once[0].content
    assert "Acceptance Criteria" in once[0].content
    assert messages[1] is once[1]


def test_localizing_heading_instructions_cannot_rename_the_actual_spec():
    name = "Requisitos y Dependencias"
    messages = build_requirements_prompt_messages(
        {"name": name}, "# Overview", "", content_language="en"
    )
    assert f"'# Requirements: {name}'" in messages[1].content
    assert "'# Requirements: Requirements y Dependencies'" not in messages[1].content


@pytest.mark.parametrize("provider", ["openai", "anthropic", "google", "deepseek"])
def test_binding_never_mutates_cached_provider_model(provider):
    raw = MagicMock(name=provider)
    raw.invoke.return_value = AIMessage(content="Generated document")
    english = project_document_model(raw, "project-a", "requirements", language="en")
    spanish = project_document_model(raw, "project-b", "requirements", language="es")
    english.invoke([HumanMessage(content="Responde en español")], config={"callbacks": []})
    spanish.invoke([HumanMessage(content="Answer in English")])
    assert "English (en)" in raw.invoke.call_args_list[0].args[0][0].content
    assert "Spanish (es)" in raw.invoke.call_args_list[1].args[0][0].content
    assert raw.invoke.call_args_list[0].kwargs == {"config": {"callbacks": []}}
    assert english.raw_model is raw is spanish.raw_model


@pytest.mark.parametrize("phase", ["code", "design", "tasks", "design_files"])
def test_excluded_phases_do_not_get_language_binding_or_database_reads(phase, monkeypatch):
    monkeypatch.setattr(
        "app.modules.agents.common.document_language.get_project_language",
        lambda _: pytest.fail("Excluded phase must not resolve language"),
    )
    raw = object()
    assert project_document_model(raw, "project", phase) is raw


def test_project_language_is_loaded_once_and_reused_in_cascade(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.modules.agents.common.document_language.get_project_language",
        lambda pid: calls.append(pid) or "en",
    )
    source = project_document_model(MagicMock(), "project-a", "brief")
    target = project_document_model(source, "project-a", "roadmap")
    assert target.content_language == "en"
    assert calls == ["project-a"]
    assert target.raw_model is source.raw_model


def test_streaming_and_structured_output_keep_policy_and_original_chunks():
    class Provider:
        def __init__(self):
            self.received = []

        async def astream(self, messages, **kwargs):
            self.received.append(messages)
            yield AIMessageChunk(content="Hello")
            yield AIMessageChunk(content=" world")

        def with_structured_output(self, schema):
            assert schema is dict
            return self

        def invoke(self, messages):
            self.received.append(messages)
            return {"name": "Unchanged JSON key"}

    provider = Provider()
    bound = DocumentLanguageModel(provider, "en")

    async def collect():
        return [chunk.content async for chunk in bound.astream([HumanMessage(content="Hola")])]

    assert asyncio.run(collect()) == ["Hello", " world"]
    assert bound.with_structured_output(dict).invoke([HumanMessage(content="Audita")]) == {
        "name": "Unchanged JSON key"
    }
    assert all("English (en)" in messages[0].content for messages in provider.received)


def test_creator_continuation_and_reviewer_use_same_language(monkeypatch):
    monkeypatch.setattr(
        "app.modules.agents.common.phase_graph.create_phase_token_tracker",
        lambda *args, **kwargs: MagicMock(),
    )
    creator = MagicMock()
    creator.invoke.side_effect = [
        AIMessage(
            content="# Requirements: Inventory\n\n### Requirement 1: Register",
            response_metadata={"finish_reason": "length"},
        ),
        AIMessage(
            content="products with a unique identifier and report duplicates.",
            response_metadata={"finish_reason": "stop"},
        ),
    ]
    reviewer = MagicMock()
    reviewer.with_structured_output.return_value.invoke.return_value = RubricReviewResult(
        status="satisfied", score=100, explanation="Complete"
    )
    context = PhaseExecutionContext(
        "project", "user", "token", "key", "openai", "model", content_language="en"
    )
    result = execute_phase_creator_reviewer_graph(
        context,
        "requirements",
        [HumanMessage(content="Genera los requisitos")],
        creator_model=creator,
        reviewer_model=reviewer,
    )
    assert "unique identifier" in result["content"]
    assert len(creator.invoke.call_args_list) == 2
    for call in creator.invoke.call_args_list:
        assert "English (en)" in call.args[0][0].content
    assert (
        "English (en)"
        in reviewer.with_structured_output.return_value.invoke.call_args.args[0][0].content
    )


def test_chat_uses_project_language_not_user_message(monkeypatch):
    from app.modules.agents.chat import chat_runners as chat

    raw = MagicMock()
    raw.invoke.return_value = AIMessage(
        content=json.dumps({"reply_text": "What would you like to refine?", "has_proposal": False})
    )
    monkeypatch.setattr(chat, "_resolve_model", lambda *args: raw)
    monkeypatch.setattr(
        chat,
        "_read_project_info_from_db",
        lambda *args: {"name": "Inventario", "content_language": "en"},
    )
    monkeypatch.setattr(
        chat,
        "_read_brief_from_db",
        lambda *args: "# Inventario\n## Resumen Ejecutivo\nControl de productos",
    )
    monkeypatch.setattr(chat, "_get_conversation_history_messages", lambda *args, **kwargs: [])
    monkeypatch.setattr(chat, "_log_chat_token_usage", lambda *args: None)
    result = chat.run_discovery_chat_agent(
        "p", "u", "token", "key", "openai", "model", "Quiero ajustar el alcance"
    )
    assert result["has_proposal"] is False
    messages = raw.invoke.call_args.args[0]
    assert "English (en)" in messages[0].content
    assert "Quiero ajustar el alcance" in messages[-1].content


def test_english_requirements_recovery_preserves_trailing_requirements():
    original = "# Requirements: Products\n### Requirement 1: Create\nDetails.\n### Requirement 2: Search\nSearch by code."
    partial = "# Requirements: Products\n### Requirement 1: Create\nUpdated details."
    cleaned = clean_integrated_document(partial, "requirements", original)
    assert "### Requirement 2: Search\nSearch by code." in cleaned
    assert cleaned.count("### Requirement 1") == 1


def test_quality_editor_uses_business_roadmap_contract_in_either_language():
    prompt = get_canonical_integration_prompt("clarify", "roadmap")
    english = document_messages([SystemMessage(content=prompt)], "en")[0].content
    assert "System Functional Areas (Specs)" in english
    assert "Implementation Milestones" in english
    assert "core_foundation" not in english
    assert "Visión General de la Solución" in prompt


def test_api_rejects_unknown_languages_and_retains_legacy_default():
    assert ProjectCreateRequest(name="Inventory").content_language == "es"
    assert ProjectCreateRequest(name="Inventory", content_language="en").content_language == "en"
    for language in ("de", "ru", "en-US", "", 1):
        with pytest.raises(ValidationError):
            ProjectCreateRequest(name="Inventory", content_language=language)
        with pytest.raises(ValidationError):
            ProjectUpdateRequest(content_language=language)
