"""Pruebas unitarias para la persistencia atómica de propuestas multi-documento (apply-batch)."""

import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.db.models  # noqa: F401
from app.modules.agents.models import ChatMessage
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.projects import router as projects_routes
from app.modules.projects.models import Document, Project, Spec, SpecDependency


def _make_specs_md(names: list[str]) -> str:
    blocks = []
    for idx, name in enumerate(names, start=1):
        blocks.append(
            f"### {idx}. {name}\n"
            f"- **Descripción:** Módulo de {name}.\n"
            "- **Dependencias:** Ninguna."
        )
    return "# Especificaciones del Producto\n\n## Módulos Identificados\n\n" + "\n\n".join(blocks)


@pytest.fixture
def batch_client(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # Crear solo tablas requeridas por el flujo sin depender de tipos ARRAY de PostgreSQL
    tables = [
        User.__table__,
        Project.__table__,
        Spec.__table__,
        SpecDependency.__table__,
        Document.__table__,
        ChatMessage.__table__,
    ]
    # Adaptar ARRAY de PostgreSQL temporalmente a JSON durante toda la vida del fixture SQLite
    orig_col_type = Project.__table__.c.tags.type
    from sqlalchemy import JSON

    Project.__table__.c.tags.type = JSON()
    try:
        User.__table__.metadata.create_all(engine, tables=tables)

        user_id = uuid.uuid4()
        project_id = uuid.uuid4()
        spec1_id = uuid.uuid4()
        spec2_id = uuid.uuid4()
        msg_id = uuid.uuid4()

        with Session(engine) as s:
            s.add(User(id=user_id, email="tester@example.com", hashed_password="x", role="user", is_active=True))
            s.add(Project(id=project_id, owner_id=user_id, name="CineApp", description="Desc", tags=[]))
            s.flush()
            s.add(Spec(id=spec1_id, project_id=project_id, name="Autenticación", position=0, localized_names={"es": "Autenticación"}))
            s.add(Spec(id=spec2_id, project_id=project_id, name="Catálogo", position=1, localized_names={"es": "Catálogo"}))
            s.flush()
            s.add(Document(project_id=project_id, spec_id=None, doc_key="roadmap", content="# Roadmap original", generated=True))
            s.add(Document(project_id=project_id, spec_id=None, doc_key="specs", content=_make_specs_md(["Autenticación", "Catálogo"]), generated=True))
            s.add(Document(project_id=project_id, spec_id=spec1_id, doc_key="overview", content="# Overview Auth original", generated=True))
            s.add(Document(project_id=project_id, spec_id=spec2_id, doc_key="requirements", content="# Reqs Catálogo original", generated=True))
            s.add(
                ChatMessage(
                    id=msg_id,
                    project_id=project_id,
                    user_id=user_id,
                    doc_key="roadmap",
                    role="agent",
                    message_text="Propuesta",
                    proposal_json={"id": str(msg_id), "status": "pending"},
                    proposal_status="pending",
                )
            )
            s.commit()

        @contextmanager
        def _fake_session():
            s = Session(engine, expire_on_commit=False)
            try:
                yield s
                s.commit()
            except Exception:
                s.rollback()
                raise
            finally:
                s.close()

        monkeypatch.setattr(projects_routes, "get_sync_session", _fake_session)
        monkeypatch.setattr(projects_routes, "_assert_project_accessible", lambda _pid: None)
        monkeypatch.setattr(projects_routes, "_assert_doc_writable", lambda _pid, _sid: None)
        monkeypatch.setattr(projects_routes, "_assert_specs_writable", lambda _pid: None)

        fake_user = SimpleNamespace(id=str(user_id), email="tester@example.com", role="user")
        app = FastAPI()
        app.include_router(projects_routes.router, prefix="/api/v1")
        app.dependency_overrides[get_current_user] = lambda: fake_user

        def _override_project():
            with Session(engine) as s:
                return s.get(Project, project_id)

        app.dependency_overrides[projects_routes.get_authorized_project] = _override_project

        yield TestClient(app), engine, project_id, spec1_id, spec2_id, msg_id
    finally:
        Project.__table__.c.tags.type = orig_col_type


def test_apply_batch_commits_all_documents_and_marks_message_applied(batch_client):
    client, engine, pid, spec1_id, spec2_id, msg_id = batch_client
    res = client.post(
        f"/api/v1/projects/{pid}/documents/apply-batch",
        json={
            "message_id": str(msg_id),
            "items": [
                {"doc_key": "roadmap", "spec_id": None, "content": "# Roadmap actualizado"},
                {"doc_key": "specs", "spec_id": None, "content": _make_specs_md(["Autenticación", "Catálogo"])},
                {"doc_key": "overview", "spec_id": str(spec1_id), "content": "# Overview Auth actualizado"},
                {"doc_key": "requirements", "spec_id": str(spec2_id), "content": "# Reqs Catálogo actualizado"},
            ],
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["applied_count"] == 4
    assert body["specs_updated"] is True

    with Session(engine) as s:
        assert s.scalar(select(Document.content).where(Document.doc_key == "roadmap")) == "# Roadmap actualizado"
        assert s.scalar(select(Document.content).where(Document.spec_id == spec1_id)) == "# Overview Auth actualizado"
        assert s.scalar(select(Document.content).where(Document.spec_id == spec2_id)) == "# Reqs Catálogo actualizado"
        msg = s.get(ChatMessage, msg_id)
        assert msg.proposal_status == "applied"
        assert msg.proposal_json["status"] == "applied"


def test_apply_batch_rolls_back_all_docs_when_specs_removal_fails(batch_client):
    client, engine, pid, spec1_id, _spec2_id, msg_id = batch_client
    # Roadmap cambia primero en el payload, pero specs omite "Autenticación" (que tiene documentos)
    res = client.post(
        f"/api/v1/projects/{pid}/documents/apply-batch",
        json={
            "message_id": str(msg_id),
            "items": [
                {"doc_key": "roadmap", "spec_id": None, "content": "# Roadmap que no debe quedar guardado"},
                {"doc_key": "specs", "spec_id": None, "content": _make_specs_md(["Catálogo"])},
                {"doc_key": "overview", "spec_id": str(spec1_id), "content": "# Overview que no debe quedar"},
            ],
        },
    )
    assert res.status_code == 409
    assert res.json()["detail"] == "specs_removal_has_documents"

    with Session(engine) as s:
        # Rollback atómico completo: ni roadmap ni overview cambiaron, y la propuesta sigue pending
        assert s.scalar(select(Document.content).where(Document.doc_key == "roadmap")) == "# Roadmap original"
        assert s.scalar(select(Document.content).where(Document.spec_id == spec1_id)) == "# Overview Auth original"
        msg = s.get(ChatMessage, msg_id)
        assert msg.proposal_status == "pending"


def test_apply_batch_rejects_already_discarded_proposal_without_partial_writes(batch_client):
    client, engine, pid, spec1_id, _spec2_id, msg_id = batch_client
    with Session(engine) as s:
        msg = s.get(ChatMessage, msg_id)
        msg.proposal_status = "discarded"
        msg.proposal_json = {"id": str(msg_id), "status": "discarded"}
        s.commit()

    res = client.post(
        f"/api/v1/projects/{pid}/documents/apply-batch",
        json={
            "message_id": str(msg_id),
            "items": [
                {"doc_key": "overview", "spec_id": str(spec1_id), "content": "# Intento indebido"},
            ],
        },
    )
    assert res.status_code == 409
    with Session(engine) as s:
        assert s.scalar(select(Document.content).where(Document.spec_id == spec1_id)) == "# Overview Auth original"


def test_apply_batch_tolerates_parenthetical_dependency_notes_but_rejects_unknown(batch_client):
    client, engine, pid, _spec1_id, spec2_id, msg_id = batch_client
    specs_with_notes = (
        "# Especificaciones del Producto\n\n## Módulos Identificados\n\n"
        "### 1. Autenticación\n"
        "- **Descripción:** Acceso y perfil.\n"
        "- **Dependencias:** Ninguna (módulo base).\n\n"
        "### 2. Catálogo\n"
        "- **Descripción:** Gestión de apuntes.\n"
        "- **Dependencias:** Autenticación (consume el contrato de registro de eventos)."
    )
    ok_res = client.post(
        f"/api/v1/projects/{pid}/documents/apply-batch",
        json={
            "message_id": str(msg_id),
            "items": [
                {"doc_key": "specs", "spec_id": None, "content": specs_with_notes},
                {"doc_key": "requirements", "spec_id": str(spec2_id), "content": "# Reqs Catálogo con notas"},
            ],
        },
    )
    assert ok_res.status_code == 200, ok_res.text

    # Referencia desconocida aunque lleve paréntesis debe seguir rechazándose con 422 y rollback
    specs_with_unknown = (
        "# Especificaciones del Producto\n\n## Módulos Identificados\n\n"
        "### 1. Autenticación\n"
        "- **Descripción:** Acceso y perfil.\n"
        "- **Dependencias:** Ninguna.\n\n"
        "### 2. Catálogo\n"
        "- **Descripción:** Gestión de apuntes.\n"
        "- **Dependencias:** Autenticación, Módulo Inventado (consume algo)."
    )
    bad_res = client.post(
        f"/api/v1/projects/{pid}/documents/apply-batch",
        json={
            "items": [
                {"doc_key": "requirements", "spec_id": str(spec2_id), "content": "# No debe guardarse"},
                {"doc_key": "specs", "spec_id": None, "content": specs_with_unknown},
            ],
        },
    )
    assert bad_res.status_code == 422
    assert bad_res.json()["detail"] == "specs_dependencies_invalid"
    with Session(engine) as s:
        assert s.scalar(select(Document.content).where(Document.spec_id == spec2_id)) == "# Reqs Catálogo con notas"
