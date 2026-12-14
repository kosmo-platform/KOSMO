"""Schema, foreign key, normalization, and migration parity integrity tests."""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

import app.db.models as central_models
from app.db.base import NAMING_CONVENTION, Base
from app.modules.agents.models import AgentConfig, ChatMessage, TokenUsageLog
from app.modules.auth.models import User
from app.modules.deployments.models import Deployment
from app.modules.projects.models import Document, Project, Spec

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_orm_metadata_reflects_normalized_postgres_schema() -> None:
    assert "ix" in NAMING_CONVENTION and "uq" in NAMING_CONVENTION
    assert Base.metadata.naming_convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"

    assert not hasattr(central_models, "Profile")
    assert "profiles" not in Base.metadata.tables

    user_cols = set(User.__table__.c.keys())
    assert {"id", "email", "display_name", "avatar_url", "role", "token_version"}.issubset(user_cols)

    project_cols = set(Project.__table__.c.keys())
    assert "deleted_at" not in project_cols
    project_fks = {(fk.column.table.name, fk.column.name, fk.ondelete) for fk in Project.__table__.foreign_keys}
    assert ("users", "id", "CASCADE") in project_fks

    doc_cols = set(Document.__table__.c.keys())
    assert "tokens_used" not in doc_cols
    doc_fk_names = {fk.constraint.name for fk in Document.__table__.foreign_keys if fk.constraint}
    assert "fk_documents_spec_project_specs" in doc_fk_names

    assert "codegen_spec_snapshots" in Base.metadata.tables
    snapshot_cols = set(central_models.CodegenSpecSnapshot.__table__.c.keys())
    assert {
        "project_id",
        "spec_id",
        "overview_hash",
        "overview_text",
        "requirements_hash",
        "requirements_text",
        "technical_requirements_json",
        "tasks_markdown",
        "commit_sha",
    }.issubset(snapshot_cols)
    snapshot_fk_names = {
        fk.constraint.name
        for fk in central_models.CodegenSpecSnapshot.__table__.foreign_keys
        if fk.constraint
    }
    assert "fk_codegen_spec_snapshots_spec_project_specs" in snapshot_fk_names

    agent_cfg_cols = set(AgentConfig.__table__.c.keys())
    assert "project_id" in agent_cfg_cols
    agent_cfg_fks = {(fk.column.table.name, fk.ondelete) for fk in AgentConfig.__table__.foreign_keys}
    assert ("users", "CASCADE") in agent_cfg_fks
    assert ("projects", "CASCADE") in agent_cfg_fks

    assert "proposal_status" in ChatMessage.__table__.c
    assert {"cached_input_tokens", "cache_creation_tokens", "reasoning_tokens"}.issubset(
        set(TokenUsageLog.__table__.c.keys())
    )
    assert "uq_provider_model" in {c.name for c in central_models.ProviderModel.__table__.constraints}
    assert "uq_model_pricing_rate" in {c.name for c in central_models.ModelPricingRate.__table__.constraints}


def test_no_supabase_legacy_artifacts_in_backend_app() -> None:
    forbidden = ("from app.modules.auth.models import Profile", ".deleted_at", "apply_migrations.py", "init-auth.sql")
    for py_file in (BACKEND_DIR / "app").rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in content, f"Legacy reference {token!r} found in {py_file}"


def test_postgres_alembic_check_and_physical_delete_cascade() -> None:
    pg_url = (os.getenv("KOSMO_TEST_DATABASE_URL") or "").strip()
    if not pg_url:
        pytest.skip("Set KOSMO_TEST_DATABASE_URL to run PostgreSQL schema & cascade verification")

    env = {**os.environ, "DATABASE_URL_SYNC": pg_url, "DATABASE_URL": pg_url.replace("postgresql://", "postgresql+asyncpg://", 1)}
    check = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, f"alembic check failed:\n{check.stdout}\n{check.stderr}"

    engine = create_engine(pg_url)
    try:
        inspector = inspect(engine)
        assert "auth" not in set(inspector.get_schema_names())
        assert "profiles" not in set(inspector.get_table_names())

        user_id = uuid.uuid4()
        project_id = uuid.uuid4()
        spec_id = uuid.uuid4()
        with Session(engine) as session:
            session.add(
                User(
                    id=user_id,
                    email=f"cascade-{user_id.hex[:8]}@kosmo.local",
                    hashed_password="x",
                    display_name="Cascade",
                    role="user",
                    is_active=True,
                )
            )
            session.flush()
            session.add(Project(id=project_id, owner_id=user_id, name=f"P-{project_id.hex[:8]}", description="test"))
            session.flush()
            session.add(Spec(id=spec_id, project_id=project_id, name="Spec", position=0))
            session.flush()
            session.add(Document(project_id=project_id, spec_id=spec_id, doc_key="overview", content="hello", generated=True))
            session.add(AgentConfig(user_id=user_id, project_id=project_id, slot_key="code", provider="openai", model="gpt-4o"))
            session.add(Deployment(project_id=project_id, provider="render_blueprint", status="created"))
            session.commit()

        with Session(engine) as session:
            session.execute(text("DELETE FROM projects WHERE id = :pid"), {"pid": project_id})
            session.commit()
            for tbl in ("specs", "documents", "agent_configs", "deployments"):
                remaining = session.execute(text(f"SELECT count(*) FROM {tbl} WHERE project_id = :pid"), {"pid": project_id}).scalar_one()
                assert remaining == 0, f"Expected ON DELETE CASCADE for {tbl}"
            session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})
            session.commit()
    finally:
        engine.dispose()
