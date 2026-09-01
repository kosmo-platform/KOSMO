"""Schemas del módulo deployments (despliegue del código generado a Render)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# Estados del ciclo de vida KOSMO (agregados a partir de los deploys de Render):
# created → deploying → live | failed | suspended
STATUS_CREATED = "created"
STATUS_DEPLOYING = "deploying"
STATUS_LIVE = "live"
STATUS_FAILED = "failed"
STATUS_SUSPENDED = "suspended"

# Estados de deploy de la API de Render → estado KOSMO
_RENDER_BUILDING = {"created", "queued", "build_in_progress", "update_in_progress", "pre_deploy_in_progress"}
_RENDER_FAILED = {"build_failed", "update_failed", "pre_deploy_failed", "canceled"}
_RENDER_LIVE = {"live"}


def aggregate_status(render_states: list[str]) -> str:
    """Agrega los estados de deploy de Render (uno por servicio) a un estado KOSMO."""
    states = {s for s in render_states if s}
    if not states:
        return STATUS_CREATED
    if states & _RENDER_FAILED:
        return STATUS_FAILED
    if states & _RENDER_BUILDING:
        return STATUS_DEPLOYING
    if states == {"live"} or states == {"live", "deactivated"} or states == set():
        return STATUS_LIVE
    if states & {"deactivated"}:
        return STATUS_SUSPENDED
    return STATUS_LIVE


class DeploymentStatus(BaseModel):
    provider: str = "render"
    status: str = STATUS_CREATED
    error_code: str | None = None
    error: str | None = None
    owner_id: str | None = None
    service_ids: dict[str, str] = Field(default_factory=dict)
    urls: dict[str, str] = Field(default_factory=dict)
    slug: str | None = None
    updated_at: str | None = None


class DeploymentResponse(BaseModel):
    project_id: str
    deployment: DeploymentStatus | None


class DeployResponse(BaseModel):
    project_id: str
    deployment: DeploymentStatus
    render_services: list[dict[str, Any]] = Field(default_factory=list)
