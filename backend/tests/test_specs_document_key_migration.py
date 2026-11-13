"""Exercise the installed legacy CHECK, not just a schema made with create_all."""

from io import StringIO

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.modules.projects.models import DOCUMENT_KEYS, Document
from tests.test_specs_document_sync import markdown

pytest_plugins = ["tests.test_specs_document_sync"]


def migration():
    config = Config()
    config.set_main_option("script_location", "alembic")
    return ScriptDirectory.from_config(config).get_revision("f8d7007fb0cb").module


def technical_migration():
    config = Config()
    config.set_main_option("script_location", "alembic")
    return ScriptDirectory.from_config(config).get_revision("20261111_2030").module


def test_migration_matches_model_and_only_changes_document_constraint():
    revision = migration()
    assert set(DOCUMENT_KEYS) == {*revision.LEGACY_KEYS, "specs", "technical_requirements"}
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        revision.upgrade()
    sql = output.getvalue()
    assert "ALTER TABLE documents DROP CONSTRAINT documents_doc_key_check" in sql
    assert "ADD CONSTRAINT documents_doc_key_check CHECK" in sql
    assert all(f"'{key}'" in sql for key in (*revision.LEGACY_KEYS, "specs"))
    assert "projects" not in sql and "provider_models" not in sql


def test_technical_requirements_migration_adds_hidden_key():
    revision = technical_migration()
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        revision.upgrade()
    sql = output.getvalue()
    assert "technical_requirements" in sql
    assert all(f"'{key}'" in sql for key in ("specs", "tasks", "code"))


def test_legacy_constraint_reproduces_plan_failure_and_upgrade_allows_retry(store):
    client, sessions, pid, original_ids = store
    revision = migration()
    path = f"/api/v1/projects/{pid}"
    with sessions() as session:
        original = session.scalar(
            select(Document).where(
                Document.project_id == pid,
                Document.doc_key == "specs",
            )
        )
        session.delete(original)
        for key in revision.LEGACY_KEYS:
            session.add(
                Document(project_id=pid, doc_key=key, content=f"Saved {key}", generated=True)
            )
        session.flush()
        with Operations.context(MigrationContext.configure(session.connection())):
            revision.downgrade()
        before = {
            (str(d.id), d.doc_key, d.content)
            for d in session.scalars(select(Document).where(Document.project_id == pid))
        }

    proposed = markdown(
        [
            "Catálogo de Productos",
            "Gestión de Ubicaciones",
            "Control de Lotes",
            "Registro de Movimientos",
            "Consulta de Inventario",
        ]
    )
    # Reproduce the exact PostgreSQL error observed in Docker.
    with pytest.raises(IntegrityError, match="documents_doc_key_check"):
        client.put(path + "/documents/specs", json={"content": proposed})
    assert len(client.get(path + "/specs").json()) == 4
    with sessions() as session:
        assert {
            (str(d.id), d.doc_key, d.content)
            for d in session.scalars(select(Document).where(Document.project_id == pid))
        } == before
        with Operations.context(MigrationContext.configure(session.connection())):
            revision.upgrade()

    response = client.put(path + "/documents/specs", json={"content": proposed})
    assert response.status_code == 200, response.text
    specs = client.get(path + "/specs").json()
    assert len(specs) == 5
    assert [specs[i]["id"] for i in [0, 1, 3, 4]] == list(map(str, original_ids))
    assert client.get(path + "/documents/specs").json()["content"] == proposed
    with sessions() as session:
        after = {
            (str(d.id), d.doc_key, d.content)
            for d in session.scalars(select(Document).where(Document.project_id == pid))
        }
        assert before <= after  # Every historical document remains intact.
        constraint = next(
            c
            for c in inspect(session.connection()).get_check_constraints("documents")
            if c["name"] == revision.CONSTRAINT
        )
        assert "'specs'" in constraint["sqltext"]
    # A downgrade must never delete Specs data just to restore the old CHECK.
    with (
        pytest.raises(RuntimeError, match="saved Specs documents"),
        sessions() as session,
        Operations.context(MigrationContext.configure(session.connection())),
    ):
        revision.downgrade()
    assert client.get(path + "/documents/specs").json()["content"] == proposed


def test_upgrade_handles_databases_without_the_legacy_check(store):
    _, sessions, _, _ = store
    revision = migration()
    with sessions() as session:
        with Operations.context(MigrationContext.configure(session.connection())) as operations:
            operations.drop_constraint(revision.CONSTRAINT, "documents", type_="check")
            revision.upgrade()
        assert any(
            c["name"] == revision.CONSTRAINT
            for c in inspect(session.connection()).get_check_constraints("documents")
        )
