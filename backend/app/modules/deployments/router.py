"""Router del módulo deployments (flujo Blueprint sin API de Render).

GET /projects/{project_id}/deployment — estado persistido + enlace 1-Click + URLs esperadas.
PUT /projects/{project_id}/deployment — confirma el despliegue manual (estado + URLs).
"""
import logging

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from app.core.limiter import rate_limit
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.deployments.schemas import (
    DeploymentStateResponse,
    DeploymentUpdateRequest,
    DeploymentUpdateResponse,
)
from app.modules.deployments.service import DeploymentError, DeploymentService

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
    return DeploymentStateResponse(
        project_id=project_id,
        deployment=deployment_status,
        deploy_url=one_click_deploy_url,
        expected_urls=expected_urls,
    )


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
