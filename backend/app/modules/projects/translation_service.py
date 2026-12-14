"""Translate a typed document manifest and apply the entire batch atomically."""

import asyncio
import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field

from fastapi import HTTPException
from sqlalchemy import select

from app.core.provider_catalog import LLM_PROVIDERS
from app.db.session import get_sync_session
from app.modules.agents.common.model_factory import get_chat_model
from app.modules.agents.config_service import AgentConfigService
from app.modules.agents.sdd_workflow_catalog import get_translatable_markdown_document_keys
from app.modules.agents.token_tracking_service import TokenUsageLoggerCallback
from app.modules.agents.translation_diagnostics import (
    TranslationFailureError,
    diagnostic_context,
    translation_error_code,
)
from app.modules.agents.translation_engine import translate_markdown
from app.modules.api_keys.service import ApiKeysService
from app.modules.projects.guards import assert_project_owner
from app.modules.projects.models import INTERNAL_DOCUMENT_KEYS, Document, Project, Spec

MARKDOWN_KEYS = get_translatable_markdown_document_keys()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass
class Item:
    id: str
    label: str
    content: str
    doc_key: str
    localized_names: dict[str, str] = field(default_factory=dict)

    def public(self):
        return {"id": self.id, "label": self.label, "doc_key": self.doc_key}


def manifest(project_id: str, user_id: str):
    with get_sync_session() as session:
        project = assert_project_owner(project_id, user_id, session)
        docs = list(
            session.scalars(select(Document).where(Document.project_id == project.id)).all()
        )
        specs = list(
            session.scalars(
                select(Spec).where(Spec.project_id == project.id).order_by(Spec.position)
            ).all()
        )
        names = {str(spec.id): spec.name for spec in specs}
        items = []
        if project.description and project.description.strip():
            items.append(
                Item(
                    f"project-desc:{project.id}",
                    f"{project.name} / Descripción",
                    project.description,
                    "project_description",
                )
            )
        for doc in docs:
            if doc.doc_key in INTERNAL_DOCUMENT_KEYS:
                continue
            if (
                doc.doc_key in MARKDOWN_KEYS
                and doc.generated
                and doc.content
                and doc.content.strip()
            ):
                label = f"{names.get(str(doc.spec_id), project.name)} / {doc.doc_key}"
                items.append(Item(str(doc.id), label, doc.content, doc.doc_key))
        # Specs is structured data. Translate descriptions, never IDs/names/dependencies.
        for spec in specs:
            items.append(
                Item(
                    f"spec-name:{spec.id}",
                    f"{spec.display_name(project.content_language)} / Name",
                    spec.name,
                    "spec_name",
                    dict(spec.localized_names or {}),
                )
            )
            if spec.description and spec.description.strip():
                items.append(
                    Item(f"spec:{spec.id}", f"{spec.name} / Specs", spec.description, "specs")
                )
        version = digest(
            json.dumps(
                {
                    # Token accounting updates updated_at while translating. It is not a content edit.
                    "project": [project.name, project.description, project.content_language],
                    "docs": sorted(
                        (
                            str(document.id),
                            document.doc_key,
                            str(document.spec_id),
                            document.generated,
                            str(document.updated_at),
                            digest(document.content or ""),
                        )
                        for document in docs
                    ),
                    "specs": [
                        (
                            str(spec.id),
                            spec.name,
                            spec.description,
                            spec.position,
                            str(spec.updated_at),
                            spec.localized_names,
                        )
                        for spec in specs
                    ],
                },
                ensure_ascii=False,
            )
        )
        return items, version, project.content_language, (project.name, *names.values())


def translator_config(user, project_id: str):
    cfg = (
        AgentConfigService()
        .get_or_default(user.id, project_id)
        .get("translator", {})
    )
    provider, model = cfg.get("provider"), cfg.get("model")
    if provider not in LLM_PROVIDERS or not model:
        raise HTTPException(400, detail="translation_agent_missing")
    keys = ApiKeysService().get_keys(user.id)
    if not keys.get(provider):
        raise HTTPException(400, detail="translation_key_missing")
    return provider, model, keys[provider]


