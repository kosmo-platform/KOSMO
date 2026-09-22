"""Downstream fetcher module for KOSMO propagation system.

Fetches existing generated downstream artifacts (Roadmap, Specs, Overview, Requirements, Design) for a project.
"""

import logging
import uuid
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_sync_session
from app.db.supabase import get_supabase_admin_client, get_supabase_user_client
from app.modules.projects.models import Document, Project, Spec

logger = logging.getLogger(__name__)


def _get_db(access_token: str):
    from app.core.config import settings

    if settings.db_provider != "supabase" and settings.auth_provider != "supabase":
        return None
    try:
        return get_supabase_admin_client()
    except Exception:
        pass
    try:
        return get_supabase_user_client(access_token)
    except Exception:
        return None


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
        * Design (Class Diagram) of the module (doc_key="design", spec_id=source_spec_id)
    """
    dk = source_doc_key.lower()
    valid_sources = ("brief", "discovery", "roadmap", "specs", "overview", "requirements")
    if dk not in valid_sources:
        return []

    proj_name = ""
    docs_by_key_and_spec: dict[tuple[str, str | None], str] = {}
    specs_from_db: list[dict[str, Any]] = []
    downstream_list: list[dict[str, Any]] = []

    orm_loaded = False
    try:
        p_uuid = uuid.UUID(project_id)
        with get_sync_session() as session:
            p = session.get(Project, p_uuid)
            if p and p.name:
                proj_name = p.name.strip()

            stmt = select(Document.doc_key, Document.spec_id, Document.content).where(
                Document.project_id == p_uuid
            )
            if source_spec_id and dk in ("overview", "requirements"):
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
            orm_loaded = True
    except (SQLAlchemyError, ValueError) as exc:
        logger.warning("[fetch_downstream_generated_artifacts] ORM fetch failed, falling back to PostgREST: %s", exc)
        orm_loaded = False

    if not orm_loaded:
        db = _get_db(access_token)
        if db:
            try:
                p_res = db.table("projects").select("name").eq("id", project_id).execute()
                if p_res and p_res.data:
                    proj_name = str(p_res.data[0].get("name", "")).strip()
            except Exception:
                pass

            try:
                query = db.table("documents").select("doc_key, spec_id, content").eq("project_id", project_id)
                if source_spec_id and dk in ("overview", "requirements"):
                    query = query.or_(f"spec_id.eq.{source_spec_id},spec_id.is.null")
                d_res = query.execute()
                if d_res and d_res.data:
                    for row in d_res.data:
                        k = row.get("doc_key")
                        s = row.get("spec_id")
                        c = row.get("content", "")
                        if c and c.strip():
                            docs_by_key_and_spec[(k, s)] = c
            except Exception as e:
                logger.error("[fetch_downstream_generated_artifacts] Error fetching docs: %s", e)

            try:
                s_res = (
                    db.table("specs")
                    .select("id, name, description, dependencies")
                    .eq("project_id", project_id)
                    .order("position")
                    .execute()
                )
                if s_res and s_res.data:
                    specs_from_db = s_res.data
            except Exception as e:
                logger.error("[fetch_downstream_generated_artifacts] Error fetching specs table: %s", e)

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

    # Case E: Source is Requirements -> Fetch Design for the spec
    if dk == "requirements":
        target_specs = (
            [s for s in specs_from_db if str(s["id"]) == str(source_spec_id)]
            if source_spec_id
            else specs_from_db
        )
        for s in target_specs:
            s_id = str(s["id"])
            s_name = str(s.get("name", f"Módulo {s_id[:6]}"))
            design_content = docs_by_key_and_spec.get(("design", s_id))
            if design_content and design_content.strip():
                downstream_list.append(
                    {
                        "doc_key": "design",
                        "spec_id": s_id,
                        "spec_name": s_name,
                        "name": f"Diseño: {s_name}",
                        "content": design_content.strip(),
                    }
                )

    return downstream_list
