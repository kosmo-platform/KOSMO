from fastapi import APIRouter, Depends, Response, status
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

    result = query.execute()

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
    """Upsert a document's content."""
    client = get_supabase_user_client(current_user.access_token)

    # We upsert based on project_id, doc_key and optionally spec_id
    query = (
        client.table("documents")
        .select("generated")
        .eq("project_id", project_id)
        .eq("doc_key", doc_key)
    )
    if payload.spec_id:
        query = query.eq("spec_id", payload.spec_id)
    else:
        query = query.is_("spec_id", "null")

    existing = query.execute()
    is_generated = False
    if existing and existing.data and len(existing.data) > 0:
        is_generated = existing.data[0].get("generated", False)

    content_to_save = payload.content
    if doc_key == "brief":
        from app.modules.agents.service import sanitize_brief_content
        content_to_save = sanitize_brief_content(content_to_save) or content_to_save

    data = {
        "project_id": project_id,
        "doc_key": doc_key,
        "content": content_to_save,
        "generated": is_generated,
    }
    if payload.spec_id:
        data["spec_id"] = payload.spec_id

    client.table("documents").upsert(data, on_conflict="project_id,doc_key,spec_id").execute()
    return {"status": "success"}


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
    """Sync/Replace all specs for a project from parsed markdown."""
    client = get_supabase_user_client(current_user.access_token)

    client.table("specs").delete().eq("project_id", project_id).execute()

    created_list = []
    for i, spec in enumerate(payload.specs):
        if not isinstance(spec, dict) or "name" not in spec:
            continue
        spec_data = {
            "project_id": project_id,
            "name": spec["name"],
            "description": spec.get("description", ""),
            "position": i,
        }
        if "dependencies" in spec:
            spec_data["dependencies"] = spec.get("dependencies", "Ninguna")

        try:
            res = client.table("specs").insert(spec_data).execute()
        except Exception:
            # Fallback if column dependencies doesn't exist in DB schema yet
            spec_data.pop("dependencies", None)
            res = client.table("specs").insert(spec_data).execute()

        if res and res.data:
            created_list.append(res.data[0])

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