def preview(project_id: str, user, target: str):
    items, version, language, names = manifest(project_id, user.id)
    try:
        translator_config(user, project_id)
        configured = True
    except HTTPException:
        configured = False

    items = pending_items(items, language, names, target)
    return {
        "items": [item.public() for item in items],
        "version": version,
        "source_language": language,
        "target_language": target,
        "configured": configured,
        "needs_translation": bool(items),
    }


def pending_items(items: list[Item], language: str, names: tuple[str, ...], target: str):
    # Stable names may remain Spanish in an English document and are not evidence
    # that its prose still needs translation.
    def prose_language(item):
        text = item.content
        for name in sorted(set(names), key=len, reverse=True):
            if name:
                text = text.replace(name, "")
        return guess_language(text)

    documents = [item for item in items if item.doc_key != "spec_name"]
    detected = {prose_language(item) for item in documents} - {None}
    translate_prose = language != target or any(lang != target for lang in detected)
    titles = [
        item
        for item in items
        if item.doc_key == "spec_name" and (
            not item.localized_names.get(target)
            or (
                item.localized_names.get(target) == item.content
                and guess_language(item.content) not in (None, target)
            )
        )
    ]
    return (documents if translate_prose else []) + titles


def guess_language(content: str) -> str | None:
    """Conservative local hint, never an LLM call or a claim of semantic detection."""
    from app.modules.agents.common.document_language import SECTION_LABELS

    text = re.sub(r"```[\s\S]*?```|`[^`]*`", "", content).lower()
    scores = [
        sum(len(re.findall(r"\b" + re.escape(label.lower()) + r"\b", text)) for label in labels)
        for labels in (SECTION_LABELS.keys(), SECTION_LABELS.values())
    ]
    if scores[0] != scores[1]:
        return "es" if scores[0] > scores[1] else "en"
    words = re.findall(r"\b\w+\b", re.sub(r"<[^>]+>", " ", text))
    spanish = sum(word in {"de", "del", "para", "los", "las", "el", "una", "que"} for word in words)
    english = sum(word in {"the", "of", "for", "and", "with", "is", "an", "that"} for word in words)
    return "es" if spanish > english + 1 else "en" if english > spanish + 1 else None


def apply_batch(
    project_id: str, user_id: str, target: str, expected: str, translations: dict[str, str]
):
    with get_sync_session() as session:
        project = assert_project_owner(project_id, user_id, session)
        # Lock the project and every original row for the final short transaction.
        session.execute(select(Project).where(Project.id == project.id).with_for_update())
        docs = list(
            session.scalars(
                select(Document).where(Document.project_id == project.id).with_for_update()
            ).all()
        )
        specs = list(
            session.scalars(
                select(Spec).where(Spec.project_id == project.id).with_for_update()
            ).all()
        )
        # Re-read the exact source manifest before any writes.
        if manifest(project_id, user_id)[1] != expected:
            raise HTTPException(409, detail="translation_source_changed")
        if f"project-desc:{project.id}" in translations:
            desc_val = str(translations[f"project-desc:{project.id}"] or "").strip()
            if len(desc_val) > 2000:
                desc_val = desc_val[:2000].rstrip()
            project.description = desc_val
        for doc in docs:
            if str(doc.id) in translations:
                doc.content = translations[str(doc.id)]
        for spec in specs:
            if f"spec-name:{spec.id}" in translations:
                spec.localized_names = {
                    **(spec.localized_names or {}),
                    target: translations[f"spec-name:{spec.id}"].strip(),
                }
            if f"spec:{spec.id}" in translations:
                spec.description = translations[f"spec:{spec.id}"]
        # Keep any durable Specs JSON mirror consistent, without running spec sync.
        descriptions = {spec.name: spec.description for spec in specs}
        for doc in docs:
            if doc.doc_key == "specs" and doc.content:
                try:
                    value = json.loads(doc.content)
                except (ValueError, TypeError):
                    continue
                if isinstance(value, list):
                    for row in value:
                        if isinstance(row, dict) and row.get("name") in descriptions:
                            row["description"] = descriptions[row["name"]]
                    doc.content = json.dumps(value, ensure_ascii=False)
        project.content_language = target
        if any(not key.startswith("spec-name:") for key in translations):
            invalidate_pending_reviews(session, project.id)
        session.flush()


