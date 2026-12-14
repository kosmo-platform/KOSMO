"""
SQLAlchemy Base Declarative Model for KOSMO.
Shared across all feature modules.
"""
from sqlalchemy import MetaData
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.sql.functions import GenericFunction

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
}


class TrimText(GenericFunction):
    """Cross-dialect TRIM: compiles to btrim() on Postgres (matching pg_get_indexdef) and trim() on SQLite."""

    inherit_cache = True


@compiles(TrimText, "postgresql")
def _compile_trim_text_postgres(element, compiler, **kw):
    return f"btrim({compiler.process(element.clauses, **kw)})"


@compiles(TrimText)
def _compile_trim_text_default(element, compiler, **kw):
    return f"trim({compiler.process(element.clauses, **kw)})"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
