"""Router del módulo deployments (flujo Blueprint sin API de Render).

GET /projects/{project_id}/deployment — estado persistido + enlace 1-Click + URLs esperadas.
PUT /projects/{project_id}/deployment — confirma el despliegue manual (estado + URLs).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request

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


def _to_http(exc: DeploymentError) -> HTTPException:
    if exc.code == "project_not_found":
        return HTTPException(status_code=404, detail={"code": exc.code, "message": exc.message})
    if exc.code == "deployment_storage_error":
        return HTTPException(status_code=500, detail={"code": exc.code, "message": exc.message})
    return HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})


@router.get("/{project_id}/deployment", response_model=DeploymentStateResponse)
@rate_limit("60/minute")
def get_project_deployment(
    project_id: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> DeploymentStateResponse:
    """Estado del despliegue Blueprint + enlace 1-Click de Render + URLs esperadas."""
    try:
        deployment, deploy_url, expected = DeploymentService().get_state(
            current_user.access_token, current_user.id, project_id
        )
    except DeploymentError as exc:
        raise _to_http(exc) from exc
    return DeploymentStateResponse(
        project_id=project_id,
        deployment=deployment,
        deploy_url=deploy_url,
        expected_urls=expected,
    )


@router.put("/{project_id}/deployment", response_model=DeploymentUpdateResponse)
@rate_limit("15/minute")
def put_project_deployment(
    project_id: str,
    payload: DeploymentUpdateRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> DeploymentUpdateResponse:
    """Confirma el despliegue manual: el usuario completó el wizard de Render y pega/confirma URLs."""
    try:
        service = DeploymentService()
        deployment = service.update(current_user.access_token, current_user.id, project_id, payload)
        _, deploy_url, expected = service.get_state(
            current_user.access_token, current_user.id, project_id
        )
    except DeploymentError as exc:
        logger.warning("PUT /deployment rechazado (project=%s) → %s: %s", project_id, exc.code, exc.message)
        raise _to_http(exc) from exc
    return DeploymentUpdateResponse(
        project_id=project_id,
        deployment=deployment,
        deploy_url=deploy_url,
        expected_urls=expected,
    )