def invalidate_pending_reviews(session, project_id):
    """Keep review history, but prevent applying proposals based on pre-translation text."""
    from app.modules.agents.models import ChatMessage
    from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession

    keys = MARKDOWN_KEYS | {"discovery", "specs"}
    for message in session.scalars(
        select(ChatMessage).where(
            ChatMessage.project_id == project_id, ChatMessage.doc_key.in_(keys)
        )
    ):
        proposal = message.proposal_json or {}
        if proposal.get("status", "pending") == "pending" and proposal:
            message.proposal_json = {
                **proposal,
                "status": "discarded",
                "invalidated_by": "translation",
            }
            message.proposal_status = "discarded"
    for review in session.scalars(
        select(ClarifySession).where(
            ClarifySession.project_id == project_id, ClarifySession.doc_key.in_(keys)
        )
    ):
        review.status = "cancelled"
    for report in session.scalars(
        select(AnalysisReport).where(
            AnalysisReport.project_id == project_id, AnalysisReport.doc_key.in_(keys)
        )
    ):
        report.metrics = {**(report.metrics or {}), "translation_stale": True}
    for checklist in session.scalars(
        select(Checklist).where(Checklist.project_id == project_id, Checklist.doc_key.in_(keys))
    ):
        checklist.items = [{**item, "_translation_stale": True} for item in (checklist.items or [])]


async def translate_project(project_id: str, user, target: str, expected: str, emit):
    from app.modules.codegen.service import CodegenService

    if CodegenService.get_active_generation(project_id):
        raise HTTPException(409, detail="translation_project_busy")
    items, version, language, names = await asyncio.to_thread(manifest, project_id, user.id)
    items = pending_items(items, language, names, target)
    if version != expected:
        raise HTTPException(409, detail="translation_source_changed")
    emit("inventory", {"items": [item.public() for item in items]})
    translations = {}
    if items:
        provider, model_name, key = await asyncio.to_thread(translator_config, user, project_id)
        model = await asyncio.to_thread(
            get_chat_model, provider, model_name, key, 120, 1
        )
        slots = asyncio.Semaphore(3)

        async def translate(item):
            async with slots:
                diagnostics = diagnostic_context(
                    uuid.uuid4().hex[:12],
                    item.id,
                    item.doc_key,
                    provider,
                    model_name,
                )
                emit("document", {"id": item.id, "status": "running"})
                tracker = TokenUsageLoggerCallback(
                    project_id=project_id,
                    user_id=user.id,
                    feature="translation",
                    stage=item.doc_key,
                    agent_role="Traductor",
                    provider=provider,
                    model=model_name,
                )
                try:
                    translations[item.id] = await translate_markdown(
                        model,
                        item.content,
                        target,
                        () if item.doc_key == "spec_name" else names,
                        [tracker],
                        diagnostics=diagnostics,
                    )
                except Exception as error:
                    emit("document", {"id": item.id, "status": "error"})
                    raise TranslationFailureError(
                        translation_error_code(error), diagnostics
                    ) from error
                emit("document", {"id": item.id, "status": "ready"})

        tasks = [asyncio.create_task(translate(item)) for item in items]
        try:
            # Requests retain provider timeouts, while large projects may need
            # more than ten minutes across their sequential document fragments.
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    if CodegenService.get_active_generation(project_id):
        raise HTTPException(409, detail="translation_project_busy")
    emit("saving", {})
    await asyncio.to_thread(apply_batch, project_id, user.id, target, version, translations)
    emit("complete", {"language": target, "count": len(items)})
