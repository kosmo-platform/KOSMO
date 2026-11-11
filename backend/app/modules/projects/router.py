import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from app.core.errors import http_error
from app.core.limiter import rate_limit
from app.db.session import get_sync_session
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.service import GitHubService
from app.modules.projects.guards import get_authorized_project
from app.modules.projects.models import Document, Project, Spec, SpecDependency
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
    """Guard de integridad codegen: docs congelados si hay un run activo en el proyecto."""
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
@rate_limit("60/minute")
def list_documents(
    project_id: str,
    request: Request,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get all documents for a project to check generated status."""
    _assert_project_accessible(project_id)
    p_uuid = project.id
    with get_sync_session() as session:
        stmt = select(Document.doc_key, Document.spec_id, Document.generated, Document.content).where(
            Document.project_id == p_uuid
        )
        rows = session.execute(stmt).all()
        return [
            {
                "doc_key": r[0],
                "spec_id": str(r[1]) if r[1] else None,
                "generated": r[2],
                "content": r[3],
            }
            for r in rows
        ]


@router.get("/{project_id}/github-config", response_model=ProjectGithubConfigResponse)
def get_project_github_config(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get the GitHub repository linked to a project."""
    p_uuid = uuid.UUID(project_id)
    user_uuid = uuid.UUID(current_user.id)
    with get_sync_session() as session:
        proj = session.get(Project, p_uuid)
        if not proj or proj.owner_id != user_uuid or proj.deleted_at is not None:
            raise http_error("project_not_found", status_code=404)
        repo_name = proj.github_repo_name
        branch = proj.github_branch or "main"
        return ProjectGithubConfigResponse(repo_name=repo_name, branch=branch, linked=bool(repo_name))


@router.put("/{project_id}/github-config", response_model=ProjectGithubConfigResponse)
def update_project_github_config(
    project_id: str,
    payload: ProjectGithubConfigUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Link/unlink a GitHub repository to a project, validating it against the GitHub API."""
    p_uuid = uuid.UUID(project_id)
    user_uuid = uuid.UUID(current_user.id)
    with get_sync_session() as session:
        proj = session.get(Project, p_uuid)
        if not proj or proj.owner_id != user_uuid or proj.deleted_at is not None:
            raise http_error("project_not_found", status_code=404)

        current_repo = proj.github_repo_name
        current_branch = proj.github_branch or "main"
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

        proj.github_repo_name = new_repo
        proj.github_branch = new_branch or "main"
        proj.updated_at = datetime.now(UTC)

        return ProjectGithubConfigResponse(
            repo_name=new_repo, branch=new_branch or "main", linked=bool(new_repo)
        )


@router.get("/{project_id}/documents/{doc_key}")
@rate_limit("60/minute")
def get_document(
    project_id: str,
    doc_key: str,
    request: Request,
    spec_id: str | None = None,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get a document."""
    _assert_project_accessible(project_id)
    p_uuid = project.id
    s_uuid = uuid.UUID(spec_id) if spec_id else None

    with get_sync_session() as session:
        stmt = select(Document.content, Document.generated).where(
            Document.project_id == p_uuid,
            Document.doc_key == doc_key,
        )
        if s_uuid:
            stmt = stmt.where(Document.spec_id == s_uuid)
        else:
            stmt = stmt.where(Document.spec_id.is_(None))

        row = session.execute(stmt).first()
        if row:
            return {"content": row[0], "generated": row[1]}
        return {"content": None, "generated": False}


@router.put("/{project_id}/documents/{doc_key}")
@rate_limit("30/minute")
def update_document(
    project_id: str,
    doc_key: str,
    payload: DocumentUpdateRequest,
    request: Request,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Upsert a document's content cleanly using SQLAlchemy ORM."""
    _assert_project_accessible(project_id)
    _assert_doc_writable(current_user.access_token, project_id, doc_key, payload.spec_id)

    content_to_save = payload.content
    if doc_key == "brief":
        from app.modules.agents.service import sanitize_brief_content

        content_to_save = sanitize_brief_content(content_to_save) or content_to_save

    p_uuid = project.id
    try:
        s_uuid = uuid.UUID(str(payload.spec_id)) if payload.spec_id else None
    except (ValueError, TypeError):
        raise http_error("spec_not_found", status_code=404) from None

    with get_sync_session() as session:
        if s_uuid is not None:
            spec = session.scalar(select(Spec).where(Spec.id == s_uuid, Spec.project_id == p_uuid))
            if spec is None:
                raise http_error("spec_not_found", status_code=404)
        stmt = select(Document).where(
            Document.project_id == p_uuid,
            Document.doc_key == doc_key,
        )
        if s_uuid:
            stmt = stmt.where(Document.spec_id == s_uuid)
        else:
            stmt = stmt.where(Document.spec_id.is_(None))

        doc = session.execute(stmt).scalar_one_or_none()
        if doc:
            doc.content = content_to_save
            doc.generated = True
            doc.updated_at = datetime.now(UTC)
        else:
            doc = Document(
                project_id=p_uuid,
                spec_id=s_uuid,
                doc_key=doc_key,
                content=content_to_save,
                generated=True,
            )
            session.add(doc)

    return {"status": "success"}


class SpecsSyncRequest(BaseModel):
    specs: list[dict] = Field(max_length=200)


@router.get("/{project_id}/specs")
@rate_limit("60/minute")
def get_project_specs(
    project_id: str,
    request: Request,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get all specs for a project with resolved dependency names."""
    p_uuid = project.id
    with get_sync_session() as session:
        stmt = (
            select(Spec)
            .where(Spec.project_id == p_uuid)
            .options(selectinload(Spec.dependencies))
            .order_by(Spec.position)
        )
        specs = session.scalars(stmt).all()
        id_name_map = {str(s.id): s.name for s in specs}

        result = []
        for s in specs:
            deps_names = [id_name_map.get(str(dep.id), dep.name) for dep in s.dependencies]
            result.append(
                {
                    "id": str(s.id),
                    "project_id": str(s.project_id),
                    "name": s.name,
                    "display_name": s.display_name(project.content_language),
                    "description": s.description,
                    "position": s.position,
                    "dependencies": deps_names,
                    "created_at": s.created_at.isoformat() if s.created_at else None,
                    "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                }
            )
        return result


def _format_deps(deps_raw: Any, existing_specs: list[Spec]) -> list[str]:
    if not deps_raw:
        return []

    name_id_map: dict[str, str] = {}
    for s in existing_specs:
        s_id = str(s.id).strip()
        s_name = str(s.name).strip()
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
        s["dependencies"] = list(deps - redundant)

    return specs_list


def topological_sort_specs(specs_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
            s.get("position", 0),
        ),
    )

    for idx, s in enumerate(sorted_specs):
        s["position"] = idx

    return sorted_specs


@router.post("/{project_id}/specs/sync")
@rate_limit("10/minute")
def sync_project_specs(
    project_id: str,
    payload: SpecsSyncRequest,
    request: Request,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Sync/Upsert specs for a project with Transitive Dependency Reduction & Topological Module Sorting."""
    _assert_specs_writable(current_user.access_token, project_id)
    p_uuid = project.id

    with get_sync_session() as session:
        # 1. Fetch existing specs
        stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
        existing_specs = list(session.scalars(stmt).all())
        existing_by_name = {s.name.strip().lower(): s for s in existing_specs if s.name}
        existing_by_pos = {s.position: s for s in existing_specs}

        created_list: list[dict[str, Any]] = []
        spec_objects: list[Spec] = list(existing_specs)
        processed_ids: set[uuid.UUID] = set()

        for i, spec in enumerate(payload.specs):
            if not isinstance(spec, dict) or "name" not in spec:
                continue

            spec_name = str(spec["name"]).strip()
            spec_desc = str(spec.get("description", ""))

            match = existing_by_name.get(spec_name.lower()) or existing_by_pos.get(i)
            if match:
                match.name = spec_name
                match.description = spec_desc
                match.position = i
                match.updated_at = datetime.now(UTC)
                spec_obj = match
            else:
                spec_obj = Spec(
                    project_id=p_uuid,
                    name=spec_name,
                    description=spec_desc,
                    position=i,
                )
                session.add(spec_obj)
                session.flush()
                spec_objects.append(spec_obj)

            processed_ids.add(spec_obj.id)
            spec_obj.remember_name(project.content_language)
            created_list.append(
                {
                    "id": str(spec_obj.id),
                    "project_id": str(p_uuid),
                    "name": spec_name,
                    "display_name": spec_obj.display_name(project.content_language),
                    "description": spec_desc,
                    "position": i,
                    "dependencies": [],
                    "_deps_raw": spec.get("dependencies", "Ninguna"),
                }
            )

        for item in created_list:
            item["dependencies"] = _format_deps(item.pop("_deps_raw", "Ninguna"), spec_objects)

        # 2. Cleanup unreferenced specs
        for old_spec in existing_specs:
            if old_spec.id not in processed_ids:
                session.delete(old_spec)
        session.flush()

        # 3. Transitive reduction & topological sort
        reduced_list = reduce_transitive_dependencies(created_list)
        sorted_list = topological_sort_specs(reduced_list)

        for s in sorted_list:
            s_id = uuid.UUID(s["id"])
            pos = s.get("position", 0)
            spec_item = session.get(Spec, s_id)
            if spec_item:
                spec_item.position = pos

            # Sync spec_dependencies table
            dep_raw_ids = [uuid.UUID(d) for d in s.get("dependencies", []) if d]
            session.execute(delete(SpecDependency).where(SpecDependency.spec_id == s_id))
            for did in dep_raw_ids:
                if did != s_id:
                    session.add(SpecDependency(spec_id=s_id, depends_on_spec_id=did))

        session.flush()
        created_list = sorted_list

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
