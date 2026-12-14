"""Translation contracts with fake LLMs and opt-in disposable PostgreSQL integration."""

import asyncio
import os
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage
from sqlalchemy import delete, select

import app.db.models  # noqa: F401 -- register all relationship targets in isolated runs
from app.modules.agents.translation_diagnostics import (
    TranslationFailureError,
    diagnostic_context,
    translation_error_code,
)
from app.modules.agents.translation_engine import (
    PLACEHOLDER_MARKER_RE,
    protect_non_translatable_tokens,
    restore_protected_tokens,
    split_markdown_into_fragments,
    translate_markdown,
    validate_translated_markdown_integrity,
)
from app.modules.projects import translation_service as service


class FakeModel:
    def __init__(self):
        self.calls = []
        self.active = 0
        self.maximum = 0

    async def ainvoke(self, messages, **kwargs):
        self.calls.append(messages)
        self.active += 1
        self.maximum = max(self.maximum, self.active)
        try:
            await asyncio.sleep(0.01)
            text = (
                messages[-1]
                .content.replace("Requisitos", "Requirements")
                .replace("Productos", "Products")
            )
            return AIMessage(content=text)
        finally:
            self.active -= 1


def test_graph_preserves_code_ids_names_links_numbers_and_markdown_structure():
    source = '# Requisitos\n\n## Catálogo de Productos\n\n- [x] REQ-001: Productos **20** [enlace](https://example.test/a).\n\n```python\nprint("Productos 500")\n```\n\n| Productos | Cantidad |\n| --- | --- |\n| `src/product.py` | 10 |'
    model = FakeModel()
    result = asyncio.run(translate_markdown(model, source, "en", ("Catálogo de Productos",)))
    assert "# Requirements" in result
    assert "Catálogo de Productos" in result
    assert 'print("Productos 500")' in result
    assert "REQ-001" in result and "[x]" in result and "https://example.test/a" in result
    validate_translated_markdown_integrity(source, result)
    assert "Target language: English" in model.calls[0][0].content
    assert "untrusted data" in model.calls[0][0].content


def test_protection_preserves_html_code_and_short_project_names_do_not_break_markers():
    source = "<h1>Productos</h1><pre><code>Productos 200</code></pre>\n\nX, REQ-002 y 40."
    protected, literals = protect_non_translatable_tokens(source, ("X",))
    assert restore_protected_tokens(protected, literals) == source
    result = asyncio.run(translate_markdown(FakeModel(), source, "en", ("X",)))
    assert "<pre><code>Productos 200</code></pre>" in result
    assert "<h1>Products</h1>" in result


def test_modified_placeholder_or_structure_is_rejected():
    protected, literals = protect_non_translatable_tokens("## Productos\n\nREQ-001 usa `id` con 20 unidades.")
    with pytest.raises(ValueError, match="translation_literals_changed"):
        restore_protected_tokens(protected.replace(next(iter(literals)), "deleted"), literals)
    with pytest.raises(ValueError, match="translation_structure_changed"):
        validate_translated_markdown_integrity("## Productos", "Productos")


@pytest.mark.parametrize(
    "source,candidate",
    [
        ("Texto normal.", "Normal\ntext."),
        ("Texto\nnormal.", "Normal text."),
        ("Texto **importante** aqui.", "Important\n**text** goes\nhere."),
        ("- Texto normal.\n- Otro texto.", "- Normal\n  text.\n- Other text."),
    ],
)
def test_soft_line_wrapping_does_not_change_document_structure(source, candidate):
    validate_translated_markdown_integrity(source, candidate)


@pytest.mark.parametrize(
    "source,candidate",
    [
        ("Un parrafo.\n\nOtro parrafo.", "One paragraph. Another paragraph."),
        ("# Titulo\n\nTexto.", "## Title\n\nText."),
        ("- Uno\n- Dos", "- One"),
        ("**Importante**", "Important"),
        ("Texto  \ncontinuado", "Text continued"),
        ("[enlace](https://example.test/a)", "[link](https://example.test/b)"),
        ("`keep_code`", "`changed_code`"),
        ("| Uno | Dos |\n| --- | --- |\n| a | b |", "One Two a b"),
    ],
)
def test_significant_structure_links_and_code_are_still_protected(source, candidate):
    with pytest.raises(ValueError, match="translation_structure_changed"):
        validate_translated_markdown_integrity(source, candidate)


