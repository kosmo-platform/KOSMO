"""Router del módulo deployments.

POST /projects/{project_id}/deploy — crea (o reutiliza) los servicios en Render.
GET  /projects/{project_id}/deployment — estado persistido + poll fresco en Render.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.deployments.schemas import DeploymentResponse, DeployResponse
from app.modules.deployments.service import DeploymentError, DeploymentService

router = APIRouter(prefix="/projects", tags=["deployments"])


def _to_http(exc: DeploymentError) -> HTTPException:
    if exc.code == "project_not_found":
        return HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})
    if exc.code == "deployment_storage_error":
        return HTTPException(status_code=500, detail={"code": exc.code, "message": exc.message})
    return HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})


@router.post("/{project_id}/deploy", response_model=DeployResponse)
def deploy_project(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> DeployResponse:
    """Dispara el despliegue a Render (creación idempotente de servicios + estado)."""
    try:
        deployment = DeploymentService().deploy(current_user.access_token, current_user.id, project_id)
    except DeploymentError as exc:
        raise _to_http(exc) from exc
    return DeployResponse(project_id=project_id, deployment=deployment)


@router.get("/{project_id}/deployment", response_model=DeploymentResponse)
def get_project_deployment(
    project_id: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> DeploymentResponse:
    """Estado del despliegue: lectura fresca (poll de deploys en Render) + persistencia."""
    service = DeploymentService()
    deployment = service.refresh_status(current_user.access_token, current_user.id, project_id)
    return DeploymentResponse(project_id=project_id, deployment=deployment)
