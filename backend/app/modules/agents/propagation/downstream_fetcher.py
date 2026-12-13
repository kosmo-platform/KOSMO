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
    access_token: str,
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
    dk = source_doc_key.lower()
    valid_sources = ("brief", "discovery", "roadmap", "specs", "overview", "requirements")
    if dk not in valid_sources:
        return []

    proj_name = ""
    docs_by_key_and_spec: dict[tuple[str, str | None], str] = {}
    specs_from_db: list[dict[str, Any]] = []
    downstream_list: list[dict[str, Any]] = []

    try:
        p_uuid = uuid.UUID(project_id)
        with get_sync_session() as session:
            p = session.get(Project, p_uuid)
            if isinstance(getattr(p, "deleted_at", None), datetime):
                return []
            if p and p.name:
                proj_name = p.name.strip()

            stmt = select(Document.doc_key, Document.spec_id, Document.content).where(
                Document.project_id == p_uuid
            )
            if source_spec_id and dk == "overview":
                s_uuid = uuid.UUID(source_spec_id)
                stmt = stmt.where(or_(Document.spec_id == s_uuid, Document.spec_id.is_(None)))

            for k, s, c in session.execute(stmt).all():
                if c and c.strip():
                    docs_by_key_and_spec[(k, str(s) if s else None)] = c

            spec_stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
            for sp in session.execute(spec_stmt).scalars().all():
                specs_from_db.append(
                    {
                        "id": str(sp.id),
                        "name": sp.name,
                        "description": sp.description,
                        "dependencies": [str(d.id) for d in (sp.dependencies or [])],
                    }
                )
    except (SQLAlchemyError, ValueError) as exc:
        logger.warning("[fetch_downstream_generated_artifacts] ORM fetch failed: %s", exc)

    id_name_map = {str(s["id"]): str(s["name"]) for s in specs_from_db if s.get("id") and s.get("name")}

    # Case A: Source is Discovery Brief
    if dk in ("brief", "discovery"):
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
    if dk in ("brief", "discovery", "roadmap"):
        specs_content = docs_by_key_and_spec.get(("specs", None))

        if specs_content and specs_content.strip():
            specs_content = resolve_specs_dependencies_in_content(specs_content.strip(), specs_from_db)
        elif specs_from_db:
            h1_title = f"# Especificaciones del Producto: {proj_name}" if proj_name else "# Especificaciones del Producto"
            lines = [f"{h1_title}\n\n## Módulos Identificados\n"]
            for idx, s in enumerate(specs_from_db, start=1):
                deps_raw = s.get("dependencies", "Ninguna")
                if isinstance(deps_raw, list):
                    resolved_deps = [id_name_map.get(str(d), str(d)) for d in deps_raw]
                    deps_str = ", ".join(resolved_deps) if resolved_deps else "Ninguna."
                elif isinstance(deps_raw, str) and deps_raw:
                    parts = [p.strip() for p in deps_raw.split(",")]
                    deps_str = ", ".join(id_name_map.get(p, p) for p in parts)
                else:
                    deps_str = "Ninguna."

                if not deps_str.endswith("."):
                    deps_str += "."

                lines.append(
                    f"### {idx}. {s.get('name', '')}\n"
                    f"- **Descripción:** {s.get('description', '')}\n"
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
    if dk == "specs":
        for s in specs_from_db:
            s_id = str(s["id"])
            s_name = str(s.get("name", f"Módulo {s_id[:6]}"))
            overview_content = docs_by_key_and_spec.get(("overview", s_id))
            if overview_content and overview_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "overview",
                        "spec_id": s_id,
                        "spec_name": s_name,
                        "name": f"Overview: {s_name}",
                        "content": overview_content.strip(),
                    }
                )

    # Case D: Source is Overview -> Fetch Requirements for the spec
    if dk == "overview":
        target_specs = (
            [s for s in specs_from_db if str(s["id"]) == str(source_spec_id)]
            if source_spec_id
            else specs_from_db
        )
        for s in target_specs:
            s_id = str(s["id"])
            s_name = str(s.get("name", f"Módulo {s_id[:6]}"))
            reqs_content = docs_by_key_and_spec.get(("requirements", s_id))
            if reqs_content and reqs_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "requirements",
                        "spec_id": s_id,
                        "spec_name": s_name,
                        "name": f"Requerimientos: {s_name}",
                        "content": reqs_content.strip(),
                    }
                )

    # Case E: Source is Requirements -> Fetch downstream dependent specs (DAG) and module design
    if dk == "requirements" and source_spec_id:
        dependent_specs = [
            s for s in specs_from_db
            if source_spec_id in (s.get("dependencies") or [])
        ]
        for s in dependent_specs:
            s_id = str(s["id"])
            s_name = str(s.get("name", f"Área {s_id[:6]}"))
            req_content = docs_by_key_and_spec.get(("requirements", s_id))
            if req_content and req_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "requirements",
                        "spec_id": s_id,
                        "spec_name": s_name,
                        "name": f"Requisitos: {s_name}",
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
