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
    """
    dk = source_doc_key.lower()
    if dk not in ("brief", "discovery"):
        return []

    db = _get_db(access_token)
    downstream_list: list[dict[str, Any]] = []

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

    # 2. Fetch specs list from DB if specs doc is missing
    specs_from_db: list[dict[str, Any]] = []
    try:
        s_res = db.table("specs").select("id, name, description, dependencies").eq("project_id", project_id).execute()
        if s_res and s_res.data:
            specs_from_db = s_res.data
    except Exception as e:
        print(f"[fetch_downstream_generated_artifacts] Error fetching specs table: {e}")

    # 3. Add Roadmap Maestro if present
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
    if not specs_content and specs_from_db:
        lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"]
        for idx, s in enumerate(specs_from_db, start=1):
            deps = s.get("dependencies", "Ninguna")
            deps_str = ", ".join(deps) if isinstance(deps, list) else (str(deps) if deps else "Ninguna")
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
