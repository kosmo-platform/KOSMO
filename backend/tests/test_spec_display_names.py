"""Display translations are separate from canonical names and codegen identities."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.agents.common.persistence_helpers import read_specs_list
from app.modules.codegen import templates
from app.modules.codegen.service import CodegenService
from app.modules.projects import translation_service as service
from app.modules.projects.models import Document, Project, Spec, SpecDependency
from tests.test_project_translation import FakeModel

pytest_plugins = ["tests.test_project_translation"]


def test_source_labels_and_actual_renames_invalidate_only_display_translations():
    spec = Spec(name="Catálogo", localized_names={"es": "Catálogo", "en": "Catalog"})
    assert spec.display_name("en") == "Catalog"
    assert spec.display_name("fr") == "Catálogo"
    spec.remember_name("en")
    assert spec.display_name("en") == "Catalog"
    spec.name = "Existencias"
    assert spec.localized_names == {}
    spec.remember_name("es")
    assert spec.display_name("en") == "Existencias"
    assert spec.localized_names == {"es": "Existencias"}


def test_existing_english_project_translates_only_missing_names_and_preserves_codegen(
    stored_project,
    monkeypatch,
):
    pid, sid, owner = stored_project
    with get_sync_session() as session:
        session.get(Project, uuid.UUID(pid)).content_language = "en"
        for doc in session.scalars(select(Document).where(Document.project_id == uuid.UUID(pid))):
            doc.content = "# Requirements\n\nThe system provides a product catalog for users."
        spec = session.get(Spec, uuid.UUID(sid))
        spec.description = "The catalog for products."
        spec.localized_names = {"es": spec.name}
        downstream = Spec(
            project_id=uuid.UUID(pid),
            name="Movimientos",
            description="The movements for products.",
            position=1,
            localized_names={"es": "Movimientos"},
        )
        session.add(downstream)
        session.flush()
        downstream_id = downstream.id
        session.add(SpecDependency(spec_id=downstream.id, depends_on_spec_id=uuid.UUID(sid)))
    before = read_specs_list("", pid)
    with get_sync_session() as session:
        docs_before = [
            (str(d.id), d.content, d.generated)
            for d in session.scalars(select(Document).where(Document.project_id == uuid.UUID(pid)))
        ]
    calls = []

    class NamesOnly:
        async def ainvoke(self, messages, **_kwargs):
            calls.append(messages[-1].content)
            return AIMessage(
                content=messages[-1]
                .content.replace("Catálogo de Productos", "Product Catalog")
                .replace("Movimientos", "Movements")
            )

    monkeypatch.setattr(service, "translator_config", lambda *_: ("google", "fake", "fake"))
    monkeypatch.setattr(service, "get_chat_model", lambda *_a, **_k: NamesOnly())
    monkeypatch.setattr(CodegenService, "get_active_generation", lambda _: None)
    preview = service.preview(pid, owner, "en")
    assert preview["needs_translation"]
    assert {i["doc_key"] for i in preview["items"]} == {"spec_name"}
    asyncio.run(service.translate_project(pid, owner, "en", preview["version"], lambda *_: None))
    assert set(calls) == {"Catálogo de Productos", "Movimientos"}
    assert read_specs_list("", pid) == before
    with get_sync_session() as session:
        spec = session.get(Spec, uuid.UUID(sid))
        assert spec.name == "Catálogo de Productos" and spec.display_name("en") == "Product Catalog"
        assert spec.display_name("es") == "Catálogo de Productos"
        assert [
            (str(d.id), d.content, d.generated)
            for d in session.scalars(select(Document).where(Document.project_id == uuid.UUID(pid)))
        ] == docs_before
        assert session.get(SpecDependency, (downstream_id, uuid.UUID(sid))) is not None
    assert not service.preview(pid, owner, "en")["needs_translation"]
    assert all(
        item["doc_key"] != "spec_name" for item in service.preview(pid, owner, "es")["items"]
    )
    # The backend codegen contract still reads the original identity and slug.
    task = SimpleNamespace(spec_id=sid, spec_name=before[0]["name"], documents={})
    contract_before = templates._extract_module_hints(task)
    task.spec_name = read_specs_list("", pid)[0]["name"]
    assert templates._extract_module_hints(task) == contract_before


def test_display_name_cache_changes_invalidate_translation_snapshot(stored_project):
    pid, sid, owner = stored_project
    version = service.manifest(pid, owner.id)[1]
    with get_sync_session() as session:
        session.get(Spec, uuid.UUID(sid)).localized_names = {"en": "Product Catalog"}
    with pytest.raises(HTTPException) as error:
        service.apply_batch(pid, owner.id, "en", version, {f"spec-name:{sid}": "Stale name"})
    assert error.value.status_code == 409


def test_http_specs_expose_display_labels_without_changing_canonical_dependencies(stored_project):
    from fastapi import FastAPI

    from app.modules.auth.dependencies import get_current_user
    from app.modules.projects.router import router

    pid, sid, owner = stored_project
    with get_sync_session() as session:
        session.get(Project, uuid.UUID(pid)).content_language = "en"
        session.get(Spec, uuid.UUID(sid)).localized_names = {"en": "Product Catalog"}
        child = Spec(
            project_id=uuid.UUID(pid),
            name="Movimientos",
            localized_names={"en": "Movements"},
            position=1,
        )
        session.add(child)
        session.flush()
        session.add(SpecDependency(spec_id=child.id, depends_on_spec_id=uuid.UUID(sid)))
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: owner
    with TestClient(app) as client:
        response = client.get(f"/api/v1/projects/{pid}/specs")
        assert response.status_code == 200
        parent, child = response.json()
        assert (
            parent["name"] == "Catálogo de Productos"
            and parent["display_name"] == "Product Catalog"
        )
        assert child["name"] == "Movimientos" and child["display_name"] == "Movements"
        assert child["dependencies"] == ["Catálogo de Productos"]


def test_name_failure_keeps_original_names_documents_and_language(stored_project, monkeypatch):
    pid, sid, owner = stored_project
    before, version, language, _ = service.manifest(pid, owner.id)

    async def translate(_model, source, target, names, *_args, **_kwargs):
        if source == "Catálogo de Productos" and not names:
            raise ValueError("translation_empty_response")
        return source

    monkeypatch.setattr(service, "translate_markdown", translate)
    monkeypatch.setattr(service, "translator_config", lambda *_: ("google", "fake", "fake"))
    monkeypatch.setattr(service, "get_chat_model", lambda *_a, **_k: FakeModel())
    monkeypatch.setattr(CodegenService, "get_active_generation", lambda _: None)
    with pytest.raises(ValueError, match="translation_empty_response"):
        asyncio.run(service.translate_project(pid, owner, "en", version, lambda *_: None))
    assert service.manifest(pid, owner.id)[:3] == (before, version, language)
    with get_sync_session() as session:
        assert session.get(Spec, uuid.UUID(sid)).localized_names == {}


def test_localized_name_migration_roundtrip_preserves_existing_spec_identity(stored_project):
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from sqlalchemy import inspect

    from app.db.session import get_sync_engine

    pid, sid, _ = stored_project
    # Exercise this migration explicitly, even after newer migrations become head.
    config = Config()
    config.set_main_option("script_location", "alembic")
    revision = ScriptDirectory.from_config(config).get_revision("ad91eed00af6").module
    with (
        get_sync_engine().begin() as connection,
        Operations.context(MigrationContext.configure(connection)),
    ):
        revision.downgrade()
        assert "localized_names" not in {
            c["name"] for c in inspect(connection).get_columns("specs")
        }
        assert (
            connection.scalar(select(Spec.name).where(Spec.id == uuid.UUID(sid)))
            == "Catálogo de Productos"
        )
        revision.upgrade()
    with get_sync_session() as session:
        spec = session.get(Spec, uuid.UUID(sid))
        assert spec.project_id == uuid.UUID(pid)
        assert spec.name == "Catálogo de Productos" and spec.localized_names == {}


def test_incorrect_source_name_cached_as_english_is_retranslated():
    name = "Registro de Movimientos de Inventario"
    item = service.Item("spec-name:1", "Name", name, "spec_name", {"en": name})
    pending = service.pending_items([item], "en", (name,), "en")
    assert pending == [item]
    item.localized_names = {"en": "Inventory Movement Log"}
    assert service.pending_items([item], "en", (name,), "en") == []
