"""Pruebas integrales del soporte SQLite (default) + PostgreSQL vía CODEGEN_DB_ENGINE."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.modules.agents.prompts.design_prompts import build_design_prompt_messages
from app.modules.agents.prompts.tasks_prompts import build_tasks_prompt_messages
from app.modules.agents.tools import get_default_steering
from app.modules.codegen import static_gates, verification_orchestrator
from app.modules.codegen.db_profiles import get_db_target
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.technical_requirements import get_technical_requirements_system_prompt
from app.modules.codegen.templates import (
    build_prompt,
    dockerfile_for,
    project_readme,
    render_yaml_for,
    write_base_scaffold,
    write_kosmo_verification_assets,
    write_workspace,
    write_workspace_gitignore,
)
from app.modules.codegen.verification import PostgresSandbox, SqliteSandbox, create_db_sandbox


def _task(tmp_path: Path) -> CodegenTask:
    return CodegenTask(
        user_id="user",
        access_token="",
        project_id="project-1",
        project_name="Demo App",
        spec_id="spec-1",
        spec_name="Catalogo",
        level="full",
        retention="keep",
        sync_github=False,
        stack="fastapi-react",
        prompt="",
        provider="",
        model="",
        api_keys={},
        repo_name=None,
        branch="main",
        workspace_dir=tmp_path,
    )


def test_settings_codegen_db_engine_validation_and_defaults():
    assert Settings(_env_file=None).codegen_db_engine == "sqlite"
    assert Settings(_env_file=None, codegen_db_engine="").codegen_db_engine == "sqlite"
    assert Settings(_env_file=None, codegen_db_engine=" SQLite ").codegen_db_engine == "sqlite"
    assert Settings(_env_file=None, codegen_db_engine="POSTGRES").codegen_db_engine == "postgres"
    assert Settings(_env_file=None, codegen_db_engine="postgresql").codegen_db_engine == "postgres"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, codegen_db_engine="mysql")


def test_sqlite_render_blueprint_dockerfile_ci_and_gitignore(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "sqlite")
    yaml = render_yaml_for("fastapi-react", "demo-app")
    assert "databases:" not in yaml
    assert "fromDatabase:" not in yaml
    assert "value: sqlite:///./app.db" in yaml
    assert "demo-app-api" in yaml
    assert "demo-app-web" in yaml
    assert yaml.count("autoDeployTrigger: commit") == 2
    assert "rootDir:" not in yaml
    assert "staticPublishPath: ./src/frontend/dist" in yaml
    assert "ENVIRONMENT" in yaml
    assert "production" in yaml

    dockerfile = dockerfile_for("fastapi-react")
    assert "alembic -c backend/alembic.ini upgrade head" in dockerfile
    assert "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1" in dockerfile

    write_base_scaffold(tmp_path, _task(tmp_path))
    write_workspace_gitignore(tmp_path)
    pyproject = (tmp_path / "src" / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert "alembic" in pyproject
    assert "psycopg[binary]" not in pyproject

    ci = (tmp_path / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "postgres:16-alpine" not in ci
    assert "sqlite:///./ci_verify.db" in ci
    assert "sqlite:///./ci_test.db" in ci

    gitignore = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "*.db" in gitignore
    assert "*.db-wal" in gitignore
    assert "*.db-shm" in gitignore


def test_generated_sqlite_database_py_enforces_fks_wal_utc_and_incremental_batch_migrations(tmp_path, monkeypatch):
    """Verifica en ejecución real: PRAGMA foreign_keys, WAL, UTC DateTime y Alembic batch incremental."""
    monkeypatch.setattr(settings, "codegen_db_engine", "sqlite")
    write_base_scaffold(tmp_path, _task(tmp_path))
    backend = tmp_path / "src" / "backend"
    pkg_dir = backend / "backend"
    mod_dir = pkg_dir / "catalogo"
    mod_dir.mkdir(parents=True)
    (mod_dir / "__init__.py").write_text("", encoding="utf-8")
    (mod_dir / "models.py").write_text(
        "from datetime import datetime\n\n"
        "from sqlalchemy import DateTime, ForeignKey, Integer, String\n"
        "from sqlalchemy.orm import Mapped, mapped_column\n\n"
        "from backend.database import Base\n\n\n"
        "class Category(Base):\n"
        '    __tablename__ = "categories"\n'
        "    id: Mapped[int] = mapped_column(Integer, primary_key=True)\n"
        "    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)\n\n"
        "class Product(Base):\n"
        '    __tablename__ = "products"\n'
        "    id: Mapped[int] = mapped_column(Integer, primary_key=True)\n"
        '    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)\n'
        "    title: Mapped[str] = mapped_column(String(80), nullable=False)\n"
        "    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)\n",
        encoding="utf-8",
    )

    db_file = tmp_path / "runtime" / "verify.db"
    env = {
        **os.environ,
        "PYTHONPATH": str(backend),
        "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
    }
    for args in (
        ["-c", "alembic.ini", "revision", "--autogenerate", "-m", "initial"],
        ["-c", "alembic.ini", "upgrade", "head"],
        ["-c", "alembic.ini", "check"],
    ):
        res = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=backend, env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stdout + res.stderr

    # Segunda migración incremental modificando columna (valida batch_alter_table + naming_convention)
    (mod_dir / "models.py").write_text(
        "from datetime import datetime\n\n"
        "from sqlalchemy import DateTime, ForeignKey, Integer, String\n"
        "from sqlalchemy.orm import Mapped, mapped_column\n\n"
        "from backend.database import Base\n\n\n"
        "class Category(Base):\n"
        '    __tablename__ = "categories"\n'
        "    id: Mapped[int] = mapped_column(Integer, primary_key=True)\n"
        "    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)\n\n"
        "class Product(Base):\n"
        '    __tablename__ = "products"\n'
        "    id: Mapped[int] = mapped_column(Integer, primary_key=True)\n"
        '    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)\n'
        "    title: Mapped[str] = mapped_column(String(120), nullable=False)\n"
        "    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)\n"
        "    sku: Mapped[str | None] = mapped_column(String(32), nullable=True)\n",
        encoding="utf-8",
    )
    for args in (
        ["-c", "alembic.ini", "revision", "--autogenerate", "-m", "expand_fields"],
        ["-c", "alembic.ini", "upgrade", "head"],
        ["-c", "alembic.ini", "check"],
    ):
        res = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=backend, env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stdout + res.stderr

    # Cargar backend.database + modelos en proceso hijo aislado para comprobar PRAGMAs + FK + UTC
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from datetime import UTC, datetime, timedelta\n"
                "from sqlalchemy import text\n"
                "from sqlalchemy.exc import IntegrityError\n"
                "from backend.database import SessionLocal, engine\n"
                "from backend.catalogo.models import Category, Product\n"
                "with engine.connect() as conn:\n"
                "    fk = conn.execute(text('PRAGMA foreign_keys')).scalar()\n"
                "    jm = conn.execute(text('PRAGMA journal_mode')).scalar()\n"
                "    assert fk == 1, f'expected fk=1 got {fk}'\n"
                "    assert str(jm).lower() == 'wal', f'expected wal got {jm}'\n"
                "db = SessionLocal()\n"
                "try:\n"
                "    bad = Product(category_id=999, title='Bad', expires_at=datetime.now(UTC))\n"
                "    db.add(bad)\n"
                "    try:\n"
                "        db.commit()\n"
                "        raise AssertionError('FK was not enforced!')\n"
                "    except IntegrityError:\n"
                "        db.rollback()\n"
                "    cat = Category(name='Tools')\n"
                "    db.add(cat)\n"
                "    db.commit()\n"
                "    db.refresh(cat)\n"
                "    target_dt = datetime.now(UTC) + timedelta(hours=1)\n"
                "    prod = Product(category_id=cat.id, title='Hammer', expires_at=target_dt)\n"
                "    db.add(prod)\n"
                "    db.commit()\n"
                "    prod_id = prod.id\n"
                "    db.expire_all()\n"
                "    loaded = db.get(Product, prod_id)\n"
                "    assert loaded is not None and loaded.expires_at.tzinfo == UTC\n"
                "    assert loaded.expires_at > datetime.now(UTC)\n"
                "    db.refresh(loaded)\n"
                "    assert loaded.expires_at.tzinfo == UTC\n"
                "finally:\n"
                "    db.close()\n"
                "print('SQLITE_HARDENING_OK')\n"
            ),
        ],
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
    assert "SQLITE_HARDENING_OK" in probe.stdout

    # El código generado + DATABASE_PY + migraciones debe pasar ruff limpio
    ruff_res = subprocess.run(["ruff", "check", "."], cwd=backend, capture_output=True, text=True)
    assert ruff_res.returncode == 0, ruff_res.stdout + ruff_res.stderr


def test_run_real_sh_resets_sqlite_files_before_migrations(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "sqlite")
    task = _task(tmp_path)
    task.specs = [{"id": "spec-1", "name": "Catalogo"}]
    write_base_scaffold(tmp_path, task)
    fe_dir = tmp_path / "src" / "frontend"
    fe_dir.mkdir(parents=True, exist_ok=True)
    (fe_dir / "package.json").write_text('{"scripts": {"build": "vite build"}}', encoding="utf-8")
    write_kosmo_verification_assets(
        tmp_path,
        task,
        {
            "specs": {
                "spec-1": {
                    "technical_requirements": json.dumps(
                        {
                            "module": "catalogo",
                            "requirements": [],
                            "quality": {"has_ui": True, "e2e": {"required": True, "flows": ["f1"]}},
                            "ui": {"routes": ["/"], "flows": [{"id": "f1", "steps": [{"action": "goto", "path": "/"}]}]},
                        }
                    )
                }
            }
        },
    )
    meta = json.loads((tmp_path / ".kosmo" / "spec_meta.json").read_text(encoding="utf-8"))
    assert meta["db_engine"] == "sqlite"

    run_real = (tmp_path / ".kosmo" / "e2e" / "run-real.sh").read_text(encoding="utf-8")
    assert 'elif url.startswith("sqlite"):' in run_real
    assert '"-wal"' in run_real
    assert '"-shm"' in run_real

    # Extraer y ejecutar el bloque PYRESET real contra archivos .db, -wal y -shm
    py_block = run_real.split("py - <<'PYRESET'\n", 1)[1].split("\nPYRESET", 1)[0]
    e2e_db = tmp_path / "e2e" / "dirty.db"
    e2e_db.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(f"{e2e_db}{suffix}").write_text("old", encoding="utf-8")
    res = subprocess.run(
        [sys.executable, "-c", py_block],
        env={**os.environ, "DATABASE_URL": f"sqlite:///{e2e_db.as_posix()}"},
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    for suffix in ("", "-wal", "-shm"):
        assert not Path(f"{e2e_db}{suffix}").exists()


def test_sqlite_sandbox_and_verification_pipeline_skip_postgres(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "sqlite")
    task = _task(tmp_path)
    assert isinstance(create_db_sandbox(task), SqliteSandbox)

    sb = SqliteSandbox(task, container_mode=False).start()
    try:
        assert sb.network_name is None
        assert sb.database_url.startswith("sqlite:///")
        assert sb.dev_database_url.startswith("sqlite:///")
        db_file = Path(sb.database_url.removeprefix("sqlite:///"))
        db_file.write_text("dirty", encoding="utf-8")
        Path(f"{db_file}-wal").write_text("wal", encoding="utf-8")
        sb.reset_verify_database()
        assert not db_file.exists()
        assert not Path(f"{db_file}-wal").exists()
    finally:
        sb.close()

    monkeypatch.setattr(
        PostgresSandbox,
        "start",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("PostgresSandbox no debe arrancarse en modo sqlite")),
    )
    write_base_scaffold(tmp_path, task)
    seen: list[tuple[str, dict[str, str]]] = []

    class _FakeVerifier:
        def __init__(self, _task, _checks, *, network_name=None, extra_environment=None):
            assert network_name is None
            self.extra_env = dict(extra_environment or {})

        def start(self):
            return self

        def close(self):
            pass

        def run_check(self, name: str, _cwd: str, _cmd):
            seen.append((name, self.extra_env))
            return True, ""

    monkeypatch.setattr("app.modules.codegen.verification_orchestrator.SandboxVerifier", _FakeVerifier)
    (tmp_path / "src" / "backend" / "migrations" / "versions" / "0001_init.py").write_text(
        "def upgrade(): pass\n", encoding="utf-8"
    )
    fatal, _warnings = asyncio.run(verification_orchestrator.run_verification_and_collect_issues(task, run_static_checks=False))
    assert fatal == []
    check_names = [name for name, _ in seen]
    assert "migrations sqlite" in check_names
    assert "migrations postgres" not in check_names
    assert seen[0][1]["DATABASE_URL"].startswith("sqlite:///")
    assert seen[0][1]["TEST_DATABASE_URL"].startswith("sqlite:///")


def test_static_gates_sqlite_mode_catches_postgres_dialects_and_allows_portable_indexes(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "sqlite")
    be_pkg = tmp_path / "src" / "backend" / "backend"
    mod = be_pkg / "billing"
    mod.mkdir(parents=True)
    tests_dir = tmp_path / "src" / "backend" / "tests"
    tests_dir.mkdir(parents=True)
    (tmp_path / "src" / "backend" / "alembic.ini").write_text("[alembic]\n", encoding="utf-8")
    (be_pkg / "__init__.py").write_text("", encoding="utf-8")
    (mod / "models.py").write_text(
        "from sqlalchemy.dialects.postgresql import JSONB\n"
        "from sqlalchemy import Column, Index, String\n"
        "class Invoice:\n"
        "    meta = Column(JSONB)\n"
        "    code = Column(String(20), nullable=True)\n"
        "Index('uq_inv_code', 'code', unique=True)\n",
        encoding="utf-8",
    )
    (tests_dir / "conftest.py").write_text(
        "def reset_db(db):\n"
        "    db.execute('TRUNCATE TABLE invoices RESTART IDENTITY CASCADE')\n",
        encoding="utf-8",
    )

    res = static_gates.run_stage(tmp_path, stage="schemas")
    assert any("sqlalchemy.dialects.postgresql" in err for err in res["errors"])

    res_be = static_gates.run_stage(tmp_path, stage="backend")
    joined_be = "\n".join(res_be["errors"])
    assert "sqlalchemy.dialects.postgresql" in joined_be
    assert "TRUNCATE" in joined_be
    assert "postgresql_nulls_not_distinct=True" not in joined_be


def test_prompts_and_steering_reflect_active_codegen_db_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "sqlite")
    assert get_db_target().engine_id == "sqlite"
    assert "SQLite" in get_default_steering()
    assert "PostgreSQL" not in get_default_steering()
    assert "SQLite" in get_technical_requirements_system_prompt()
    assert "PostgreSQL" not in get_technical_requirements_system_prompt()

    design_msgs = build_design_prompt_messages({"name": "Demo"}, "", "", "", "")
    assert "SQLite + Alembic" in design_msgs[0].content
    assert "PostgreSQL" not in design_msgs[0].content

    tasks_msgs = build_tasks_prompt_messages({"name": "Demo"}, "", "", "", "", "", "")
    assert "SQLite" in tasks_msgs[0].content
    assert "PostgreSQL" not in tasks_msgs[0].content
    assert "SQLite" in tasks_msgs[1].content
    assert "PostgreSQL" not in tasks_msgs[1].content

    task = _task(tmp_path)
    prompt = build_prompt(task)
    assert "SQLite" in prompt
    assert "sqlalchemy.dialects.postgresql" in prompt
    readme = project_readme(task)
    assert "sqlite:///./app.db" in readme
    assert "PostgreSQL" not in readme

    write_workspace(tmp_path, task, {"project": {}, "specs": {}})
    agents_md = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "SQLite via `DATABASE_URL`" in agents_md
    assert "TRUNCATE ... CASCADE" in agents_md
    assert "PostgreSQL en Render" not in agents_md

    # En modo postgres preserva las instrucciones originales de PostgreSQL
    monkeypatch.setattr(settings, "codegen_db_engine", "postgres")
    assert "PostgreSQL" in get_default_steering("postgres")
    assert "PostgreSQL" in project_readme(task)
    spec_root = importlib.util.find_spec("app.modules.codegen.db_profiles")
    assert spec_root is not None