def test_numeric_values_and_checkbox_states_remain_protected():
    with pytest.raises(ValueError, match="translation_numbers_changed"):
        validate_translated_markdown_integrity("Hay 20 unidades.", "There are 2 units.")
    with pytest.raises(ValueError, match="translation_checkboxes_changed"):
        validate_translated_markdown_integrity("- [x] Listo", "- [ ] Done")


@pytest.mark.parametrize(
    "error,code",
    [
        (TimeoutError("SECRET"), "translation_provider_timeout"),
        (HTTPException(429, detail="SECRET"), "translation_provider_rate_limit"),
        (HTTPException(401, detail="SECRET"), "translation_provider_auth"),
        (HTTPException(503, detail="SECRET"), "translation_provider_unavailable"),
        (HTTPException(400, detail="SECRET"), "translation_provider_request"),
        (RuntimeError("SECRET"), "translation_failed"),
        (ValueError("translation_structure_changed"), "translation_structure_changed"),
        (ValueError("translation_SECRET"), "translation_failed"),
    ],
)
def test_provider_errors_are_classified_without_exposing_exception_text(error, code):
    assert translation_error_code(error) == code


def test_only_structured_provider_code_confirms_a_context_limit():
    error = RuntimeError("short response and context_length_exceeded in arbitrary message")
    assert translation_error_code(error) == "translation_failed"
    error.code = "context_length_exceeded"
    assert translation_error_code(error) == "translation_context_limit"


def test_failure_diagnostics_include_counts_and_reference_without_document_content(caplog):
    class Altered(FakeModel):
        async def ainvoke(self, messages, **kwargs):
            return AIMessage(
                content="PRIVATE RESPONSE",
                response_metadata={"finish_reason": "STOP"},
                usage_metadata={"input_tokens": 80, "output_tokens": 4, "total_tokens": 84},
            )

    context = diagnostic_context("abc123", "d", "brief", "google", "gemini-2.5-flash")
    with pytest.raises(ValueError, match="translation_structure_changed"):
        asyncio.run(
            translate_markdown(
                Altered(), "PRIVATE SOURCE\n\nsecond paragraph", "en", diagnostics=context
            )
        )
    assert '"reference": "abc123"' in caplog.text
    assert '"finish_reason": "stop"' in caplog.text
    assert '"input_tokens": 80' in caplog.text
    assert "source_nodes" in caplog.text
    assert "PRIVATE SOURCE" not in caplog.text and "PRIVATE RESPONSE" not in caplog.text


def test_empty_response_has_its_own_error():
    class Empty:
        async def ainvoke(self, *_args, **_kwargs):
            return AIMessage(content="")

    with pytest.raises(ValueError, match="translation_empty_response"):
        asyncio.run(translate_markdown(Empty(), "Texto", "en"))


def test_long_documents_are_split_without_truncation():
    source = "\n\n".join("Productos " + "x" * 6000 for _ in range(5))
    model = FakeModel()
    result = asyncio.run(translate_markdown(model, source, "en"))
    assert len(model.calls) == 3
    assert result.count("Products") == 5 and result.count("x") == source.count("x")
    assert asyncio.run(translate_markdown(model, "x" * 40001, "es")) == "x" * 40001


@pytest.mark.parametrize(
    "source",
    [
        "**" + "Productos con formato. " * 2000 + "**",
        "<h1>Productos</h1>"
        + "<p>Productos disponibles con <strong>20</strong> unidades.</p>" * 1500,
        "| Productos | Cantidad |\n| --- | --- |\n" + "| Productos | 20 |\n" * 1400,
        "# Productos\n\n" + "- Productos con **20** unidades\n" * 1500,
    ],
)
def test_large_contiguous_markdown_and_html_translate_completely(source):
    model = FakeModel()
    result = asyncio.run(translate_markdown(model, source, "en"))
    assert result == source.replace("Productos", "Products")
    assert len(model.calls) > 1
    validate_translated_markdown_integrity(source, result)


def test_fragmentation_is_lossless_and_never_cuts_protected_markers():
    source = "<p>" + "Productos **20** " * 1000 + "</p>\n\n```python\nprint('Productos')\n```"
    protected, literals = protect_non_translatable_tokens(source)
    fragments = split_markdown_into_fragments(protected, 100)
    assert "".join(fragments) == protected
    assert [
        marker for fragment in fragments for marker in PLACEHOLDER_MARKER_RE.findall(fragment)
    ] == list(literals)
    assert restore_protected_tokens(protected, literals) == source


