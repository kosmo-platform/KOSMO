"""Plantillas deterministas para persistencia SQLAlchemy (SQLite / PostgreSQL) y Alembic."""
from __future__ import annotations

ALEMBIC_INI = """[alembic]
script_location = %(here)s/migrations
prepend_sys_path = .
path_separator = os
sqlalchemy.url =

[post_write_hooks]

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARNING
handlers = console
qualname =

[logger_sqlalchemy]
level = WARNING
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
"""


ALEMBIC_ENV = '''"""Entorno Alembic generado por KOSMO."""
from __future__ import annotations

import importlib
import os
import pkgutil
from logging.config import fileConfig

import backend as backend_pkg
from alembic import context
from sqlalchemy import engine_from_config, pool

from backend.database import Base

for _finder, module_name, _ispkg in pkgutil.walk_packages(
    backend_pkg.__path__, backend_pkg.__name__ + "."
):
    if module_name.endswith(".models") or ".models." in module_name:
        importlib.import_module(module_name)

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

def _normalize_sync_url(raw_url: str) -> str:
    if raw_url.startswith("postgres://"):
        return "postgresql+psycopg://" + raw_url[len("postgres://") :]
    if raw_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw_url[len("postgresql://") :]
    return raw_url


database_url = _normalize_sync_url(os.getenv("DATABASE_URL", "sqlite:///./app.db"))
config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_as_batch=database_url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
            render_as_batch=database_url.startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
'''


SCRIPT_PY_MAKO = '''"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
${imports if imports else ""}
revision: str = ${repr(up_revision)}
down_revision: str | Sequence[str] | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
'''


DATABASE_PY = '''import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import DateTime, MetaData, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, object_mapper, sessionmaker

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def _normalize_sync_url(raw_url: str) -> str:
    if raw_url.startswith("postgres://"):
        return "postgresql+psycopg://" + raw_url[len("postgres://") :]
    if raw_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw_url[len("postgresql://") :]
    return raw_url


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normaliza datetimes naive leídos de SQLite a UTC aware."""
    if dt is None or dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=UTC)


def _normalize_loaded_datetimes(target, *_args) -> None:
    mapper = object_mapper(target)
    for prop in mapper.column_attrs:
        cols = getattr(prop, "columns", None)
        col = cols[0] if cols else None
        if col is not None and isinstance(col.type, DateTime) and getattr(col.type, "timezone", False):
            val = getattr(target, prop.key, None)
            if isinstance(val, datetime) and val.tzinfo is None:
                setattr(target, prop.key, val.replace(tzinfo=UTC))


DATABASE_URL = _normalize_sync_url(os.getenv("DATABASE_URL", "sqlite:///./app.db"))

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=not DATABASE_URL.startswith("sqlite"),
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base(metadata=MetaData(naming_convention=NAMING_CONVENTION))

_utc_listeners_installed = False


def configure_sqlite_engine(target_engine, database_url: str | None = None) -> None:
    """Activa PRAGMAs críticos en SQLite (FK ON, WAL, busy_timeout) y UTC en load/refresh."""
    global _utc_listeners_installed
    raw_url = str(database_url or target_engine.url)
    is_memory = ":memory:" in raw_url
    if not is_memory:
        parsed = make_url(raw_url)
        if parsed.database and parsed.database != ":memory:":
            Path(parsed.database).expanduser().parent.mkdir(parents=True, exist_ok=True)

    @event.listens_for(target_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if not is_memory:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    if not _utc_listeners_installed:
        event.listen(Base, "load", _normalize_loaded_datetimes, propagate=True)
        event.listen(Base, "refresh", _normalize_loaded_datetimes, propagate=True)
        _utc_listeners_installed = True


if DATABASE_URL.startswith("sqlite"):
    configure_sqlite_engine(engine, DATABASE_URL)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
'''
