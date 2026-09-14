"""
SQLAlchemy async and sync session and engine management for KOSMO.

Supports PostgreSQL via asyncpg / psycopg (Supabase direct & pooler) and SQLite via aiosqlite for tests.
Includes statement_cache_size=0 for full compatibility with Supabase's transaction pooler (Supavisor / port 6543).
"""
from __future__ import annotations

import os
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.core.config import settings


def resolve_database_url() -> str:
    """
    Resolves and formats the DATABASE_URL for SQLAlchemy async drivers.
    - postgresql:// or postgres:// -> postgresql+asyncpg://
    - sqlite:// -> sqlite+aiosqlite://
    """
    raw_url = settings.database_url or os.getenv("DATABASE_URL")
    if not raw_url:
        raise RuntimeError("DATABASE_URL is not set in environment or settings.")

    url_str = str(raw_url).strip()

    if url_str.startswith("postgres://"):
        url_str = "postgresql+asyncpg://" + url_str[len("postgres://") :]
    elif url_str.startswith("postgresql://") and not url_str.startswith("postgresql+asyncpg://"):
        url_str = "postgresql+asyncpg://" + url_str[len("postgresql://") :]
    elif url_str.startswith("sqlite://") and not url_str.startswith("sqlite+aiosqlite://"):
        url_str = "sqlite+aiosqlite://" + url_str[len("sqlite://") :]

    return url_str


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
def get_async_engine() -> AsyncEngine:
    url = resolve_database_url()
    connect_args: dict = {}

    # statement_cache_size=0 is required for Supabase transaction pooler (Supavisor / port 6543)
    if "postgresql" in url and (settings.db_provider == "supabase" or ":6543" in url or "pooler.supabase.com" in url):
        connect_args["statement_cache_size"] = 0

    return create_async_engine(
        url,
        echo=False,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


@lru_cache
def get_sync_engine() -> Engine:
    url = resolve_sync_database_url()
    return create_engine(url, pool_pre_ping=True, echo=False)


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    engine = get_async_engine()
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an AsyncSession per request.

    Note: Does not autocommit on exit. Routes performing mutations
    must explicitly call `await session.commit()`.
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_db_context() -> AsyncGenerator[AsyncSession, None]:
    """Async context manager for background tasks, CLI and async runs."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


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