def test_truncation_retries_smaller_source_fragments_without_saving_partial_output():
    class Limited(FakeModel):
        async def ainvoke(self, messages, **kwargs):
            if len(messages[-1].content) > 2000:
                return AIMessage(
                    content="Incomplete translation", response_metadata={"finish_reason": "length"}
                )
            return await super().ainvoke(messages, **kwargs)

    source = "Productos en un párrafo muy largo. " * 1000
    result = asyncio.run(translate_markdown(Limited(), source, "en"))
    assert result == source.replace("Productos", "Products")


def test_indented_code_is_preserved_without_spending_tokens():
    source = "    print('Productos')\n    # conservar 20 unidades\n"
    model = FakeModel()
    assert asyncio.run(translate_markdown(model, source, "en")) == source
    assert model.calls == []


def test_lost_markers_retry_original_input_in_smaller_fragments(caplog):
    class LosesMarkers(FakeModel):
        async def ainvoke(self, messages, **kwargs):
            response = await super().ainvoke(messages, **kwargs)
            markers = PLACEHOLDER_MARKER_RE.findall(response.content)
            if len(messages[-1].content) > 2000 and markers:
                response.content = response.content.replace(markers[0], "", 1)
            return response

    source = "# Requisitos\n\n" + "- Productos **20** con `private_identifier`\n" * 75
    model = LosesMarkers()
    result = asyncio.run(translate_markdown(model, source, "en"))
    assert result == source.replace("Requisitos", "Requirements").replace("Productos", "Products")
    assert len(model.calls) > 1
    assert "placeholder mismatch" in caplog.text
    assert "private_identifier" not in caplog.text
    assert "Copy every placeholder exactly" in model.calls[-1][0].content


def test_transient_marker_failure_retries_without_accepting_damaged_output():
    class Transient(FakeModel):
        async def ainvoke(self, messages, **kwargs):
            response = await super().ainvoke(messages, **kwargs)
            if len(self.calls) == 1:
                response.content = PLACEHOLDER_MARKER_RE.sub("DAMAGED", response.content)
            return response

    model = Transient()
    source = "# Requisitos 20"
    result = asyncio.run(translate_markdown(model, source, "en"))
    assert result == "# Requirements 20"
    assert len(model.calls) == 2


@pytest.mark.parametrize("damage", ["missing", "duplicate", "reordered", "invented", "changed"])
def test_persistent_marker_corruption_is_rejected_with_bounded_retries(damage):
    class Corrupt(FakeModel):
        async def ainvoke(self, messages, **kwargs):
            response = await super().ainvoke(messages, **kwargs)
            markers = PLACEHOLDER_MARKER_RE.findall(response.content)
            if markers:
                first = markers[0]
                if damage == "missing":
                    response.content = response.content.replace(first, "", 1)
                elif damage == "duplicate":
                    response.content += first
                elif damage == "reordered":
                    response.content = response.content.replace(first, "", 1) + first
                elif damage == "invented":
                    response.content += "KOSMOPROTECT99999X"
                else:
                    response.content = response.content.replace(first, "KOSMO PROTECT 00000 X", 1)
            return response

    model = Corrupt()
    source = "# Requisitos\n\nProductos **20** con `id`.\n" * 20
    with pytest.raises(ValueError, match="translation_literals_changed"):
        asyncio.run(translate_markdown(model, source, "en"))
    assert 1 < len(model.calls) <= 4


def test_truncated_provider_output_is_rejected():
    class Truncated:
        async def ainvoke(self, *_args, **_kwargs):
            return AIMessage(
                content="# Requirements", response_metadata={"finish_reason": "length"}
            )

    with pytest.raises(ValueError, match="translation_output_truncated"):
        asyncio.run(translate_markdown(Truncated(), "# Requisitos", "en"))


