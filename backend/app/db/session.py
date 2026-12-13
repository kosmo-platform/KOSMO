"""
SQLAlchemy sync session and engine management for KOSMO.

Supports PostgreSQL via psycopg and SQLite for tests.
"""
from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.core.config import settings


def resolve_sync_database_url() -> str:
    """Resolves and formats DATABASE_URL for synchronous psycopg driver (used in LangGraph tools and sync queries)."""
    raw_url = (
        getattr(settings, "database_url_sync", None)
        or os.getenv("DATABASE_URL_SYNC")
        or settings.database_url
        or os.getenv("DATABASE_URL")
    )
    if not raw_url:
        raise RuntimeError("DATABASE_URL is not set in environment or settings.")

    url_str = str(raw_url).strip()
    if url_str.startswith("postgres://"):
        url_str = "postgresql+psycopg://" + url_str[len("postgres://") :]
    elif url_str.startswith("postgresql+asyncpg://"):
        url_str = "postgresql+psycopg://" + url_str[len("postgresql+asyncpg://") :]
    elif url_str.startswith("postgresql://") and not url_str.startswith("postgresql+psycopg://"):
        url_str = "postgresql+psycopg://" + url_str[len("postgresql://") :]
    elif url_str.startswith("sqlite+aiosqlite://"):
        url_str = "sqlite://" + url_str[len("sqlite+aiosqlite://") :]
    return url_str


@lru_cache
def get_sync_engine() -> Engine:
    url = resolve_sync_database_url()
    kwargs: dict[str, object] = {"echo": False, "pool_pre_ping": True}
    if not url.startswith("sqlite"):
        kwargs.update(pool_size=20, max_overflow=20, pool_timeout=30)
    return create_engine(url, **kwargs)


@contextmanager
def get_sync_session() -> Generator[Session, None, None]:
    """Synchronous context manager for LangGraph tools and sync workers."""
    engine = get_sync_engine()
    with Session(engine, expire_on_commit=False) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
