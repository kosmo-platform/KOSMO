import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.modules.codegen import verification_orchestrator
from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.service import CodegenError, CodegenService
from app.modules.codegen.templates import (
    dockerfile_for,
    render_yaml_for,
    write_base_scaffold,
)


def _task(tmp_path: Path) -> CodegenTask:
    return CodegenTask(
        user_id="user",
        access_token="",
        project_id="project",
        project_name="Demo",
        spec_id="spec-1",
        spec_name="Demo",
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


def test_render_blueprint_uses_postgres_free_and_database_reference(monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "postgres")
    yaml = render_yaml_for("fastapi-react", "demo")
    assert "databases:" in yaml
    assert "plan: free" in yaml
    assert "fromDatabase:" in yaml
    assert "property: connectionString" in yaml
    assert "value: sqlite:///./app.db" not in yaml
    assert "demo-db" in yaml


def test_dockerfile_runs_migrations_before_uvicorn():
    dockerfile = dockerfile_for("fastapi-react")
    assert "alembic -c backend/alembic.ini upgrade head" in dockerfile
    assert "uvicorn backend.main:app" in dockerfile


def test_base_scaffold_creates_postgres_alembic_infrastructure(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "postgres")
    write_base_scaffold(tmp_path, _task(tmp_path))
    backend = tmp_path / "src" / "backend"
    assert (backend / "alembic.ini").exists()
    assert (backend / "migrations" / "env.py").exists()
    assert (backend / "migrations" / "script.py.mako").exists()
    assert (backend / "migrations" / "versions").is_dir()
    assert "create_all" not in (backend / "backend" / "database.py").read_text()
    pyproject = (backend / "pyproject.toml").read_text()
    assert "alembic" in pyproject
    assert "psycopg[binary]" in pyproject
    assert "DATABASE_URL" in (backend / "migrations" / "env.py").read_text()


def test_base_scaffold_never_deletes_existing_migrations(tmp_path):
    write_base_scaffold(tmp_path, _task(tmp_path))
    version = tmp_path / "src" / "backend" / "migrations" / "versions" / "0001_existing.py"
    version.write_text("# existing migration\n", encoding="utf-8")
    write_base_scaffold(tmp_path, _task(tmp_path))
    assert version.read_text(encoding="utf-8") == "# existing migration\n"


def test_architecture_contract_allows_alembic_paths():
    contract = ArchitectureContract.for_spec("Demo", "spec-1")
    assert contract.is_allowed_path("src/backend/alembic.ini")
    assert contract.is_allowed_path("src/backend/migrations/versions/0001_initial.py")
    assert "src/backend/migrations/" in contract.render_for_prompt()


def test_verification_includes_postgres_migration_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "codegen_db_engine", "postgres")
    write_base_scaffold(tmp_path, _task(tmp_path))
    checks = verification_orchestrator.verification_checks(tmp_path, "full")
    migration_checks = [item for item in checks if item[0] == "migrations postgres"]
    assert len(migration_checks) == 1
    script = migration_checks[0][2][-1]
    assert "alembic" in script
    assert "revision --autogenerate" in script
    assert "alembic.ini check" in script
    assert "heads" in script


def test_generated_alembic_scaffold_roundtrips_a_schema(tmp_path):
    write_base_scaffold(tmp_path, _task(tmp_path))
    backend = tmp_path / "src" / "backend"
    module = backend / "backend" / "demo"
    module.mkdir(parents=True)
    (module / "__init__.py").write_text("", encoding="utf-8")
    (module / "models.py").write_text(
        "from sqlalchemy import Integer, String\n"
        "from sqlalchemy.orm import Mapped, mapped_column\n"
        "from backend.database import Base\n\n"
        "class Item(Base):\n"
        '    __tablename__ = "items"\n'
        "    id: Mapped[int] = mapped_column(Integer, primary_key=True)\n"
        "    name: Mapped[str] = mapped_column(String(80), nullable=False)\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(backend),
        "DATABASE_URL": f"sqlite:///{(tmp_path / 'migration.db').as_posix()}",
    }
    commands = (
        ["-c", "alembic.ini", "revision", "--autogenerate", "-m", "initial"],
        ["-c", "alembic.ini", "upgrade", "head"],
        ["-c", "alembic.ini", "check"],
    )
    for args in commands:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    versions = list((backend / "migrations" / "versions").glob("*.py"))
    assert len(versions) == 1
    assert "items" in versions[0].read_text(encoding="utf-8")


def test_migration_guard_blocks_destructive_operations(tmp_path):
    write_base_scaffold(tmp_path, _task(tmp_path))
    version = tmp_path / "src" / "backend" / "migrations" / "versions" / "0002_drop.py"
    version.write_text(
        "from alembic import op\n\n"
        "def upgrade():\n"
        '    op.drop_table("items")\n',
        encoding="utf-8",
    )
    problems = verification_orchestrator.migration_guard(tmp_path)
    assert any("op.drop_table" in problem for problem in problems)


def test_codegen_limits_concurrent_runs_per_user(tmp_path, monkeypatch):
    service = CodegenService()
    active = {
        "a": SimpleNamespace(user_id="user", finished=False),
        "b": SimpleNamespace(user_id="user", finished=False),
    }
    monkeypatch.setattr(CodegenService, "_active_generation_tasks", active)
    with pytest.raises(CodegenError) as exc:
        service.start_generation(_task(tmp_path))
    assert exc.value.code == "user_busy"
    assert exc.value.status_code == 429

def test_migration_guard_ignores_destructive_downgrade(tmp_path):
    write_base_scaffold(tmp_path, _task(tmp_path))
    version = tmp_path / "src" / "backend" / "migrations" / "versions" / "0003_drop.py"
    version.write_text(
        "from alembic import op\n\n"
        "def upgrade():\n"
        "    pass\n\n"
        "def downgrade():\n"
        '    op.drop_table("items")\n',
        encoding="utf-8",
    )
    assert verification_orchestrator.migration_guard(tmp_path) == []


def test_base_scaffold_pins_compatible_fastapi_and_setuptools_layout(tmp_path):
    write_base_scaffold(tmp_path, _task(tmp_path))
    pyproject = (tmp_path / "src" / "backend" / "pyproject.toml").read_text()
    assert "fastapi>=0.115.0,<0.116.0" in pyproject
    assert "starlette>=0.40.0,<0.47.0" in pyproject
    assert "[tool.setuptools.packages.find]" in pyproject
    assert 'include = ["backend*"]' in pyproject
