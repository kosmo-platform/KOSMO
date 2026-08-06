from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from app.db.supabase import get_supabase_user_client
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.projects.schemas import (
    DocumentUpdateRequest,
    ProjectCreateRequest,
    ProjectListResponse,
    ProjectResponse,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=ProjectListResponse)
def list_projects(current_user: CurrentUser = Depends(get_current_user)) -> ProjectListResponse:
    return ProjectListResponse(items=ProjectService().list_projects(current_user))


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(
    payload: ProjectCreateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ProjectResponse:
    return ProjectService().create_project(payload, current_user)


@router.get("/{project_id}/documents")
def list_documents(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get all documents for a project to check generated status."""
    client = get_supabase_user_client(current_user.access_token)
    result = (
        client.table("documents")
        .select("doc_key,spec_id,generated")
        .eq("project_id", project_id)
        .execute()
    )
    if result and result.data:
        return result.data
    return []


@router.get("/{project_id}/documents/{doc_key}")
def get_document(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get a document. If spec_id is provided, gets the spec-level document (e.g. requirements), otherwise gets project-level document (e.g. brief)."""
    client = get_supabase_user_client(current_user.access_token)

    query = (
        client.table("documents")
        .select("content,generated")
        .eq("project_id", project_id)
        .eq("doc_key", doc_key)
    )
    query = query.eq("spec_id", spec_id) if spec_id else query.is_("spec_id", "null")

    result = query.order("created_at", desc=True).execute()

    if result and result.data and len(result.data) > 0:
        return {
            "content": result.data[0].get("content"),
            "generated": result.data[0].get("generated", False),
        }
    return {"content": None, "generated": False}


@router.put("/{project_id}/documents/{doc_key}")
def update_document(
    project_id: str,
    doc_key: str,
    payload: DocumentUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Upsert a document's content and remove duplicate rows if any exist."""
    content_to_save = payload.content
    if doc_key == "brief":
        from app.modules.agents.service import sanitize_brief_content
        content_to_save = sanitize_brief_content(content_to_save) or content_to_save

    # Helper function to execute upsert logic on a supabase client
    def _execute_upsert(db_client):
        q = (
            db_client.table("documents")
            .select("id, generated")
            .eq("project_id", project_id)
            .eq("doc_key", doc_key)
        )
        if payload.spec_id:
            q = q.eq("spec_id", payload.spec_id)
        else:
            q = q.is_("spec_id", "null")

        existing = q.order("created_at", desc=True).execute()

        if existing and existing.data and len(existing.data) > 0:
            doc_id = existing.data[0]["id"]
            db_client.table("documents").update({
                "content": content_to_save,
                "generated": True,
            }).eq("id", doc_id).execute()

            # Delete any duplicate rows to keep documents table clean
            if len(existing.data) > 1:
                for dup in existing.data[1:]:
                    dup_id = dup.get("id")
                    if dup_id:
                        try:
                            db_client.table("documents").delete().eq("id", dup_id).execute()
                        except Exception:
                            pass
        else:
            data = {
                "project_id": project_id,
                "doc_key": doc_key,
                "content": content_to_save,
                "generated": True,
            }
            if payload.spec_id:
                data["spec_id"] = payload.spec_id
            db_client.table("documents").insert(data).execute()

    try:
        user_client = get_supabase_user_client(current_user.access_token)
        _execute_upsert(user_client)
        return {"status": "success"}
    except Exception as e:
        print(f"⚠️ User client upsert failed for doc_key '{doc_key}', trying admin client fallback:", e)
        try:
            from app.db.supabase import get_supabase_admin_client
            admin_client = get_supabase_admin_client()
            _execute_upsert(admin_client)
            return {"status": "success", "fallback": True}
        except Exception as admin_err:
            print(f"❌ Admin client fallback also failed for doc_key '{doc_key}':", admin_err)
            raise HTTPException(status_code=500, detail=str(e))


class SpecsSyncRequest(BaseModel):
    specs: list[dict]


@router.get("/{project_id}/specs")
def get_project_specs(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get all specs for a project with resolved dependency names."""
    client = get_supabase_user_client(current_user.access_token)
    result = (
        client.table("specs")
        .select("*")
        .eq("project_id", project_id)
        .order("position")
        .execute()
    )
    if result and result.data:
        id_name_map = {s["id"]: s["name"] for s in result.data if "id" in s and "name" in s}
        for s in result.data:
            deps = s.get("dependencies")
            if isinstance(deps, list) and deps:
                s["dependencies"] = [id_name_map.get(d, d) for d in deps]
            elif isinstance(deps, str) and deps:
                parts = [p.strip() for p in deps.split(",")]
                s["dependencies"] = ", ".join(id_name_map.get(p, p) for p in parts)
        return result.data
    return []


@router.post("/{project_id}/specs/sync")
def sync_project_specs(
    project_id: str,
    payload: SpecsSyncRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Sync/Upsert specs for a project from parsed markdown without breaking foreign keys."""
    client = get_supabase_user_client(current_user.access_token)

    # 1. Fetch existing specs for the project
    existing_res = (
        client.table("specs")
        .select("*")
        .eq("project_id", project_id)
        .order("position")
        .execute()
    )
    existing_specs = existing_res.data if existing_res and existing_res.data else []
    existing_by_name = {str(s.get("name", "")).strip().lower(): s for s in existing_specs if s.get("name")}
    existing_by_pos = {s.get("position"): s for s in existing_specs if "position" in s}

    created_list = []
    processed_ids = set()

    for i, spec in enumerate(payload.specs):
        if not isinstance(spec, dict) or "name" not in spec:
            continue

        spec_name = str(spec["name"]).strip()
        spec_desc = str(spec.get("description", ""))
        spec_deps = spec.get("dependencies", "Ninguna")

        # Match by name or position
        match = existing_by_name.get(spec_name.lower()) or existing_by_pos.get(i)

        spec_data = {
            "project_id": project_id,
            "name": spec_name,
            "description": spec_desc,
            "position": i,
        }
        if "dependencies" in spec:
            spec_data["dependencies"] = spec_deps

        if match and "id" in match:
            spec_id = match["id"]
            processed_ids.add(spec_id)
            try:
                res = client.table("specs").update(spec_data).eq("id", spec_id).execute()
            except Exception:
                spec_data.pop("dependencies", None)
                res = client.table("specs").update(spec_data).eq("id", spec_id).execute()
        else:
            try:
                res = client.table("specs").insert(spec_data).execute()
            except Exception:
                spec_data.pop("dependencies", None)
                res = client.table("specs").insert(spec_data).execute()

        if res and res.data:
            created_list.append(res.data[0])

    # 2. Cleanup unreferenced old specs if any
    for old_spec in existing_specs:
        old_id = old_spec.get("id")
        if old_id and old_id not in processed_ids:
            try:
                client.table("specs").delete().eq("id", old_id).execute()
            except Exception:
                pass  # Ignore if referenced by foreign keys

    return {"status": "success", "specs": created_list}


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> ProjectResponse:
    return ProjectService().get_project(project_id, current_user)


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: str,
    payload: ProjectUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> ProjectResponse:
    return ProjectService().update_project(project_id, payload, current_user)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> Response:
    ProjectService().delete_project(project_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
