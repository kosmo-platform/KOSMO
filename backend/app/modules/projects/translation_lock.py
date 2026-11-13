"""Cross-worker translation reservation using a session-scoped PostgreSQL advisory lock."""

import hashlib
import uuid
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy import func, select

from app.db.session import get_sync_engine


def lock_key(project_id: str) -> int:
    try:
        normalized = str(uuid.UUID(str(project_id).strip()))
    except (ValueError, TypeError, AttributeError):
        normalized = str(project_id)
    return int.from_bytes(
        hashlib.blake2b(f"kosmo-translation:{normalized}".encode(), digest_size=8).digest(),
        "big",
        signed=True,
    )


@contextmanager
def reserve_translation(project_id: str):
    # AUTOCOMMIT: no database transaction remains open during LLM calls.
    with get_sync_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        key = lock_key(project_id)
        acquired = connection.scalar(select(func.pg_try_advisory_lock(key)))
        if not acquired:
            raise HTTPException(409, detail="translation_busy")
        try:
            yield
        finally:
            connection.execute(select(func.pg_advisory_unlock(key)))


def assert_translation_idle(project_id: str):
    with reserve_translation(project_id):
        pass
