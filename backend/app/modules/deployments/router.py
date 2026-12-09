"""Endpoints de despliegues manuales y automáticos con Render Blueprints."""
import logging

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app.core.limiter import rate_limit
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.deployments.render_automation import RenderAutomation
from app.modules.deployments.render_client import RenderError
from app.modules.deployments.schemas import (
    DeploymentStateResponse,
    DeploymentUpdateRequest,
    DeploymentUpdateResponse,
)
from app.modules.deployments.service import DeploymentError, DeploymentService
from app.modules.projects.guards import get_authorized_project

logger = logging.getLogger("deployments")

router = APIRouter(prefix="/projects", tags=["deployments"])


def _deployment_error_to_http_exception(error: DeploymentError) -> HTTPException:
    if error.code == "project_not_found":
        return HTTPException(status_code=404, detail={"code": error.code, "message": error.message})
    if error.code == "deployment_storage_error":
        return HTTPException(status_code=500, detail={"code": error.code, "message": error.message})
    return HTTPException(status_code=400, detail={"code": error.code, "message": error.message})


@router.get("/{project_id}/deployment", response_model=DeploymentStateResponse)
@rate_limit("60/minute")
def get_project_deployment(
    project_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> DeploymentStateResponse:
    """Estado del despliegue Blueprint + enlace 1-Click de Render + URLs esperadas."""
    try:
        deployment_status, one_click_deploy_url, expected_urls = DeploymentService().get_state(
            current_user.id, project_id
        )
    except DeploymentError as error:
        raise _deployment_error_to_http_exception(error) from error
    automation = RenderAutomation(current_user.id)
    render_key = automation.key()
    if deployment_status and deployment_status.render_binding:
        deployment_status = automation.status(render_key, deployment_status.render_binding)
    return DeploymentStateResponse(
        project_id=project_id,
        deployment=deployment_status,
        deploy_url=one_click_deploy_url,
        expected_urls=expected_urls,
        render_connected=bool(render_key),
    )


@router.post(
    "/{project_id}/deployment/render", response_model=DeploymentUpdateResponse,
    dependencies=[Depends(get_authorized_project)],
)
@rate_limit("10/minute")
def deploy_with_render(
    project_id: str, request: Request, current_user: CurrentUser = Depends(get_current_user)
) -> DeploymentUpdateResponse:
    try:
        state = RenderAutomation(current_user.id).start(project_id)
    except RenderError as error:
        raise HTTPException(status_code=error.status, detail=error.code) from error
    return DeploymentUpdateResponse(project_id=project_id, deployment=state)


@router.put("/{project_id}/deployment", response_model=DeploymentUpdateResponse)
@rate_limit("15/minute")
def update_project_deployment(
    project_id: str,
    request: Request,
    update_request: DeploymentUpdateRequest = Body(...),
    current_user: CurrentUser = Depends(get_current_user),
) -> DeploymentUpdateResponse:
    """Confirma el despliegue manual: el usuario completó el wizard de Render y pega/confirma URLs."""
    try:
        deployment_service = DeploymentService()
        deployment_status, one_click_deploy_url, expected_urls = deployment_service.update_status(
            current_user.id, project_id, update_request
        )
    except DeploymentError as error:
        logger.warning(
            "PUT /deployment rechazado (project=%s) → %s: %s",
            project_id,
            error.code,
            error.message,
        )
        raise _deployment_error_to_http_exception(error) from error
    return DeploymentUpdateResponse(
        project_id=project_id,
        deployment=deployment_status,
        deploy_url=one_click_deploy_url,
        expected_urls=expected_urls,
    )
