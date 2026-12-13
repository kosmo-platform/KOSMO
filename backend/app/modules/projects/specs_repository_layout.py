"""Canónica única para el layout de carpetas `specs/` en repositorios Git y workspaces."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

PROJECT_ROOT_SPEC_FILES: dict[str, str] = {
    "brief": "specs/project/brief.md",
    "roadmap": "specs/project/roadmap.md",
    "steering": "specs/project/steering.md",
}

PROJECT_ROOT_PATH_TO_DOCUMENT_KEY: dict[str, str] = {
    path: doc_key for doc_key, path in PROJECT_ROOT_SPEC_FILES.items()
}

SPEC_DIRECTORY_FILES: dict[str, str] = {
    "overview": "overview.md",
    "requirements": "requirements.md",
    "design": "design.json",
    "design_files": "design_files.md",
    "tasks": "tasks.md",
    "tasks_json": "tasks.json",
    "design_doc": "design_doc.md",
    "design_research": "design_research.md",
    "design_review": "design_review.md",
}

SPEC_FILENAME_TO_DOCUMENT_KEY: dict[str, str] = {
    filename: doc_key
    for doc_key, filename in SPEC_DIRECTORY_FILES.items()
    if doc_key != "tasks_json"
}

_PROJECT_ROOT_REGEX = re.compile(r"^specs/project/(.+)\.md$")
_SPEC_FILE_REGEX = re.compile(r"^specs/([^/]+)/(.+\.(?:md|json))$")


@dataclass(frozen=True)
class RepoDocumentTarget:
    document_key: str
    specification_id: str | None


def build_specs_manifest_payload(
    specs: list[dict[str, Any]],
    implemented_spec_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Construye el manifiesto JSON oficial en `specs/project/manifest.json`."""
    implemented = implemented_spec_ids or set()
    return {
        "specs": [
            {
                "id": spec_entry.get("id"),
                "name": spec_entry.get("name"),
                "position": spec_entry.get("position", spec_index),
                "dependencies": spec_entry.get("dependencies") or [],
                "implemented": (str(spec_entry.get("id")) in implemented),
            }
            for spec_index, spec_entry in enumerate(specs)
        ]
    }


def build_project_specs_files(
    documents: list[dict[str, Any]],
    specs: list[dict[str, Any]],
    implemented_spec_ids: set[str] | None = None,
) -> list[dict[str, str]]:
    """Serializa los documentos SDD y el manifiesto según el layout canónico `specs/`."""
    entries: list[dict[str, str]] = []
    computed_implemented: set[str] = set(implemented_spec_ids or set())

    for document in documents:
        doc_key = str(document.get("doc_key") or "")
        spec_id = document.get("spec_id")
        if doc_key == "code" and document.get("generated") and spec_id:
            computed_implemented.add(str(spec_id))

        content = document.get("content")
        if not content or not str(content).strip():
            continue

        if spec_id is None:
            path = PROJECT_ROOT_SPEC_FILES.get(doc_key)
            if path:
                entries.append({"path": path, "content": str(content)})
            continue

        filename = SPEC_DIRECTORY_FILES.get(doc_key)
        if filename:
            entries.append({"path": f"specs/{spec_id}/{filename}", "content": str(content)})

    if specs:
        manifest_payload = build_specs_manifest_payload(specs, computed_implemented)
        entries.append(
            {
                "path": "specs/project/manifest.json",
                "content": json.dumps(manifest_payload, indent=2, ensure_ascii=False),
            }
        )

    return sorted(entries, key=lambda file_entry: file_entry["path"])


def resolve_document_from_repo_path(repository_path: str) -> RepoDocumentTarget | None:
    """Resuelve `(document_key, specification_id)` para una ruta dentro de `specs/`."""
    if _PROJECT_ROOT_REGEX.match(repository_path):
        document_key = PROJECT_ROOT_PATH_TO_DOCUMENT_KEY.get(repository_path)
        if document_key:
            return RepoDocumentTarget(document_key=document_key, specification_id=None)
        return None

    spec_match = _SPEC_FILE_REGEX.match(repository_path)
    if spec_match:
        specification_id, filename = spec_match.group(1), spec_match.group(2)
        if specification_id == "project":
            return None
        document_key = SPEC_FILENAME_TO_DOCUMENT_KEY.get(filename)
        if document_key:
            return RepoDocumentTarget(
                document_key=document_key,
                specification_id=specification_id,
            )

    return None
