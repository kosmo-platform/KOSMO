"""Synchronized document and project context persistence helpers for KOSMO agents."""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.codegen.db_profiles import build_default_steering_markdown
from app.modules.projects.models import Document, Spec

logger = logging.getLogger(__name__)


def _save_document(
    project_id: str,
    doc_key: str,
    content: str,
    spec_id: str | None = None,
) -> None:
    """Atomic save/update of a document using SQLAlchemy sync session."""
    try:
        project_uuid = uuid.UUID(str(project_id))
        spec_uuid = uuid.UUID(str(spec_id)) if spec_id else None
    except (ValueError, TypeError):
        return

    try:
        with get_sync_session() as session:
            document_query = select(Document).where(
                Document.project_id == project_uuid,
                Document.doc_key == doc_key,
            )
            if spec_uuid:
                document_query = document_query.where(Document.spec_id == spec_uuid)
            else:
                document_query = document_query.where(Document.spec_id.is_(None))

            document_row = session.execute(document_query).scalar_one_or_none()
            if document_row:
                document_row.content = content
                document_row.generated = True
                document_row.updated_at = datetime.now(UTC)
            else:
                document_row = Document(
                    project_id=project_uuid,
                    spec_id=spec_uuid,
                    doc_key=doc_key,
                    content=content,
                    generated=True,
                )
                session.add(document_row)
    except Exception as exc:
        logger.warning("Could not save document via ORM: %s", exc)


def _read_document(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
) -> str | None:
    """Reads document content using SQLAlchemy sync session."""
    try:
        project_uuid = uuid.UUID(str(project_id))
        spec_uuid = uuid.UUID(str(spec_id)) if spec_id else None
    except (ValueError, TypeError):
        return None

    try:
        with get_sync_session() as session:
            document_query = select(Document.content).where(
                Document.project_id == project_uuid,
                Document.doc_key == doc_key,
            )
            if spec_uuid:
                document_query = document_query.where(Document.spec_id == spec_uuid)
            else:
                document_query = document_query.where(Document.spec_id.is_(None))

            return session.execute(document_query).scalar_one_or_none()
    except Exception as exc:
        logger.debug("Could not read document via ORM: %s", exc)
        return None


def get_default_steering(db_engine: str | None = None) -> str:
    """Construye la constitución técnica por defecto acorde a ``CODEGEN_DB_ENGINE``."""
    return build_default_steering_markdown(db_engine)


DEFAULT_STEERING = get_default_steering()


def fetch_accumulated_project_context(project_id: str, current_spec_id: str | None = None) -> str:
    """Fetch accumulated context of all completed specs in the project (having a design_doc or design)."""
    try:
        project_uuid = uuid.UUID(str(project_id))
        current_spec_uuid = uuid.UUID(str(current_spec_id)) if current_spec_id else None

        with get_sync_session() as session:
            specs_query = select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
            specs = session.scalars(specs_query).all()
            if not specs:
                return ""

            docs = session.scalars(
                select(Document).where(
                    Document.project_id == project_uuid,
                    Document.doc_key.in_(["overview", "requirements", "design_doc", "design"]),
                )
            ).all()

            documents_by_spec_id: dict[uuid.UUID, dict[str, str]] = {}
            for document_entry in docs:
                if document_entry.spec_id:
                    documents_by_spec_id.setdefault(document_entry.spec_id, {})[
                        document_entry.doc_key
                    ] = document_entry.content or ""

            completed_specs_blocks = []
            for spec in specs:
                if current_spec_uuid and spec.id == current_spec_uuid:
                    continue

                spec_documents = documents_by_spec_id.get(spec.id, {})
                design_doc = spec_documents.get("design_doc", "").strip()
                design_uml = spec_documents.get("design", "").strip()

                if not design_doc and not design_uml:
                    continue

                spec_name = spec.name or "Unnamed Spec"
                spec_desc = spec.description or ""
                overview = spec_documents.get("overview", "")
                reqs = spec_documents.get("requirements", "")

                block = f"### SPEC: {spec_name} (ID: {spec.id})\n"
                if spec_desc:
                    block += f"**Description**: {spec_desc}\n"
                if overview:
                    block += f"**Overview**: {overview[:800]}\n"
                if reqs:
                    block += f"**Requirements (EARS)**:\n{reqs[:1000]}\n"
                if design_doc:
                    block += f"**Architecture & Directory (design.md)**:\n{design_doc[:2500]}\n"
                if design_uml:
                    block += f"**Domain Model (UML)**:\n{design_uml[:1500]}\n"

                completed_specs_blocks.append(block)

            if not completed_specs_blocks:
                return ""

            return (
                "=== ACCUMULATED PROJECT ARCHITECTURE & COMPLETED SPECS ===\n\n"
                + "\n---\n\n".join(completed_specs_blocks)
            )
    except Exception as e:
        logger.error("Error fetching accumulated project context: %s", e)
        return ""
