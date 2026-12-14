"""Accepted Specs proposals update documents and the relational graph together."""

import json
import os
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.db.models  # noqa: F401
from app.modules.auth.dependencies import get_current_user
from app.modules.projects import router as routes
from app.modules.projects.models import Document, Project, Spec
from app.modules.projects.spec_sync import parse_specs_document, reconcile_specs


def markdown(names):
    return "# Specifications\n\n## Identified Modules\n\n" + "\n\n".join(
        f"### {i + 1}. {name}\n- **Description:** Description of {name}.\n"
        f"- **Dependencies:** {names[i - 1] if i else 'None'}."
        for i, name in enumerate(names)
    )


@pytest.mark.parametrize("kind", ["markdown", "html", "json"])
def test_parser_accepts_all_review_serializations(kind):
    content = markdown(["Catálogo", "Ubicaciones", "Control de Lotes", "Movimientos", "Consultas"])
    if kind == "html":
        content = "<h1>Specifications</h1><h2>Identified Modules</h2>" + "".join(
            f"<h3>{i + 1}. {name}</h3><ul><li><strong>Description:</strong> Text.</li>"
            f"<li><strong>Dependencies:</strong> None.</li></ul>"
            for i, name in enumerate(
                ["Catálogo", "Ubicaciones", "Control de Lotes", "Movimientos", "Consultas"]
            )
        )
    if kind == "json":
        content = json.dumps(parse_specs_document(content))
    parsed = parse_specs_document(content)
    assert len(parsed) == 5
    assert parsed[2]["name"] == "Control de Lotes"
    assert all("Description:" not in row["description"] for row in parsed)


@pytest.mark.parametrize("content", ["# Specs\nMissing list", '[{"name":"Truncated"}', "[]"])
def test_unrecognized_or_truncated_document_is_rejected(content):
    with pytest.raises(HTTPException) as error:
        parse_specs_document(content)
    assert error.value.detail == "specs_document_invalid"


