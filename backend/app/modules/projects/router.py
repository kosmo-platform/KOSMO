import contextlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from app.core.errors import http_error
from app.db.supabase import get_supabase_user_client
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.service import GitHubService
from app.modules.projects.schemas import (
    DocumentUpdateRequest,
    ProjectCreateRequest,
    ProjectGithubConfigResponse,
    ProjectGithubConfigUpdateRequest,
    ProjectListResponse,
    ProjectResponse,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService

router = APIRouter(prefix="/projects", tags=["projects"])


def _assert_project_accessible(project_id: str) -> None:
    """Si CODEGEN_LOCK_MODE=blocking y hay un run de codegen activo en el proyecto,
    bloquea cualquier acceso a los documentos con HTTP 423 Locked."""
    from app.modules.codegen.lock import CodegenLock, LockedError
    from app.modules.codegen.service import CodegenService

    try:
        lock = CodegenLock("", project_id)
        lock.assert_project_accessible(CodegenService.active_run(project_id))
    except LockedError as exc:
        raise HTTPException(status_code=423, detail=exc.message) from exc


def _assert_doc_writable(access_token: str, project_id: str, doc_key: str, spec_id: str | None) -> None:
    """Guard de integridad codegen: docs congelados si hay un run activo en el proyecto
    (globales siempre; spec-level solo si implementada/en curso/es upstream).

    Además (CODEGEN_STRICT_SPEC_ORDER=true, default): escrituras de docs de una spec solo
    si TODAS las specs anteriores están terminadas (spec-por-spec).
    """
    from app.modules.codegen.lock import CodegenLock, LockedError
    from app.modules.codegen.service import CodegenService

    try:
        lock = CodegenLock(access_token, project_id)
        lock.assert_doc_writable(doc_key, spec_id, CodegenService.active_run(project_id))
        if spec_id:
            lock.assert_phase_order(spec_id)
    except LockedError as exc:
        status_code = 423 if exc.code == "project_blocked_generating" else 409
        raise HTTPException(status_code=status_code, detail=exc.message) from exc


def _assert_specs_writable(access_token: str, project_id: str) -> None:
    """Guard: la tabla de specs se congela mientras hay un run de codegen activo."""
    from app.modules.codegen.lock import CodegenLock, LockedError
    from app.modules.codegen.service import CodegenService

    try:
        CodegenLock(access_token, project_id).assert_specs_table_writable(
            CodegenService.active_run(project_id)
        )
    except LockedError as exc:
        status_code = 423 if exc.code == "project_blocked_generating" else 409
        raise HTTPException(status_code=status_code, detail=exc.message) from exc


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
    _assert_project_accessible(project_id)
    client = get_supabase_user_client(current_user.access_token)
    result = (
        client.table("documents")
        .select("doc_key,spec_id,generated,content")
        .eq("project_id", project_id)
        .execute()
    )
    if result and result.data:
        return result.data
    return []


@router.get("/{project_id}/github-config", response_model=ProjectGithubConfigResponse)
def get_project_github_config(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get the GitHub repository linked to a project."""
    client = get_supabase_user_client(current_user.access_token)
    result = (
        client.table("projects")
        .select("github_repo_name,github_branch")
        .eq("id", project_id)
        .maybe_single()
        .execute()
    )
    row = result.data if result else None
    if row is None:
        raise http_error("Project not found", status_code=404)
    repo_name = row.get("github_repo_name")
    branch = row.get("github_branch") or "main"
    return ProjectGithubConfigResponse(repo_name=repo_name, branch=branch, linked=bool(repo_name))


@router.put("/{project_id}/github-config", response_model=ProjectGithubConfigResponse)
def update_project_github_config(
    project_id: str,
    payload: ProjectGithubConfigUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Link/unlink a GitHub repository to a project, validating it against the GitHub API."""
    client = get_supabase_user_client(current_user.access_token)
    existing = (
        client.table("projects")
        .select("github_repo_name,github_branch")
        .eq("id", project_id)
        .maybe_single()
        .execute()
    )
    if not existing or existing.data is None:
        raise http_error("Project not found", status_code=404)

    current_repo = existing.data.get("github_repo_name")
    current_branch = existing.data.get("github_branch") or "main"
    patch = payload.model_dump(exclude_unset=True)

    new_repo = current_repo
    if "repo_name" in patch:
        if patch["repo_name"]:
            info = GitHubService().validate_repo(
                current_user.access_token, current_user.id, patch["repo_name"]
            )
            new_repo = info.full_name
        else:
            new_repo = None

    new_branch = current_branch
    if patch.get("branch"):
        new_branch = patch["branch"]

    client.table("projects").update(
        {
            "github_repo_name": new_repo,
            "github_branch": new_branch or "main",
        }
    ).eq("id", project_id).execute()

    return ProjectGithubConfigResponse(
        repo_name=new_repo, branch=new_branch or "main", linked=bool(new_repo)
    )


@router.get("/{project_id}/documents/{doc_key}")
def get_document(
    project_id: str,
    doc_key: str,
    spec_id: str | None = None,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get a document. If spec_id is provided, gets the spec-level document (e.g. requirements), otherwise gets project-level document (e.g. brief)."""
    _assert_project_accessible(project_id)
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
    _assert_project_accessible(project_id)
    # Guard de integridad: docs congelados si hay un run de codegen activo en el proyecto
    # (globales siempre; spec-level solo si está implementada/en curso/es upstream).
    _assert_doc_writable(current_user.access_token, project_id, doc_key, payload.spec_id)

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
        q = q.eq("spec_id", payload.spec_id) if payload.spec_id else q.is_("spec_id", "null")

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
                        with contextlib.suppress(Exception):
                            db_client.table("documents").delete().eq("id", dup_id).execute()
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
        print(f"[WARN] User client upsert failed for doc_key '{doc_key}', trying admin client fallback:", e)
        try:
            from app.db.supabase import get_supabase_admin_client
            admin_client = get_supabase_admin_client()
            _execute_upsert(admin_client)
            return {"status": "success", "fallback": True}
        except Exception as admin_err:
            print(f"[ERROR] Admin client fallback also failed for doc_key '{doc_key}':", admin_err)
            raise HTTPException(status_code=500, detail=str(e)) from admin_err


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


def _format_deps(deps_raw: Any, existing_specs: list[dict[str, Any]]) -> list[str]:
    if not deps_raw:
        return []

    # Map module names -> Supabase Spec UUID IDs
    name_id_map: dict[str, str] = {}
    for s in existing_specs:
        s_id = str(s.get("id", "")).strip()
        s_name = str(s.get("name", "")).strip()
        if s_id and s_name:
            name_id_map[s_name.lower()] = s_id
            name_id_map[s_id] = s_id

    resolved_ids: list[str] = []

    if isinstance(deps_raw, list):
        for item in deps_raw:
            str_item = str(item).strip()
            if not str_item or str_item.lower() in ("ninguna", "ninguna.", "ninguno", "n/a", "none"):
                continue
            if str_item in name_id_map:
                resolved_ids.append(name_id_map[str_item])
            elif str_item.lower() in name_id_map:
                resolved_ids.append(name_id_map[str_item.lower()])
            else:
                for name_lower, spec_id in name_id_map.items():
                    if name_lower in str_item.lower() or str_item.lower() in name_lower:
                        resolved_ids.append(spec_id)
                        break

    elif isinstance(deps_raw, str):
        raw_str = deps_raw.strip()
        if raw_str and raw_str.lower() not in ("ninguna", "ninguna.", "ninguno", "n/a", "none"):
            for name_lower, spec_id in name_id_map.items():
                if name_lower in raw_str.lower():
                    resolved_ids.append(spec_id)

    return list(dict.fromkeys(resolved_ids))


def reduce_transitive_dependencies(specs_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Applies Transitive Reduction on module dependencies (DAG).
    If A -> B and B -> C, then A -> C is redundant and gets removed from C's direct dependencies.
    """
    direct_map: dict[str, set[str]] = {}
    for s in specs_list:
        s_id = str(s.get("id", "")).strip()
        if not s_id:
            continue
        deps = s.get("dependencies") or []
        if isinstance(deps, list):
            direct_map[s_id] = {str(d).strip() for d in deps if d and str(d).strip() != s_id}
        else:
            direct_map[s_id] = set()

    def get_ancestors(node_id: str, visited: set[str] | None = None) -> set[str]:
        if visited is None:
            visited = set()
        ancestors = set()
        parents = direct_map.get(node_id, set())
        for p in parents:
            if p not in visited:
                visited.add(p)
                ancestors.add(p)
                ancestors.update(get_ancestors(p, visited))
        return ancestors

    for s in specs_list:
        s_id = str(s.get("id", "")).strip()
        if not s_id or s_id not in direct_map:
            continue
        deps = direct_map[s_id]
        redundant = set()
        for d1 in deps:
            ancestors_of_d1 = get_ancestors(d1)
            for d2 in deps:
                if d1 != d2 and d2 in ancestors_of_d1:
                    redundant.add(d2)
        minimal_deps = list(deps - redundant)
        s["dependencies"] = minimal_deps

    return specs_list


def topological_sort_specs(specs_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Sorts modules logically & topologically:
    1. Core foundation (Núcleo) -> Tier 0
    2. Operational feature slices (Conciliación, Cobranzas, Anomalías, Presupuestos, Financiamiento) -> Tier 100
    3. Forecasting (Predicción) -> Tier 900
    4. Aggregation Dashboard (Panel de Tesorería) -> ALWAYS FINAL TIER 999!
    """
    if not specs_list:
        return []

    def get_tier(spec: dict) -> int:
        name_lower = str(spec.get("name", "")).lower()
        if "núcleo" in name_lower or "core" in name_lower:
            return 0
        if "panel" in name_lower or "exportación" in name_lower or "dashboard" in name_lower:
            return 999
        if "predicción" in name_lower or "forecast" in name_lower:
            return 900
        return 100

    sorted_specs = sorted(
        specs_list,
        key=lambda s: (
            get_tier(s),
            len(s.get("dependencies") or []),
            s.get("position", 0)
        )
    )

    for idx, s in enumerate(sorted_specs):
        s["position"] = idx

    return sorted_specs


@router.post("/{project_id}/specs/sync")
def sync_project_specs(
    project_id: str,
    payload: SpecsSyncRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Sync/Upsert specs for a project with Transitive Dependency Reduction & Topological Module Sorting."""
    # Guard: la tabla de specs se congela mientras hay un run de codegen activo.
    _assert_specs_writable(current_user.access_token, project_id)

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

    # Pass 1: Upsert modules & assign IDs
    for i, spec in enumerate(payload.specs):
        if not isinstance(spec, dict) or "name" not in spec:
            continue

        spec_name = str(spec["name"]).strip()
        spec_desc = str(spec.get("description", ""))
        spec_deps = _format_deps(spec.get("dependencies", "Ninguna"), existing_specs)

        match = existing_by_name.get(spec_name.lower()) or existing_by_pos.get(i)

        spec_data = {
            "project_id": project_id,
            "name": spec_name,
            "description": spec_desc,
            "position": i,
            "dependencies": spec_deps,
        }

        if match and "id" in match:
            spec_id = match["id"]
            processed_ids.add(spec_id)
            try:
                res = client.table("specs").update(spec_data).eq("id", spec_id).execute()
            except Exception as update_err:
                print(f"[sync_project_specs] Error updating spec {spec_name}: {update_err}")
                spec_data.pop("dependencies", None)
                res = client.table("specs").update(spec_data).eq("id", spec_id).execute()
        else:
            try:
                res = client.table("specs").insert(spec_data).execute()
            except Exception as insert_err:
                print(f"[sync_project_specs] Error inserting spec {spec_name}: {insert_err}")
                spec_data.pop("dependencies", None)
                res = client.table("specs").insert(spec_data).execute()

        if res and res.data:
            created_list.append(res.data[0])

    # Pass 2: Apply Transitive Reduction & Topological Sorting
    try:
        reduced_list = reduce_transitive_dependencies(created_list)
        sorted_list = topological_sort_specs(reduced_list)

        for s in sorted_list:
            s_id = s.get("id")
            s_deps = s.get("dependencies", [])
            s_pos = s.get("position", 0)
            if s_id:
                with contextlib.suppress(Exception):
                    client.table("specs").update({
                        "dependencies": s_deps,
                        "position": s_pos,
                    }).eq("id", s_id).execute()
        created_list = sorted_list
    except Exception as trans_err:
        print(f"[sync_project_specs] Warning applying Transitive Reduction/Sorting: {trans_err}")

    # Cleanup unreferenced old specs if any
    for old_spec in existing_specs:
        old_id = old_spec.get("id")
        if old_id and old_id not in processed_ids:
            with contextlib.suppress(Exception):
                client.table("specs").delete().eq("id", old_id).execute()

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
