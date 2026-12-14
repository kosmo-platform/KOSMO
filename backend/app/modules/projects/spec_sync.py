"""Synchronize accepted Specs documents without reassigning existing identities."""

import json
import re
import uuid
from html.parser import HTMLParser

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.external_services import is_empty_dependency_label
from app.modules.projects.models import Document, Project, Spec, SpecDependency


class _SpecsHTML(HTMLParser):
    """Extract the headings/lists that the review editor serializes as HTML."""

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n" + "#" * int(tag[1]) + " ")
        elif tag in {"li", "p", "br"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if re.fullmatch(r"h[1-6]", tag) or tag in {"li", "p"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def parse_specs_document(content: str) -> list[dict]:
    """Accept complete JSON, Markdown, or the diff editor's HTML. Never repair JSON."""
    text = content.strip()
    text = re.sub(r"^```(?:json|markdown|md)?\s*\n([\s\S]*?)\n```$", r"\1", text)
    if text.startswith(("[", "{")):
        try:
            rows = json.loads(text)
        except ValueError:
            raise HTTPException(422, detail="specs_document_invalid") from None
        if isinstance(rows, dict):
            rows = rows.get("specs")
        if not isinstance(rows, list) or not rows:
            raise HTTPException(422, detail="specs_document_invalid")
        return rows
    if re.search(r"<h[1-6]\b", text, re.I):
        parser = _SpecsHTML()
        parser.feed(text)
        text = "".join(parser.parts)

    rows: list[dict] = []
    current = None
    mode = "description"
    for line in text.splitlines():
        heading = re.match(r"^\s*(#{2,4})\s+(?:(\d+)[.)-]\s*)?(.+?)\s*#*\s*$", line)
        if heading:
            title = heading[3].strip().strip("*")
            # Numbered module headings or unnumbered third-level headings.
            if heading[2] or len(heading[1]) >= 3:
                current = {"name": title, "description": "", "dependencies": ""}
                rows.append(current)
                mode = "description"
            else:
                current = None
            continue
        if current is None or not line.strip():
            continue
        clean = re.sub(r"^\s*[-*+]\s+", "", line.strip()).replace("**", "")
        field = re.match(
            r"^(Descripción|Description|Dependencias|Dependencies)\s*:\s*(.*)$", clean, re.I
        )
        if field:
            mode = "dependencies" if field[1].lower().startswith("depend") else "description"
            clean = field[2]
        current[mode] = (current[mode] + " " + clean).strip()
    if not rows or any(not row.get("name") for row in rows):
        raise HTTPException(422, detail="specs_document_invalid")
    return rows


def _key(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().strip("*` ").rstrip(".")).casefold()


def reconcile_specs(
    session: Session, project: Project, rows: list[dict], *, prune: bool = True
) -> list[Spec]:
    """Match by ID or canonical/translated name, never by list position.

    The caller owns the transaction, so the document and relational list commit together.
    """
    if (
        not rows
        or len(rows) > 200
        or any(
            not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"].strip()
            for row in rows
        )
    ):
        raise HTTPException(422, detail="specs_document_invalid")
    existing = list(
        session.scalars(select(Spec).where(Spec.project_id == project.id).order_by(Spec.position))
    )
    aliases: dict[str, Spec] = {}
    by_id = {str(existing_spec.id): existing_spec for existing_spec in existing}
    for spec in existing:
        for name in [spec.name, *(spec.localized_names or {}).values()]:
            aliases[_key(name)] = spec
    processed: set[uuid.UUID] = set()
    result: list[Spec] = []
    for position, row in enumerate(rows):
        name = str(row["name"]).strip()
        if row.get("id") and str(row["id"]) not in by_id:
            raise HTTPException(422, detail="specs_document_invalid")
        spec = by_id.get(str(row.get("id", ""))) or aliases.get(_key(name))
        if spec is None:
            spec = Spec(project_id=project.id, name=name)
            session.add(spec)
            session.flush()
        if spec.id in processed:
            raise HTTPException(422, detail="specs_document_invalid")
        processed.add(spec.id)
        # A translated presentation label must not rename codegen's canonical identity.
        labels = dict(spec.localized_names or {})
        if name != spec.name or not labels.get(project.content_language):
            labels[project.content_language] = name
        spec.localized_names = labels
        spec.description = str(row.get("description", "")).strip()
        spec.position = position
        result.append(spec)
        aliases[_key(name)] = spec
        aliases[_key(str(spec.id))] = spec

    graph: dict[uuid.UUID, set[uuid.UUID]] = {}
    for spec, row in zip(result, rows, strict=True):
        raw = row.get("dependencies") or []
        entries = raw if isinstance(raw, list) else [str(raw)]
        deps: set[uuid.UUID] = set()
        for entry in entries:
            value = _key(str(entry))
            value_without_notes = _key(re.sub(r"\([^)]*\)", "", value))
            if is_empty_dependency_label(value) or is_empty_dependency_label(value_without_notes):
                continue
            dependency = aliases.get(value) or aliases.get(value_without_notes) or by_id.get(str(entry))
            if dependency:
                deps.add(dependency.id)
                continue
            # Markdown uses comma-separated names, which may themselves contain commas.
            # Match complete known labels first, using word boundaries, longest first,
            # allowing optional parenthetical explanatory notes attached to a valid match.
            remaining = value
            matched_in_entry = False
            for label in sorted(aliases, key=len, reverse=True):
                pattern = r"(?<!\w)" + re.escape(label) + r"(?!\w)(?:\s*\([^)]*\))*"
                if re.search(pattern, remaining):
                    deps.add(aliases[label].id)
                    matched_in_entry = True
                    remaining = re.sub(pattern, "", remaining)
            if matched_in_entry:
                # Strip trailing group notes (e.g., "Mod A, Mod B (ambos para eventos)")
                remaining = re.sub(r"\([^)]*\)", "", remaining)
            if re.sub(r"[\s,;.\[\]()]+|\b(?:and|y)\b", "", remaining):
                raise HTTPException(422, detail="specs_dependencies_invalid")
        if spec.id in deps or any(dep_id not in processed for dep_id in deps):
            raise HTTPException(422, detail="specs_dependencies_invalid")
        graph[spec.id] = deps

    visiting: set[uuid.UUID] = set()
    visited: set[uuid.UUID] = set()

    def visit(sid):
        if sid in visiting:
            raise HTTPException(422, detail="specs_dependencies_invalid")
        if sid in visited:
            return
        visiting.add(sid)
        for parent in graph.get(sid, set()):
            visit(parent)
        visiting.remove(sid)
        visited.add(sid)

    for sid in graph:
        visit(sid)

    # Stable dependency ordering, with the document order as the tie-breaker.
    # Codegen always sees upstream specifications before their dependents.
    pending = list(result)
    result = []
    ordered_ids: set[uuid.UUID] = set()
    while pending:
        spec = next(candidate for candidate in pending if graph[candidate.id] <= ordered_ids)
        spec.position = len(result)
        result.append(spec)
        ordered_ids.add(spec.id)
        pending.remove(spec)

    if prune:
        for old in existing:
            if old.id not in processed:
                # Never silently cascade-delete documents/code from a missing heading.
                has_document = session.scalar(
                    select(Document.id).where(Document.spec_id == old.id).limit(1)
                )
                if has_document:
                    raise HTTPException(409, detail="specs_removal_has_documents")
                session.execute(
                    delete(SpecDependency).where(
                        (SpecDependency.spec_id == old.id)
                        | (SpecDependency.depends_on_spec_id == old.id)
                    )
                )
                session.delete(old)
    for sid, deps in graph.items():
        session.execute(delete(SpecDependency).where(SpecDependency.spec_id == sid))
        for parent in deps:
            session.add(SpecDependency(spec_id=sid, depends_on_spec_id=parent))
    session.flush()
    for spec in result:
        session.expire(spec, ["dependencies"])
    return result
