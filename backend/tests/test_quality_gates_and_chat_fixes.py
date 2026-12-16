"""Regression tests for Quality Gates (Clarify/Analyze/Checklist) and OpenAI/Anthropic Chat fixes."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

import app.db.models  # noqa: F401
from app.modules.agents.chat import chat_helpers, chat_runners
from app.modules.agents.router import ChatRequest, project_phase_chat
from app.modules.quality_gates import analyze_service, checklist_service, clarify_service
from app.modules.quality_gates.context_builder import QualityGatesContext
from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalars(self):
        return _FakeScalars(self._rows)


class _InMemoryQGStore:
    def __init__(self):
        self.clarify_sessions: list[ClarifySession] = []
        self.analysis_reports: list[AnalysisReport] = []
        self.checklists: list[Checklist] = []
        self.documents: list[SimpleNamespace] = []

    def _bucket_for_stmt(self, stmt):
        col_desc = stmt.column_descriptions[0] if stmt.column_descriptions else {}
        entity = col_desc.get("entity")
        col_name = col_desc.get("name")
        if entity is ClarifySession:
            if col_name == "history":
                return [s.history for s in self.clarify_sessions]
            return list(self.clarify_sessions)
        if entity is AnalysisReport:
            if col_name == "findings":
                return [r.findings for r in self.analysis_reports]
            return list(self.analysis_reports)
        if entity is Checklist:
            return list(self.checklists)
        if "documents" in str(stmt):
            return list(self.documents)
        return []

    @contextmanager
    def session(self):
        store = self

        class _Session:
            def get(self, model_cls, obj_id):
                pool = (
                    store.clarify_sessions
                    if model_cls is ClarifySession
                    else store.analysis_reports
                    if model_cls is AnalysisReport
                    else store.checklists
                )
                return next((r for r in pool if str(r.id) == str(obj_id)), None)

            def add(self, obj):
                now = datetime.now(UTC)
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                if getattr(obj, "created_at", None) is None:
                    obj.created_at = now
                if getattr(obj, "updated_at", None) is None:
                    obj.updated_at = now
                if isinstance(obj, ClarifySession):
                    store.clarify_sessions.append(obj)
                elif isinstance(obj, AnalysisReport):
                    store.analysis_reports.append(obj)
                elif isinstance(obj, Checklist):
                    store.checklists.append(obj)
                else:
                    store.documents.append(obj)

            def flush(self):
                pass

            def refresh(self, _obj):
                pass

            def scalar(self, stmt):
                rows = store._bucket_for_stmt(stmt)
                return rows[0] if rows else None

            def execute(self, stmt):
                return _FakeResult(store._bucket_for_stmt(stmt))

        yield _Session()


def _make_fake_model(response_content):
    class _FakeLLM:
        def __init__(self):
            self.last_messages = None

        def invoke(self, messages, **_kwargs):
            self.last_messages = messages
            return AIMessage(content=response_content)

    return _FakeLLM()


def test_clarify_ignores_thinking_blocks_and_fails_cleanly_on_invalid_json(monkeypatch):
    store = _InMemoryQGStore()
    monkeypatch.setattr(clarify_service, "get_sync_session", store.session)
    monkeypatch.setattr(clarify_service, "_log_chat_token_usage", lambda *a, **kw: None)
    monkeypatch.setattr(
        clarify_service, "project_document_model", lambda model, *_a, **_kw: model
    )
    monkeypatch.setattr(
        clarify_service,
        "build_quality_gates_context",
        lambda pid, dk, sid: QualityGatesContext(
            project_id=pid, doc_key=dk, spec_id=sid, discovery="# Brief\nSistema de citas."
        ),
    )

    valid_payload = json.dumps(
        {
            "coverage_map": {"scope": "ambiguous"},
            "questions": [
                {
                    "question_id": "CLAR-001",
                    "category": "Seguridad",
                    "question": "¿Qué roles pueden cancelar citas?",
                    "why_it_matters": "Control de acceso",
                    "options": [{"id": "A", "label": "Paciente y Admin", "description": "Ambos"}],
                    "recommended_option": "A",
                }
            ],
        }
    )
    monkeypatch.setattr(
        clarify_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model(
            [
                {"type": "thinking", "thinking": '{"question_id": "BROKEN"}'},
                {"type": "text", "text": valid_payload},
            ]
        ),
    )

    project_id = str(uuid.uuid4())
    resp = clarify_service.handle_clarify_turn("user-1", project_id, "discovery")
    assert resp.status == "active"
    assert len(resp.questions) == 1
    assert resp.questions[0].question_id == "CLAR-001"

    # Now test invalid/non-JSON output does NOT mark session completed with empty questions
    store2 = _InMemoryQGStore()
    monkeypatch.setattr(clarify_service, "get_sync_session", store2.session)
    monkeypatch.setattr(
        clarify_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model("Lo siento, no entendí el documento."),
    )
    with pytest.raises(HTTPException) as exc:
        clarify_service.handle_clarify_turn("user-1", project_id, "discovery")
    assert exc.value.status_code == 502
    assert store2.clarify_sessions[0].status == "cancelled"


def test_analyze_handles_null_metrics_thinking_blocks_and_discovery_doc_key(monkeypatch):
    store = _InMemoryQGStore()
    project_id = str(uuid.uuid4())
    store.documents.append(
        SimpleNamespace(
            id=uuid.uuid4(),
            project_id=uuid.UUID(project_id),
            spec_id=None,
            doc_key="brief",
            content="# Brief\nDocumento de negocio inicial muy completo para el sistema.",
            generated=True,
            updated_at=datetime.now(UTC),
        )
    )

    monkeypatch.setattr(analyze_service, "get_sync_session", store.session)
    monkeypatch.setattr(analyze_service, "_log_chat_token_usage", lambda *a, **kw: None)
    monkeypatch.setattr(
        analyze_service, "project_document_model", lambda model, *_a, **_kw: model
    )
    monkeypatch.setattr(
        analyze_service,
        "build_quality_gates_context",
        lambda pid, dk, sid: QualityGatesContext(
            project_id=pid,
            doc_key=dk,
            spec_id=sid,
            discovery="# Brief\nContenido base.",
            tasks="- [ ] T-001 Setup\n- [x] T-002 Auth\n",
        ),
    )

    # First verify invalid JSON raises 502 instead of AttributeError
    monkeypatch.setattr(
        analyze_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model("Texto libre sin JSON"),
    )
    with pytest.raises(HTTPException) as exc:
        analyze_service.run_cross_artifact_analysis("user-1", project_id, "discovery")
    assert exc.value.status_code == 502

    # Next verify thinking blocks + null metrics coerce safely and discovery -> brief matches in apply
    analysis_json = json.dumps(
        {
            "findings": [
                {
                    "id": "FIND-001",
                    "category": "ambiguity",
                    "severity": "high",
                    "locations": ["Alcance"],
                    "summary": "Falta definir SLA",
                    "recommendation": "Agregar SLA < 2s",
                    "status": "open",
                }
            ],
            "coverage_map": [
                {
                    "requirement_id": "REQ-01",
                    "requirement_text": "Login",
                    "mapped_tasks": ["T-001"],
                    "mapped_designs": ["AuthController"],
                    "status": "covered",
                }
            ],
            "metrics": {
                "requirements_count": None,
                "tasks_count": None,
                "coverage_percentage": None,
                "critical_issues": 0,
                "high_issues": 1,
            },
        }
    )
    monkeypatch.setattr(
        analyze_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model(
            [
                {"type": "thinking", "thinking": '{"metrics": {}}'},
                {"type": "text", "text": analysis_json},
            ]
        ),
    )

    report = analyze_service.run_cross_artifact_analysis("user-1", project_id, "discovery")
    assert report.metrics.requirements_count == 1
    assert report.metrics.tasks_count == 2  # parsed task count, NOT string length
    assert store.analysis_reports[0].doc_key == "brief"

    # Remediate should find the report saved under 'brief' without 404
    monkeypatch.setattr(
        analyze_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model(
            "# Brief\nDocumento de negocio inicial muy completo para el sistema con SLA < 2s."
        ),
    )
    updated = analyze_service.apply_analyze_remediations(
        project_id=project_id,
        report_id=report.id,
        doc_key="discovery",
        spec_id=None,
        accepted_finding_ids=["FIND-001"],
        user_id="user-1",
    )
    assert updated.findings[0].status == "resolved"


def test_checklist_handles_thinking_blocks_and_discovery_doc_key(monkeypatch):
    store = _InMemoryQGStore()
    project_id = str(uuid.uuid4())
    store.documents.append(
        SimpleNamespace(
            id=uuid.uuid4(),
            project_id=uuid.UUID(project_id),
            spec_id=None,
            doc_key="brief",
            content="# Brief\nDocumento de negocio inicial muy completo para validar checklist.",
            generated=True,
            updated_at=datetime.now(UTC),
        )
    )
    monkeypatch.setattr(checklist_service, "get_sync_session", store.session)
    monkeypatch.setattr(checklist_service, "_log_chat_token_usage", lambda *a, **kw: None)
    monkeypatch.setattr(
        checklist_service, "project_document_model", lambda model, *_a, **_kw: model
    )
    monkeypatch.setattr(
        checklist_service,
        "build_quality_gates_context",
        lambda pid, dk, sid: QualityGatesContext(
            project_id=pid,
            doc_key=dk,
            spec_id=sid,
            discovery="# Brief\nContenido base.",
        ),
    )
    monkeypatch.setattr(
        checklist_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model(
            [
                {"type": "thinking", "thinking": "pensando..."},
                {
                    "type": "text",
                    "text": json.dumps(
                        {
                            "items": [
                                {
                                    "id": "CHK-001",
                                    "dimension": "Clarity",
                                    "question": "¿El alcance está delimitado?",
                                    "reference": "Alcance",
                                    "scenario_type": "primary",
                                }
                            ]
                        }
                    ),
                },
            ]
        ),
    )

    chk = checklist_service.generate_phase_checklist("user-1", project_id, "discovery")
    assert store.checklists[0].doc_key == "brief"
    assert len(chk.items) == 1

    monkeypatch.setattr(
        checklist_service,
        "_resolve_model",
        lambda *_a, **_kw: _make_fake_model(
            "# Brief\nDocumento actualizado con alcance delimitado explícitamente en todas las secciones."
        ),
    )
    remediated = checklist_service.apply_checklist_remediations(
        project_id=project_id,
        checklist_id=chk.id,
        doc_key="discovery",
        spec_id=None,
        failed_item_ids=["CHK-001"],
        user_id="user-1",
    )
    assert remediated.items[0].status == "satisfied"


def test_chat_normalizes_non_dict_proposal_and_dedupes_trailing_user_msg(monkeypatch):
    history = [
        HumanMessage(content="Hola"),
        AIMessage(content="Hola, ¿qué deseas ajustar?"),
        HumanMessage(content="Agrega login"),
    ]
    deduped = chat_helpers.dedupe_trailing_user_message(history, "Agrega login")
    assert len(deduped) == 2

    normalized = chat_helpers.normalize_parsed_chat_result(
        {"reply_text": "Ok", "has_proposal": True, "proposal": "bad-string"}
    )
    assert normalized == {"reply_text": "Ok", "has_proposal": False, "proposal": None}

    # Verify router project_phase_chat never crashes when runner returns non-dict proposal
    monkeypatch.setattr("app.modules.agents.service.ApiKeysService.get_keys", lambda *_a: {"openai": "sk-test"})
    monkeypatch.setattr("app.modules.agents.service.AgentConfigService.get_or_default", lambda *_a: {})
    monkeypatch.setattr("app.modules.agents.service.save_chat_message_to_db", lambda **_kw: {"id": "msg-123"})
    monkeypatch.setattr(
        "app.modules.agents.service.AgentsService.resolve_chat_runner",
        lambda _phase: (
            lambda **_kw: {"reply_text": "Listo", "has_proposal": True, "proposal": "string-not-dict"},
            False,
        ),
    )
    user = SimpleNamespace(id="u-1", access_token="tok")
    req = ChatRequest(doc_key="discovery", message="Cambia el título")
    res = project_phase_chat("proj-1", request=None, body=req, current_user=user, _project=None)
    assert res["has_proposal"] is False
    assert res["proposal"] is None


def test_stream_chat_agent_filters_thinking_chunks(monkeypatch):
    class _FakeStreamingLLM:
        async def astream(self, _messages, **_kwargs):
            yield AIMessageChunk(
                content=[
                    {"type": "thinking", "thinking": '{"reply_text": "SECRETO"}'},
                    {"type": "text", "text": '{"reply_text": "Hola", "has_proposal": false}'},
                ]
            )

    monkeypatch.setattr(chat_runners, "_resolve_model", lambda *_a, **_kw: _FakeStreamingLLM())
    monkeypatch.setattr(chat_runners, "project_document_model", lambda m, *_a, **_kw: m)
    monkeypatch.setattr(chat_runners, "_read_brief_from_db", lambda *_a: "# Brief")
    monkeypatch.setattr(chat_runners, "_read_project_info_from_db", lambda *_a: {"name": "Demo", "content_language": "es"})
    monkeypatch.setattr(chat_runners, "_get_conversation_history_messages", lambda *_a, **_kw: [])
    monkeypatch.setattr(chat_runners, "save_chat_message_to_db", lambda **_kw: {"id": "m-1"})

    async def _collect():
        events = []
        async for ev in chat_runners.stream_chat_agent(
            doc_key="brief",
            project_id="p-1",
            user_id="u-1",
            api_key="ak",
            provider="anthropic",
            model_name="claude",
            message="Hola",
        ):
            events.append(ev)
        return events

    events = asyncio.run(_collect())
    raw_texts = [e["data"]["text"] for e in events if e.get("event") == "raw_chunk"]
    assert all("SECRETO" not in t for t in raw_texts)
    complete = next(e["data"] for e in events if e.get("event") == "complete")
    assert complete["reply_text"] == "Hola"
    assert complete["has_proposal"] is False


def test_update_chat_message_proposal_status_rejects_finalized_transitions(monkeypatch):
    from app.modules.agents.chat import chat_persistence
    from app.modules.agents.router import (
        UpdateMessageStatusRequest,
        update_message_proposal_status_endpoint,
    )

    msg_id = uuid.uuid4()
    user_id = uuid.uuid4()
    project_id = uuid.uuid4()
    record = SimpleNamespace(
        id=msg_id,
        user_id=user_id,
        project_id=project_id,
        doc_key="roadmap",
        spec_id=None,
        role="agent",
        agent_name="Hoja de Ruta",
        message_text="Propuesta",
        proposal_json={"summary": "Cambios", "status": "pending"},
        created_at=datetime.now(UTC),
    )

    class _FakeSession:
        def get(self, _model, target_id):
            return record if target_id == msg_id else None

        def flush(self):
            return None

    @contextmanager
    def _fake_session_ctx():
        yield _FakeSession()

    monkeypatch.setattr(chat_persistence, "get_sync_session", _fake_session_ctx)
    monkeypatch.setattr("app.modules.agents.router.assert_project_owner", lambda *_a: None)

    current_user = SimpleNamespace(id=str(user_id))

    # pending -> applied succeeds
    res = asyncio.run(
        update_message_proposal_status_endpoint(
            message_id=str(msg_id),
            request=None,
            body=UpdateMessageStatusRequest(status="applied"),
            project_id=str(project_id),
            current_user=current_user,
        )
    )
    assert res["status"] == "success"
    assert record.proposal_json["status"] == "applied"

    # applied -> applied (idempotent retry) stays allowed
    res_same = asyncio.run(
        update_message_proposal_status_endpoint(
            message_id=str(msg_id),
            request=None,
            body=UpdateMessageStatusRequest(status="applied"),
            project_id=str(project_id),
            current_user=current_user,
        )
    )
    assert res_same["status"] == "success"

    # applied -> discarded or pending must fail with 409 Conflict
    for forbidden in ("discarded", "pending"):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(
                update_message_proposal_status_endpoint(
                    message_id=str(msg_id),
                    request=None,
                    body=UpdateMessageStatusRequest(status=forbidden),
                    project_id=str(project_id),
                    current_user=current_user,
                )
            )
        assert exc_info.value.status_code == 409
        assert record.proposal_json["status"] == "applied"

    # discarded -> applied must also fail with 409 Conflict
    record.proposal_json = {"summary": "Descartada", "status": "discarded"}
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            update_message_proposal_status_endpoint(
                message_id=str(msg_id),
                request=None,
                body=UpdateMessageStatusRequest(status="applied"),
                project_id=str(project_id),
                current_user=current_user,
            )
        )
    assert exc_info.value.status_code == 409
    assert record.proposal_json["status"] == "discarded"