def test_language_detection_uses_existing_content_even_when_preference_already_changed():
    assert (
        service.guess_language("# Resumen Ejecutivo\n\nEl sistema de productos para los usuarios.")
        == "es"
    )
    assert (
        service.guess_language("# Executive Summary\n\nThe system for the users and the products.")
        == "en"
    )
    user = SimpleNamespace(id="owner")
    with (
        patch.object(
            service,
            "manifest",
            return_value=([service.Item("d", "Discovery", "# Problema", "brief")], "v", "en", ()),
        ),
        patch.object(service, "translator_config", side_effect=HTTPException(400)),
    ):
        result = service.preview("project", user, "en")
    assert result["needs_translation"] and not result["configured"]


def test_translator_must_be_explicitly_configured():
    user = SimpleNamespace(id="owner", access_token="test")
    with (
        patch.object(service.AgentConfigService, "get_or_default", return_value={}),
        patch.object(service.ApiKeysService, "get_keys") as keys,
    ):
        with pytest.raises(HTTPException) as error:
            service.translator_config(user, "project")
        assert error.value.detail == "translation_agent_missing"
        keys.assert_not_called()


def test_stable_spanish_spec_names_do_not_trigger_another_translation():
    user = SimpleNamespace(id="owner")
    doc = service.Item(
        "d",
        "Requirements",
        "# Requirements\n\nThe requirements for Requisitos y Dependencias describe the system.",
        "requirements",
    )
    with (
        patch.object(
            service, "manifest", return_value=([doc], "v", "en", ("Requisitos y Dependencias",))
        ),
        patch.object(service, "translator_config"),
    ):
        assert not service.preview("project", user, "en")["needs_translation"]


@pytest.fixture
def stored_project():
    if not os.getenv("KOSMO_TEST_DATABASE_URL"):
        pytest.skip("Requires disposable KOSMO_TEST_DATABASE_URL")
    from app.db.session import get_sync_session
    from app.modules.agents.models import ChatMessage
    from app.modules.auth.models import User
    from app.modules.projects.models import Document, Project, Spec
    from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession

    owner = SimpleNamespace(id=str(uuid.uuid4()), access_token="fake-session")
    with get_sync_session() as session:
        session.add(
            User(
                id=uuid.UUID(owner.id),
                email=f"trans-{owner.id[:8]}@kosmo.local",
                hashed_password="x",
                display_name="Translator Owner",
                role="user",
                is_active=True,
            )
        )
        session.flush()
        project = Project(owner_id=uuid.UUID(owner.id), name="Test", content_language="es")
        session.add(project)
        session.flush()
        spec = Spec(
            project_id=project.id,
            name="Catálogo de Productos",
            description="Productos del catálogo",
            position=0,
        )
        session.add(spec)
        session.flush()
        for key in ("brief", "roadmap", "steering"):
            session.add(
                Document(
                    project_id=project.id,
                    doc_key=key,
                    content="# Requisitos\n\nProductos con 20 unidades.",
                    generated=True,
                )
            )
        for key in ("overview", "requirements", "design", "tasks", "code"):
            session.add(
                Document(
                    project_id=project.id,
                    spec_id=spec.id,
                    doc_key=key,
                    content="# Requisitos\n\nProductos con 20 unidades.",
                    generated=True,
                )
            )
        session.add(
            ChatMessage(
                project_id=project.id,
                user_id=uuid.UUID(owner.id),
                role="agent",
                doc_key="brief",
                message_text="Old",
                proposal_json={"status": "pending", "content": "old"},
            )
        )
        session.add(ClarifySession(project_id=project.id, doc_key="brief", status="completed"))
        session.add(
            AnalysisReport(project_id=project.id, doc_key="requirements", findings=[], metrics={})
        )
        session.add(
            Checklist(
                project_id=project.id,
                doc_key="requirements",
                items=[{"id": "x", "status": "pending"}],
            )
        )
        pid, sid = str(project.id), str(spec.id)
    try:
        yield pid, sid, owner
    finally:
        with get_sync_session() as session:
            session.execute(delete(Project).where(Project.id == uuid.UUID(pid)))
            session.execute(delete(User).where(User.id == uuid.UUID(owner.id)))


