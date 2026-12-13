"""Downstream fetcher module for KOSMO propagation system.

Fetches existing generated downstream artifacts (Roadmap, Specs, Overview, Requirements, Design) for a project.
"""

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_sync_session
from app.modules.projects.models import Document, Project, Spec

logger = logging.getLogger(__name__)


def resolve_specs_dependencies_in_content(content: str, specs_from_db: list[dict[str, Any]]) -> str:
    """Replaces raw UUIDs in dependencies markdown with human-readable module names."""
    if not content or not specs_from_db:
        return content

    id_name_map = {str(s["id"]): str(s["name"]) for s in specs_from_db if s.get("id") and s.get("name")}
    if not id_name_map:
        return content

    resolved = content
    for uuid_str, name_str in id_name_map.items():
        if uuid_str in resolved:
            resolved = resolved.replace(uuid_str, name_str)
    return resolved


def fetch_downstream_generated_artifacts(
    project_id: str,
    source_doc_key: str,
    source_spec_id: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch generated downstream documents for the given project and source phase.

    Only returns artifacts that exist in DB with real content.
    Supported cascades:
    - For source_doc_key in ("brief", "discovery"):
        * Roadmap Maestro (doc_key="roadmap", spec_id=None)
        * Especificaciones de Módulos (doc_key="specs", spec_id=None)
    - For source_doc_key == "roadmap":
        * Especificaciones de Módulos (doc_key="specs", spec_id=None)
    - For source_doc_key == "specs":
        * Overview of all generated specs (doc_key="overview", spec_id=spec_id)
    - For source_doc_key == "overview":
        * Requirements of the module (doc_key="requirements", spec_id=source_spec_id)
    - For source_doc_key == "requirements":
        * Requirements of downstream dependent specs in the DAG (doc_key="requirements", spec_id=dependent_spec_id)
    """
    normalized_doc_key = source_doc_key.lower()
    valid_sources = ("brief", "discovery", "roadmap", "specs", "overview", "requirements")
    if normalized_doc_key not in valid_sources:
        return []

    proj_name = ""
    docs_by_key_and_spec: dict[tuple[str, str | None], str] = {}
    specs_from_db: list[dict[str, Any]] = []
    downstream_list: list[dict[str, Any]] = []

    try:
        project_uuid = uuid.UUID(project_id)
        with get_sync_session() as session:
            project = session.get(Project, project_uuid)
            if isinstance(getattr(project, "deleted_at", None), datetime):
                return []
            if project and project.name:
                proj_name = project.name.strip()

            stmt = select(Document.doc_key, Document.spec_id, Document.content).where(
                Document.project_id == project_uuid
            )
            if source_spec_id and normalized_doc_key == "overview":
                spec_uuid = uuid.UUID(source_spec_id)
                stmt = stmt.where(or_(Document.spec_id == spec_uuid, Document.spec_id.is_(None)))

            for doc_key, row_spec_id, doc_content in session.execute(stmt).all():
                if doc_content and doc_content.strip():
                    docs_by_key_and_spec[(doc_key, str(row_spec_id) if row_spec_id else None)] = doc_content

            spec_stmt = select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
            for spec_record in session.execute(spec_stmt).scalars().all():
                specs_from_db.append(
                    {
                        "id": str(spec_record.id),
                        "name": spec_record.name,
                        "description": spec_record.description,
                        "dependencies": [str(dep.id) for dep in (spec_record.dependencies or [])],
                    }
                )
    except (SQLAlchemyError, ValueError) as exc:
        logger.warning("[fetch_downstream_generated_artifacts] ORM fetch failed: %s", exc)

    id_name_map = {
        str(spec_item["id"]): str(spec_item["name"])
        for spec_item in specs_from_db
        if spec_item.get("id") and spec_item.get("name")
    }

    # Case A: Source is Discovery Brief
    if normalized_doc_key in ("brief", "discovery"):
        roadmap_content = docs_by_key_and_spec.get(("roadmap", None))
        if roadmap_content and roadmap_content.strip():
            downstream_list.append(
                {
                    "doc_key": "roadmap",
                    "spec_id": None,
                    "spec_name": None,
                    "name": "Roadmap Maestro",
                    "content": roadmap_content.strip(),
                }
            )

    # Case B: Source is Discovery Brief or Roadmap -> include Specs
    if normalized_doc_key in ("brief", "discovery", "roadmap"):
        specs_content = docs_by_key_and_spec.get(("specs", None))

        if specs_content and specs_content.strip():
            specs_content = resolve_specs_dependencies_in_content(specs_content.strip(), specs_from_db)
        elif specs_from_db:
            h1_title = f"# Especificaciones del Producto: {proj_name}" if proj_name else "# Especificaciones del Producto"
            lines = [f"{h1_title}\n\n## Módulos Identificados\n"]
            for idx, spec_item in enumerate(specs_from_db, start=1):
                deps_raw = spec_item.get("dependencies", "Ninguna")
                if isinstance(deps_raw, list):
                    resolved_deps = [id_name_map.get(str(dep_id), str(dep_id)) for dep_id in deps_raw]
                    deps_str = ", ".join(resolved_deps) if resolved_deps else "Ninguna."
                elif isinstance(deps_raw, str) and deps_raw:
                    parts = [part.strip() for part in deps_raw.split(",")]
                    deps_str = ", ".join(id_name_map.get(part, part) for part in parts)
                else:
                    deps_str = "Ninguna."

                if not deps_str.endswith("."):
                    deps_str += "."

                lines.append(
                    f"### {idx}. {spec_item.get('name', '')}\n"
                    f"- **Descripción:** {spec_item.get('description', '')}\n"
                    f"- **Dependencias:** {deps_str}\n"
                )
            specs_content = "\n".join(lines)

        if specs_content and specs_content.strip():
            downstream_list.append(
                {
                    "doc_key": "specs",
                    "spec_id": None,
                    "spec_name": None,
                    "name": "Especificaciones de Módulos",
                    "content": specs_content.strip(),
                }
            )

    # Case C: Source is Specs -> Fetch Overview for all specs that have it
    if normalized_doc_key == "specs":
        for spec_item in specs_from_db:
            spec_id = str(spec_item["id"])
            spec_name = str(spec_item.get("name", f"Módulo {spec_id[:6]}"))
            overview_content = docs_by_key_and_spec.get(("overview", spec_id))
            if overview_content and overview_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "overview",
                        "spec_id": spec_id,
                        "spec_name": spec_name,
                        "name": f"Overview: {spec_name}",
                        "content": overview_content.strip(),
                    }
                )

    # Case D: Source is Overview -> Fetch Requirements for the spec
    if normalized_doc_key == "overview":
        target_specs = (
            [spec_item for spec_item in specs_from_db if str(spec_item["id"]) == str(source_spec_id)]
            if source_spec_id
            else specs_from_db
        )
        for spec_item in target_specs:
            spec_id = str(spec_item["id"])
            spec_name = str(spec_item.get("name", f"Módulo {spec_id[:6]}"))
            reqs_content = docs_by_key_and_spec.get(("requirements", spec_id))
            if reqs_content and reqs_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "requirements",
                        "spec_id": spec_id,
                        "spec_name": spec_name,
                        "name": f"Requerimientos: {spec_name}",
                        "content": reqs_content.strip(),
                    }
                )

    # Case E: Source is Requirements -> Fetch downstream dependent specs (DAG) and module design
    if normalized_doc_key == "requirements" and source_spec_id:
        dependent_specs = [
            spec_item for spec_item in specs_from_db
            if source_spec_id in (spec_item.get("dependencies") or [])
        ]
        for spec_item in dependent_specs:
            spec_id = str(spec_item["id"])
            spec_name = str(spec_item.get("name", f"Área {spec_id[:6]}"))
            req_content = docs_by_key_and_spec.get(("requirements", spec_id))
            if req_content and req_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "requirements",
                        "spec_id": spec_id,
                        "spec_name": spec_name,
                        "name": f"Requisitos: {spec_name}",
                        "content": req_content.strip(),
                    }
                )
        design_content = docs_by_key_and_spec.get(("design", str(source_spec_id)))
        if design_content and design_content.strip():
            src_name = id_name_map.get(str(source_spec_id), f"Módulo {str(source_spec_id)[:6]}")
            downstream_list.append(
                {
                    "doc_key": "design",
                    "spec_id": str(source_spec_id),
                    "spec_name": src_name,
                    "name": f"Diseño Técnico: {src_name}",
                    "content": design_content.strip(),
                }
            )

    return downstream_list
