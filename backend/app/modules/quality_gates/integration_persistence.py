"""Shared LLM document integration and conditional persistence helpers for Quality Gates."""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.agents.common.content_sanitizers import extract_response_text
from app.modules.projects.models import Document
from app.modules.quality_gates.utils import clean_integrated_document


def invoke_document_integration_llm(
    *,
    access_token: str,
    user_id: str,
    project_id: str,
    raw_doc_key: str,
    normalized_doc_key: str,
    content_language: str,
    provider: str,
    model_name: str,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    telemetry_stage: str,
    agent_role: str,
    current_content: str,
    failure_detail: str,
    resolve_model_fn: Callable[[str, str, str], Any],
    wrap_model_for_language_fn: Callable[..., Any],
    log_token_usage_fn: Callable[..., Any] | None = None,
    use_named_usage_args: bool = False,
) -> str:
    """Invokes the configured LLM to integrate remediations and validates output quality."""
    try:
        resolved_model = wrap_model_for_language_fn(
            resolve_model_fn(provider, model_name, api_key),
            project_id,
            raw_doc_key,
            language=content_language,
        )
        model_response = resolved_model.invoke(
            [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
        )

        if user_id and log_token_usage_fn is not None:
            if use_named_usage_args:
                log_token_usage_fn(
                    project_id=project_id,
                    user_id=user_id,
                    access_token=access_token,
                    provider=provider,
                    model_name=model_name,
                    stage=telemetry_stage,
                    prompt_text=user_prompt,
                    res_ai_message=model_response,
                    agent_role=agent_role,
                )
            else:
                log_token_usage_fn(
                    project_id,
                    user_id,
                    access_token,
                    provider,
                    model_name,
                    telemetry_stage,
                    user_prompt,
                    model_response,
                    agent_role=agent_role,
                )

        raw_response_text = extract_response_text(model_response)
        integrated_document = clean_integrated_document(
            raw_response_text, normalized_doc_key, current_content
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=failure_detail) from exc

    if not integrated_document or len(integrated_document) <= 50:
        raise HTTPException(status_code=502, detail=failure_detail)

    return integrated_document


def save_integrated_document_if_unchanged(
    session: Session,
    *,
    project_uuid: uuid.UUID,
    spec_uuid: uuid.UUID | None,
    normalized_doc_key: str,
    original_content: str,
    updated_content: str,
) -> None:
    """Persists the integrated document only if no concurrent edit changed `original_content`."""
    document_query = select(Document).where(
        Document.project_id == project_uuid,
        Document.doc_key == normalized_doc_key,
    )
    if spec_uuid:
        document_query = document_query.where(Document.spec_id == spec_uuid)
    else:
        document_query = document_query.where(Document.spec_id.is_(None))

    existing_document = session.execute(document_query).scalar_one_or_none()
    if existing_document and existing_document.content != original_content:
        raise HTTPException(status_code=409, detail="document_changed")

    if existing_document:
        existing_document.content = updated_content
        existing_document.generated = True
        existing_document.updated_at = datetime.now(UTC)
    else:
        session.add(
            Document(
                project_id=project_uuid,
                spec_id=spec_uuid,
                doc_key=normalized_doc_key,
                content=updated_content,
                generated=True,
            )
        )
