"""Schemas del módulo deployments (estado del despliegue Blueprint de Render).

Enfoque sin API de Render: KOSMO genera el render.yaml/Dockerfile (codegen), el
usuario crea el Blueprint UNA vez con el enlace 1-Click de Render
(https://render.com/deploy?repo=…) y KOSMO guarda el estado (URL confirmada).
Los pushes siguientes a GitHub re-despliegan solos en Render (autoDeployTrigger: commit).
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

STATUS_CREATED = "created"                     # repo vinculado, aún sin desplegar
STATUS_AWAITING_BLUEPRINT = "awaiting_blueprint"  # el usuario abrió el 1-Click; falta confirmar
STATUS_LIVE = "live"                           # URL confirmada; Render re-despliega en cada push

VALID_STATUSES = (STATUS_CREATED, STATUS_AWAITING_BLUEPRINT, STATUS_LIVE)


class DeploymentStatus(BaseModel):
    provider: str = "render_blueprint"
    status: str = STATUS_CREATED
    urls: dict[str, str] = Field(default_factory=dict)  # {web, api} confirmadas por el usuario
    slug: str | None = None
    updated_at: str | None = None


class DeploymentStateResponse(BaseModel):
    project_id: str
    deployment: DeploymentStatus | None
    # Enlace 1-Click de Render (Blueprint) y URLs esperadas (deterministas por slug).
    deploy_url: str | None = None
    expected_urls: dict[str, str] = Field(default_factory=dict)


class DeploymentUpdateRequest(BaseModel):
    """Confirmación manual del usuario tras completar el wizard de Render."""

    status: str = Field(default=STATUS_LIVE, pattern=f"^({'|'.join(VALID_STATUSES)})$")
    urls: dict[str, str] = Field(default_factory=dict, max_length=2)  # {web?, api?}

    @field_validator("urls")
    @classmethod
    def validate_urls(cls, value: dict[str, str]) -> dict[str, str]:
        for url_key, url_value in value.items():
            if url_key not in {"web", "api"}:
                raise ValueError("unsupported deployment URL key")
            if not url_value.startswith(("https://", "http://")):
                raise ValueError("deployment URLs must use http or https")
        return value


class DeploymentUpdateResponse(BaseModel):
    project_id: str
    deployment: DeploymentStatus
    deploy_url: str | None = None
    expected_urls: dict[str, Any] = Field(default_factory=dict)