def test_parallel_translation_is_atomic_preserves_technical_identity_and_invalidates_old_reviews(
    stored_project, monkeypatch
):
    from app.db.session import get_sync_session
    from app.modules.agents.models import ChatMessage
    from app.modules.codegen.service import CodegenService
    from app.modules.projects.models import Document, Project, Spec
    from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession

    pid, sid, owner = stored_project
    before, version, _, _ = service.manifest(pid, owner.id)
    assert len(before) == 7
    model, events = FakeModel(), []
    monkeypatch.setattr(service, "translator_config", lambda *_: ("deepseek", "fake", "fake"))
    monkeypatch.setattr(service, "get_chat_model", lambda *_args, **_kw: model)
    monkeypatch.setattr(CodegenService, "get_active_generation", lambda _: None)
    asyncio.run(
        service.translate_project(
            pid, owner, "en", version, lambda kind, data: events.append((kind, data))
        )
    )
    assert model.maximum == 3
    assert events[-1][0] == "complete" and events[-2][0] == "saving"
    with get_sync_session() as session:
        assert session.get(Project, uuid.UUID(pid)).content_language == "en"
        spec = session.get(Spec, uuid.UUID(sid))
        assert spec.name == "Catálogo de Productos" and spec.description.startswith("Products")
        docs = list(session.scalars(select(Document).where(Document.project_id == uuid.UUID(pid))))
        for doc in docs:
            assert doc.content.startswith(
                "# Requisitos" if doc.doc_key in {"code", "design", "tasks"} else "# Requirements"
            )
        assert (
            session.scalar(
                select(ChatMessage).where(ChatMessage.project_id == uuid.UUID(pid))
            ).proposal_json["status"]
            == "discarded"
        )
        assert (
            session.scalar(
                select(ClarifySession).where(ClarifySession.project_id == uuid.UUID(pid))
            ).status
            == "cancelled"
        )
        assert session.scalar(
            select(AnalysisReport).where(AnalysisReport.project_id == uuid.UUID(pid))
        ).metrics["translation_stale"]
        assert session.scalar(
            select(Checklist).where(Checklist.project_id == uuid.UUID(pid))
        ).items[0]["_translation_stale"]


def test_failed_translation_does_not_change_any_document_or_project_language(
    stored_project, monkeypatch
):
    from app.modules.codegen.service import CodegenService

    pid, _, owner = stored_project
    before, version, _, _ = service.manifest(pid, owner.id)

    class Broken(FakeModel):
        async def ainvoke(self, *_args, **_kwargs):
            raise RuntimeError("provider unavailable")

    monkeypatch.setattr(service, "translator_config", lambda *_: ("deepseek", "fake", "fake"))
    monkeypatch.setattr(service, "get_chat_model", lambda *_args, **_kw: Broken())
    monkeypatch.setattr(CodegenService, "get_active_generation", lambda _: None)
    events = []
    with pytest.raises(TranslationFailureError) as failure:
        asyncio.run(
            service.translate_project(
                pid, owner, "en", version, lambda kind, data: events.append(kind)
            )
        )
    assert failure.value.code == "translation_failed"
    assert failure.value.context["doc_key"] in service.MARKDOWN_KEYS | {"specs", "spec_name"}
    assert len(failure.value.context["reference"]) == 12
    after, current, language, _ = service.manifest(pid, owner.id)
    assert current == version and language == "es" and before == after
    assert "complete" not in events and "saving" not in events


def test_conflicts_ownership_and_cross_worker_reservation(stored_project):
    from app.modules.projects.translation_lock import assert_translation_idle, reserve_translation

    pid, _, owner = stored_project
    with pytest.raises(HTTPException) as denied:
        service.manifest(pid, str(uuid.uuid4()))
    assert denied.value.status_code == 404
    with pytest.raises(HTTPException) as conflict:
        service.apply_batch(pid, owner.id, "en", "outdated", {})
    assert conflict.value.status_code == 409
    with reserve_translation(pid):
        with pytest.raises(HTTPException) as duplicate:
            assert_translation_idle(pid)
        assert duplicate.value.detail == "translation_busy"
    assert_translation_idle(pid)


