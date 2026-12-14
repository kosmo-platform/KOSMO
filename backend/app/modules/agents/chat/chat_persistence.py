import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_sync_session
from app.modules.agents.models import ChatMessage

logger = logging.getLogger(__name__)


def save_chat_message_to_db(
    project_id: str,
    user_id: str,
    doc_key: str,
    spec_id: str | None,
    role: str,
    agent_name: str | None,
    message_text: str,
    proposal_json: dict | None = None,
) -> dict | None:
    try:
        project_uuid = uuid.UUID(project_id)
        user_uuid = uuid.UUID(user_id)
        spec_uuid = uuid.UUID(spec_id) if spec_id else None
        normalized_doc_key = "brief" if doc_key in ("brief", "discovery", "") else doc_key
        proposal_status = str(proposal_json.get("status") or "pending") if proposal_json else None
        if proposal_status not in ("pending", "applied", "discarded"):
            proposal_status = "pending" if proposal_json else None
        with get_sync_session() as session:
            chat_record = ChatMessage(
                project_id=project_uuid,
                user_id=user_uuid,
                doc_key=normalized_doc_key,
                spec_id=spec_uuid,
                role=role,
                agent_name=agent_name,
                message_text=message_text,
                proposal_json=proposal_json,
                proposal_status=proposal_status,
            )
            session.add(chat_record)
            session.flush()
            return {
                "id": str(chat_record.id),
                "project_id": str(chat_record.project_id),
                "user_id": str(chat_record.user_id),
                "doc_key": chat_record.doc_key,
                "spec_id": str(chat_record.spec_id) if chat_record.spec_id else None,
                "role": chat_record.role,
                "agent_name": chat_record.agent_name,
                "message_text": chat_record.message_text,
                "proposal_json": chat_record.proposal_json,
                "proposal_status": chat_record.proposal_status,
                "created_at": str(chat_record.created_at),
            }
    except Exception as error:
        logger.error("[save_chat_message_to_db] Error saving message: %s", error)
    return None


def get_chat_history_from_db(
    project_id: str,
    doc_key: str = "brief",
    spec_id: str | None = None,
) -> list[dict]:
    try:
        project_uuid = uuid.UUID(project_id)
        spec_uuid = uuid.UUID(spec_id) if spec_id else None
        normalized_doc_key = "brief" if doc_key in ("brief", "discovery", "") else doc_key
        with get_sync_session() as session:
            doc_key_filter = (
                ChatMessage.doc_key.in_(["brief", "discovery"])
                if normalized_doc_key == "brief"
                else ChatMessage.doc_key == normalized_doc_key
            )
            statement = select(ChatMessage).where(
                ChatMessage.project_id == project_uuid,
                doc_key_filter,
            )
            if spec_uuid:
                statement = statement.where(ChatMessage.spec_id == spec_uuid)
            else:
                statement = statement.where(ChatMessage.spec_id.is_(None))
            statement = statement.order_by(ChatMessage.created_at.asc())
            rows = list(session.execute(statement).scalars().all())
            return [
                {
                    "id": str(message_row.id),
                    "project_id": str(message_row.project_id),
                    "user_id": str(message_row.user_id),
                    "doc_key": message_row.doc_key,
                    "spec_id": str(message_row.spec_id) if message_row.spec_id else None,
                    "role": message_row.role,
                    "agent_name": message_row.agent_name,
                    "message_text": message_row.message_text,
                    "proposal_json": message_row.proposal_json,
                    "proposal_status": message_row.proposal_status,
                    "created_at": str(message_row.created_at),
                }
                for message_row in rows
            ]
    except Exception as error:
        logger.error("[get_chat_history_from_db] Error fetching chat history: %s", error)
    return []


class ProposalStatusConflictError(Exception):
    """Raised when attempting to change an already finalized proposal status."""


def apply_chat_message_proposal_status_in_session(
    session: Session,
    message_id: str,
    status: str,
    user_id: str = "",
    project_id: str | None = None,
) -> dict | None:
    """Actualiza el estado de una propuesta dentro de una sesión SQLAlchemy abierta."""
    message_uuid = uuid.UUID(message_id)
    user_uuid = uuid.UUID(user_id) if user_id else None
    project_uuid = uuid.UUID(project_id) if project_id else None
    message_record = session.get(ChatMessage, message_uuid)
    if not message_record:
        return None
    if user_uuid and message_record.user_id != user_uuid:
        return None
    if project_uuid and message_record.project_id != project_uuid:
        return None
    proposal_data = dict(message_record.proposal_json or {})
    current_status = str(
        getattr(message_record, "proposal_status", None)
        or proposal_data.get("status")
        or "pending"
    )
    if current_status in ("applied", "discarded") and status != current_status:
        raise ProposalStatusConflictError(
            f"Proposal already {current_status}; cannot transition to {status!r}"
        )
    proposal_data["status"] = status
    message_record.proposal_json = proposal_data
    if hasattr(message_record, "proposal_status"):
        message_record.proposal_status = status
    session.flush()
    return {
        "id": str(message_record.id),
        "project_id": str(message_record.project_id),
        "user_id": str(message_record.user_id),
        "doc_key": message_record.doc_key,
        "spec_id": str(message_record.spec_id) if message_record.spec_id else None,
        "role": message_record.role,
        "agent_name": message_record.agent_name,
        "message_text": message_record.message_text,
        "proposal_json": message_record.proposal_json,
        "proposal_status": getattr(message_record, "proposal_status", status),
        "created_at": str(message_record.created_at),
    }


def update_chat_message_proposal_status(
    message_id: str,
    status: str,
    user_id: str = "",
    project_id: str | None = None,
) -> dict | None:
    try:
        with get_sync_session() as session:
            return apply_chat_message_proposal_status_in_session(
                session,
                message_id,
                status,
                user_id=user_id,
                project_id=project_id,
            )
    except ProposalStatusConflictError:
        raise
    except Exception as error:
        logger.error("[update_chat_message_proposal_status] Error updating status: %s", error)
    return None
