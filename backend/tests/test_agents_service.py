"""Unit tests for AgentsService orchestration, registries, and reviewer fallback."""
from __future__ import annotations

import threading
from unittest.mock import patch

from app.modules.agents.chat.chat_runners import (
    run_design_chat_agent,
    run_discovery_chat_agent,
    run_overview_chat_agent,
    run_requirements_chat_agent,
)
from app.modules.agents.runners.discovery_runner import run_discovery_agent
from app.modules.agents.runners.requirements_runner import run_requirements_agent
from app.modules.agents.service import AgentsService


def test_resolve_phase_and_chat_runners_from_registries():
    runner, slot_key = AgentsService.resolve_phase_runner("requirements")
    assert runner is run_requirements_agent
    assert slot_key == "requirements.creator"

    fallback_runner, fallback_slot = AgentsService.resolve_phase_runner("brief")
    assert fallback_runner is run_discovery_agent
    assert fallback_slot == "discovery.creator"

    req_chat, req_accepts_spec = AgentsService.resolve_chat_runner("requirements")
    assert req_chat is run_requirements_chat_agent
    assert req_accepts_spec is True

    ov_chat, ov_accepts_spec = AgentsService.resolve_chat_runner("overview")
    assert ov_chat is run_overview_chat_agent
    assert ov_accepts_spec is True

    des_chat, des_accepts_spec = AgentsService.resolve_chat_runner("design")
    assert des_chat is run_design_chat_agent
    assert des_accepts_spec is True

    disc_chat, disc_accepts_spec = AgentsService.resolve_chat_runner("brief")
    assert disc_chat is run_discovery_chat_agent
    assert disc_accepts_spec is False


def test_prepare_and_build_execution_context_reviewer_fallback_and_override():
    keys = {"openai": "sk-openai", "deepseek": "sk-deepseek"}
    configs = {
        "requirements.creator": {"provider": "openai", "model": "gpt-4o-mini"},
        "requirements.reviewer": {"provider": "deepseek", "model": "deepseek-chat"},
        "overview.creator": {"provider": "openai", "model": "gpt-4o-mini"},
        "overview.reviewer": {"provider": "", "model": ""},
    }
    with (
        patch("app.modules.agents.service.ApiKeysService.get_keys", return_value=keys),
        patch("app.modules.agents.service.AgentConfigService.get_or_default", return_value=configs),
    ):
        prepared_req = AgentsService.prepare_phase_generation(
            project_id="proj-1",
            user_id="user-1",
            doc_key="requirements",
            requested_provider=None,
            requested_model=None,
            project_language="en",
        )
        ctx_req = AgentsService.build_execution_context(
            prepared=prepared_req,
            project_id="proj-1",
            user_id="user-1",
            access_token="tok",
            spec_id="spec-1",
            evaluation_listener=None,
            status_listener=None,
            cancelled=threading.Event(),
        )
        assert ctx_req.provider == "openai"
        assert ctx_req.reviewer_provider == "deepseek"
        assert ctx_req.reviewer_model == "deepseek-chat"
        assert ctx_req.reviewer_api_key == "sk-deepseek"
        assert ctx_req.content_language == "en"

        prepared_ov = AgentsService.prepare_phase_generation(
            project_id="proj-1",
            user_id="user-1",
            doc_key="overview",
            requested_provider=None,
            requested_model=None,
            project_language="en",
        )
        ctx_ov = AgentsService.build_execution_context(
            prepared=prepared_ov,
            project_id="proj-1",
            user_id="user-1",
            access_token="tok",
            spec_id="spec-1",
            evaluation_listener=None,
            status_listener=None,
            cancelled=threading.Event(),
        )
        assert ctx_ov.reviewer_provider == "openai"
        assert ctx_ov.reviewer_model == "gpt-4o-mini"
        assert ctx_ov.reviewer_api_key == "sk-openai"


def test_execute_sync_chat_passes_spec_id_only_when_supported():
    captured_calls: list[dict] = []

    def _fake_chat_runner(**kwargs):
        captured_calls.append(kwargs)
        return {
            "reply_text": "Actualizado",
            "has_proposal": True,
            "proposal": {"summary": "Resumen", "proposed_content": "# Nuevo", "changes": []},
        }

    with (
        patch("app.modules.agents.service.ApiKeysService.get_keys", return_value={"openai": "sk-oai"}),
        patch("app.modules.agents.service.AgentConfigService.get_or_default", return_value={}),
        patch("app.modules.agents.service.save_chat_message_to_db", return_value={"id": "msg-42"}),
        patch.dict(
            AgentsService.CHAT_RUNNERS,
            {
                "requirements": (_fake_chat_runner, True),
                "roadmap": (_fake_chat_runner, False),
            },
        ),
    ):
        req_result = AgentsService.execute_sync_chat(
            project_id="proj-1",
            user_id="user-1",
            phase_or_document_key="requirements",
            message="Ajusta REQ-01",
            spec_id="spec-9",
        )
        roadmap_result = AgentsService.execute_sync_chat(
            project_id="proj-1",
            user_id="user-1",
            phase_or_document_key="roadmap",
            message="Ajusta hito",
            spec_id="spec-9",
        )

    assert captured_calls[0]["spec_id"] == "spec-9"
    assert "spec_id" not in captured_calls[1]
    assert req_result["proposal"]["id"] == "msg-42"
    assert req_result["proposal"]["message_id"] == "msg-42"
    assert req_result["proposal"]["status"] == "pending"
    assert roadmap_result["proposal"]["id"] == "msg-42"