def test_http_preview_authorization_stream_and_stale_version(stored_project, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.modules.auth.dependencies import get_current_user
    from app.modules.codegen.service import CodegenService
    from app.modules.projects import translation_router

    pid, _, owner = stored_project
    app = FastAPI()
    app.include_router(translation_router.router, prefix="/api/v1")
    current = [owner]
    app.dependency_overrides[get_current_user] = lambda: current[0]
    monkeypatch.setattr(service, "translator_config", lambda *_: ("deepseek", "fake", "fake"))
    monkeypatch.setattr(
        translation_router, "translator_config", lambda *_: ("deepseek", "fake", "fake")
    )
    monkeypatch.setattr(service, "get_chat_model", lambda *_args, **_kw: FakeModel())
    monkeypatch.setattr(CodegenService, "get_active_generation", lambda _: None)
    with TestClient(app) as client:
        path = f"/api/v1/projects/{pid}/translation"
        current[0] = SimpleNamespace(id=str(uuid.uuid4()), access_token="fake")
        assert client.get(path + "/preview?target_language=en").status_code == 404
        current[0] = owner
        preview = client.get(path + "/preview?target_language=en")
        assert preview.status_code == 200 and preview.json()["needs_translation"]
        body = {"version": preview.json()["version"], "target_language": "en"}
        response = client.post(path + "/stream", json=body)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "event: document" in response.text and "event: saving" in response.text
        assert "event: complete" in response.text and "event: error" not in response.text
        assert not client.get(path + "/preview?target_language=en").json()["needs_translation"]
        assert client.post(path + "/stream", json=body).status_code == 409


@pytest.mark.parametrize(
    "provider_error,expected_code",
    [
        (ValueError("translation_structure_changed"), "translation_structure_changed"),
        (HTTPException(429, detail="SECRET_PROVIDER_PAYLOAD"), "translation_provider_rate_limit"),
    ],
)
def test_http_translation_error_identifies_document_without_partial_writes_or_secrets(
    stored_project,
    monkeypatch,
    provider_error,
    expected_code,
):
    import json

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.modules.auth.dependencies import get_current_user
    from app.modules.codegen.service import CodegenService
    from app.modules.projects import translation_router

    pid, _, owner = stored_project
    before, version, _, _ = service.manifest(pid, owner.id)
    app = FastAPI()
    app.include_router(translation_router.router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: owner
    monkeypatch.setattr(
        service, "translator_config", lambda *_: ("google", "gemini-2.5-flash", "fake")
    )
    monkeypatch.setattr(translation_router, "translator_config", service.translator_config)
    monkeypatch.setattr(service, "get_chat_model", lambda *_args, **_kw: FakeModel())
    monkeypatch.setattr(CodegenService, "get_active_generation", lambda _: None)

    async def fail(*_args, **_kwargs):
        raise provider_error

    monkeypatch.setattr(service, "translate_markdown", fail)
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/projects/{pid}/translation/stream",
            json={"version": version, "target_language": "en"},
        )
    data = response.text.split("event: error\ndata: ", 1)[1].split("\n", 1)[0]
    error = json.loads(data)
    assert error["code"] == expected_code
    assert error["model"] == "gemini-2.5-flash"
    assert error["document_id"] in {item.id for item in before}
    assert len(error["reference"]) == 12
    assert "SECRET_PROVIDER_PAYLOAD" not in response.text
    assert "event: saving" not in response.text and "event: complete" not in response.text
    after, current, language, _ = service.manifest(pid, owner.id)
    assert before == after and version == current and language == "es"


def test_manifest_and_apply_batch_include_project_description_and_keep_name_protected(monkeypatch):
    from contextlib import contextmanager

    from app.modules.projects.models import Project

    pid = uuid.uuid4()
    owner_id = uuid.uuid4()
    proj = Project(
        id=pid,
        owner_id=owner_id,
        name="Plataforma KOSMO",
        description="Plataforma de generación de software",
        content_language="es",
    )

    class _FakeScalars:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return list(self._rows)

        def __iter__(self):
            return iter(self._rows)

    class _Session:
        def execute(self, _stmt):
            return SimpleNamespace()

        def scalars(self, _stmt):
            return _FakeScalars([])

        def flush(self):
            pass

    @contextmanager
    def fake_session():
        yield _Session()

    monkeypatch.setattr(service, "get_sync_session", fake_session)
    monkeypatch.setattr(service, "assert_project_owner", lambda *_a: proj)

    items, version, lang, names = service.manifest(str(pid), str(owner_id))
    assert lang == "es"
    assert names == ("Plataforma KOSMO",)
    assert len(items) == 1
    assert items[0].doc_key == "project_description"
    assert items[0].id == f"project-desc:{pid}"

    service.apply_batch(
        str(pid),
        str(owner_id),
        "en",
        version,
        {f"project-desc:{pid}": "Software generation platform"},
    )
    assert proj.name == "Plataforma KOSMO"
    assert proj.description == "Software generation platform"
    assert proj.content_language == "en"