@pytest.fixture
def store(monkeypatch):
    url = os.getenv("KOSMO_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires disposable KOSMO_TEST_DATABASE_URL")
    engine = create_engine(url)
    with engine.connect() as connection:
        transaction = connection.begin()

        @contextmanager
        def sessions():
            # Each HTTP mutation is its own transaction, nested in the rollback-only test.
            with Session(
                connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                try:
                    yield session
                    session.commit()
                except Exception:
                    session.rollback()
                    raise

        owner = SimpleNamespace(id=str(uuid.uuid4()), access_token="test")
        with sessions() as session:
            from app.modules.auth.models import User

            session.add(
                User(
                    id=uuid.UUID(owner.id),
                    email=f"sync-{owner.id[:8]}@kosmo.local",
                    hashed_password="x",
                    display_name="Specs Owner",
                    role="user",
                    is_active=True,
                )
            )
            session.flush()
            project = Project(
                owner_id=uuid.UUID(owner.id), name="Gestión de inventario", content_language="en"
            )
            session.add(project)
            session.flush()
            specs = []
            for pos, (name, english) in enumerate(
                [
                    ("Catálogo de Productos", "Product Catalog"),
                    ("Gestión de Ubicaciones", "Location Management"),
                    ("Registro de Movimientos", "Movement Log"),
                    ("Consulta de Inventario", "Inventory Query"),
                ]
            ):
                spec = Spec(
                    project_id=project.id,
                    name=name,
                    position=pos,
                    localized_names={"es": name, "en": english},
                )
                session.add(spec)
                session.flush()
                specs.append(spec)
            sid = specs[0].id
            session.add(
                Document(
                    project_id=project.id,
                    spec_id=sid,
                    doc_key="requirements",
                    content="Existing requirements",
                    generated=True,
                )
            )
            session.add(
                Document(
                    project_id=project.id,
                    doc_key="specs",
                    content=markdown([s.name for s in specs]),
                    generated=True,
                )
            )
            pid, ids = project.id, [s.id for s in specs]

        monkeypatch.setattr(routes, "get_sync_session", sessions)
        from app.modules.projects import guards

        monkeypatch.setattr(guards, "get_sync_session", sessions)
        monkeypatch.setattr(routes, "_assert_project_accessible", lambda *_: None)
        monkeypatch.setattr(routes, "_assert_doc_writable", lambda *_: None)
        monkeypatch.setattr(routes, "_assert_specs_writable", lambda *_: None)
        app = FastAPI()
        app.include_router(routes.router, prefix="/api/v1")
        app.dependency_overrides[get_current_user] = lambda: owner
        try:
            with TestClient(app) as client:
                yield client, sessions, pid, ids
        finally:
            transaction.rollback()
    engine.dispose()


def test_add_in_middle_preserves_ids_labels_documents_order_and_dependencies(store):
    client, sessions, pid, old_ids = store
    names = [
        "Catálogo de Productos",
        "Gestión de Ubicaciones",
        "Control de Lotes",
        "Registro de Movimientos",
        "Consulta de Inventario",
    ]
    path = f"/api/v1/projects/{pid}"
    for _ in range(2):  # Retry is idempotent, without duplicating the inserted spec.
        assert (
            client.put(path + "/documents/specs", json={"content": markdown(names)}).status_code
            == 200
        )
    data = client.get(path + "/specs").json()
    assert len(data) == 5
    assert [data[i]["id"] for i in [0, 1, 3, 4]] == list(map(str, old_ids))
    assert [row["position"] for row in data] == list(range(5))
    assert data[0]["display_name"] == "Product Catalog"
    assert data[3]["display_name"] == "Movement Log"
    assert data[3]["dependencies"] == ["Control de Lotes"]
    assert client.get(path + "/documents/specs").json()["content"] == markdown(names)
    with sessions() as session:
        assert (
            session.scalar(select(Document.content).where(Document.spec_id == old_ids[0]))
            == "Existing requirements"
        )
        assert session.get(Project, pid).name == "Gestión de inventario"


def test_translated_names_match_existing_rows_without_changing_canonical_names(store):
    client, _, pid, old_ids = store
    names = ["Product Catalog", "Location Management", "Movement Log", "Inventory Query"]
    path = f"/api/v1/projects/{pid}"
    assert (
        client.put(path + "/documents/specs", json={"content": markdown(names)}).status_code == 200
    )
    data = client.get(path + "/specs").json()
    assert [row["id"] for row in data] == list(map(str, old_ids))
    assert data[0]["name"] == "Catálogo de Productos"
    assert data[2]["dependencies"] == ["Gestión de Ubicaciones"]


def test_dependency_order_is_stable_even_if_proposal_lists_child_first(store):
    client, _, pid, old_ids = store
    path = f"/api/v1/projects/{pid}"
    rows = [
        {"name": "Inventory Query", "dependencies": ["Movement Log"]},
        {"name": "Movement Log", "dependencies": ["Product Catalog"]},
        {"name": "Location Management", "dependencies": []},
        {"name": "Product Catalog", "dependencies": []},
    ]
    response = client.put(path + "/documents/specs", json={"content": json.dumps(rows)})
    assert response.status_code == 200
    data = client.get(path + "/specs").json()
    ids = [row["id"] for row in data]
    assert ids.index(str(old_ids[0])) < ids.index(str(old_ids[2])) < ids.index(str(old_ids[3]))
    assert set(ids) == set(map(str, old_ids))


@pytest.mark.parametrize(
    "failure", ["unknown", "cycle", "duplicate", "remove_documented", "foreign_id"]
)
def test_invalid_graph_or_missing_documented_spec_rolls_back_everything(store, failure):
    client, sessions, pid, old_ids = store
    path = f"/api/v1/projects/{pid}"
    before = client.get(path + "/specs").json()
    old_doc = client.get(path + "/documents/specs").json()["content"]
    rows = parse_specs_document(old_doc)
    if failure == "unknown":
        rows[1]["dependencies"] = ["Missing spec"]
    elif failure == "cycle":
        rows[0]["dependencies"] = [rows[-1]["name"]]
    elif failure == "duplicate":
        rows.append(rows[0])
    elif failure == "foreign_id":
        rows[0]["id"] = str(uuid.uuid4())
    else:
        rows = rows[1:]
        rows[0]["dependencies"] = []
    response = client.put(path + "/documents/specs", json={"content": json.dumps(rows)})
    assert response.status_code in (409, 422), response.text
    assert client.get(path + "/specs").json() == before
    assert client.get(path + "/documents/specs").json()["content"] == old_doc
    with sessions() as session:
        assert (
            session.scalar(select(Document.content).where(Document.spec_id == old_ids[0]))
            == "Existing requirements"
        )


def test_specs_document_respects_codegen_table_lock(store, monkeypatch):
    client, _, pid, _ = store

    def locked(*_args):
        raise HTTPException(409, detail="project_locked_generating")

    monkeypatch.setattr(routes, "_assert_specs_writable", locked)
    response = client.put(
        f"/api/v1/projects/{pid}/documents/specs", json={"content": markdown(["New"])}
    )
    assert response.status_code == 409


def test_reconcile_rejects_foreign_spec_ids(store):
    _, sessions, pid, _ = store
    with sessions() as session:
        project = session.get(Project, pid)
        with pytest.raises(HTTPException):
            reconcile_specs(session, project, [{"id": str(uuid.uuid4()), "name": "Foreign"}])
