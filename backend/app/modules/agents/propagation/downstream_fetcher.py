"""Downstream fetcher module for KOSMO propagation system.

Fetches existing generated downstream artifacts (Roadmap, Specs) for a project.
"""

from typing import Any

from app.db.supabase import get_supabase_admin_client, get_supabase_user_client


def _get_db(access_token: str):
    try:
        return get_supabase_admin_client()
    except Exception:
        return get_supabase_user_client(access_token)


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
) -> list[dict[str, Any]]:
    """Fetch generated downstream documents (Roadmap, Specs) for the given project.

    Only returns artifacts that exist in DB with real content.
    For source_doc_key in ("brief", "discovery"):
      - Roadmap Maestro (doc_key="roadmap", spec_id=None)
      - Especificaciones de Módulos (doc_key="specs", spec_id=None)
    For source_doc_key == "roadmap":
      - Especificaciones de Módulos (doc_key="specs", spec_id=None)
    """
    dk = source_doc_key.lower()
    if dk not in ("brief", "discovery", "roadmap"):
        return []

    db = _get_db(access_token)
    downstream_list: list[dict[str, Any]] = []

    # Fetch project name for consistent document headers
    proj_name = ""
    try:
        p_res = db.table("projects").select("name").eq("id", project_id).execute()
        if p_res and p_res.data:
            proj_name = str(p_res.data[0].get("name", "")).strip()
    except Exception:
        pass

    # 1. Fetch documents from DB
    docs_by_key_and_spec: dict[tuple[str, str | None], str] = {}
    try:
        d_res = (
            db.table("documents")
            .select("doc_key, spec_id, content")
            .eq("project_id", project_id)
            .execute()
        )
        if d_res and d_res.data:
            for row in d_res.data:
                k = row.get("doc_key")
                s = row.get("spec_id")
                c = row.get("content", "")
                if c and c.strip():
                    docs_by_key_and_spec[(k, s)] = c
    except Exception as e:
        print(f"[fetch_downstream_generated_artifacts] Error fetching docs: {e}")

    # 2. Fetch specs list from DB
    specs_from_db: list[dict[str, Any]] = []
    try:
        s_res = db.table("specs").select("id, name, description, dependencies").eq("project_id", project_id).order("position").execute()
        if s_res and s_res.data:
            specs_from_db = s_res.data
    except Exception as e:
        print(f"[fetch_downstream_generated_artifacts] Error fetching specs table: {e}")

    id_name_map = {str(s["id"]): str(s["name"]) for s in specs_from_db if s.get("id") and s.get("name")}

    # 3. Add Roadmap Maestro ONLY if source is Discovery Brief
    if dk in ("brief", "discovery"):
        roadmap_content = docs_by_key_and_spec.get(("roadmap", None))
        if roadmap_content and roadmap_content.strip():
            downstream_list.append(
                {
                    "doc_key": "roadmap",
                    "spec_id": None,
                    "name": "Roadmap Maestro",
                    "content": roadmap_content.strip(),
                }
            )

    # 4. Add Specs if present (from documents table or generated from specs table)
    specs_content = docs_by_key_and_spec.get(("specs", None))

    if specs_content and specs_content.strip():
        # Clean any raw UUIDs present in documents table markdown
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
                "name": "Especificaciones de Módulos",
                "content": specs_content.strip(),
            }
        )

    return downstream_list
