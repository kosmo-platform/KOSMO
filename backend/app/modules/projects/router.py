import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.errors import http_error
from app.core.limiter import rate_limit
from app.db.session import get_sync_session
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.service import GitHubService
from app.modules.projects.guards import get_authorized_project
from app.modules.projects.models import (
    HIDDEN_DOCUMENT_KEYS,
    INTERNAL_DOCUMENT_KEYS,
    Document,
    Project,
    Spec,
)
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
    from app.modules.codegen.lock import CodegenLock, LockedError, locked_error_to_http_exception
    from app.modules.codegen.service import CodegenService

    try:
        lock = CodegenLock("", project_id)
        lock.assert_project_accessible(CodegenService.get_active_generation(project_id))
    except LockedError as exc:
        raise locked_error_to_http_exception(exc) from exc


def _assert_doc_writable(access_token: str, project_id: str, doc_key: str, spec_id: str | None) -> None:
    """Guard de integridad codegen: docs congelados si hay un run activo en el proyecto."""
    from app.modules.codegen.lock import CodegenLock, LockedError, locked_error_to_http_exception
    from app.modules.codegen.service import CodegenService

    try:
        lock = CodegenLock(access_token, project_id)
        lock.assert_doc_writable(doc_key, spec_id, CodegenService.get_active_generation(project_id))
        if spec_id:
            lock.assert_phase_order(spec_id)
    except LockedError as exc:
        raise locked_error_to_http_exception(exc) from exc


def _assert_specs_writable(access_token: str, project_id: str) -> None:
    """Guard: la tabla de specs se congela mientras hay un run de codegen activo."""
    from app.modules.codegen.lock import CodegenLock, LockedError, locked_error_to_http_exception
    from app.modules.codegen.service import CodegenService

    try:
        CodegenLock(access_token, project_id).assert_specs_table_writable(
            CodegenService.get_active_generation(project_id)
        )
    except LockedError as exc:
        raise locked_error_to_http_exception(exc) from exc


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
            Document.project_id == p_uuid,
            Document.doc_key.notin_(HIDDEN_DOCUMENT_KEYS),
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
    project: Project = Depends(get_authorized_project),
):
    """Get the GitHub repository linked to a project."""
    repo_name = project.github_repo_name
    branch = project.github_branch or "main"
    return ProjectGithubConfigResponse(repo_name=repo_name, branch=branch, linked=bool(repo_name))


@router.put("/{project_id}/github-config", response_model=ProjectGithubConfigResponse)
def update_project_github_config(
    payload: ProjectGithubConfigUpdateRequest,
    project: Project = Depends(get_authorized_project),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Link/unlink a GitHub repository to a project, validating it against the GitHub API."""
    with get_sync_session() as session:
        proj = session.get(Project, project.id)
        if not proj or proj.deleted_at is not None:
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
    if doc_key in HIDDEN_DOCUMENT_KEYS:
        raise http_error("document_not_found", status_code=404)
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
    if doc_key in INTERNAL_DOCUMENT_KEYS:
        raise http_error("document_not_found", status_code=404)
    if doc_key == "steering":
        raise http_error("steering_read_only", status_code=403)
    _assert_project_accessible(project_id)
    _assert_doc_writable(current_user.access_token, project_id, doc_key, payload.spec_id)

    if doc_key == "specs" and payload.spec_id is None:
        _assert_specs_writable(current_user.access_token, project_id)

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
        if doc_key == "specs" and s_uuid is None:
            from app.modules.projects.spec_sync import parse_specs_document, reconcile_specs

            reconcile_specs(session, project, parse_specs_document(content_to_save))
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
    from app.modules.projects.spec_sync import reconcile_specs

    with get_sync_session() as session:
        records = reconcile_specs(session, project, payload.specs)
        return {
            "status": "success",
            "specs": [
                {
                    "id": str(spec.id),
                    "name": spec.name,
                    "display_name": spec.display_name(project.content_language),
                    "description": spec.description,
                    "position": spec.position,
                    "dependencies": [d.name for d in spec.dependencies],
                }
                for spec in records
            ],
        }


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
