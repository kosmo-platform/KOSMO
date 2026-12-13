"""Estado de despliegue en Render y contrato de confirmación manual."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

STATUS_CREATED = "created"                     # repo vinculado, aún sin desplegar
STATUS_AWAITING_BLUEPRINT = "awaiting_blueprint"  # el usuario abrió el 1-Click; falta confirmar
STATUS_DEPLOYING = "deploying"                 # despliegue en curso detectado en Render
STATUS_LIVE = "live"                           # URL confirmada; Render re-despliega en cada push
STATUS_FAILED = "failed"                       # falla detectada en el servicio o blueprint de Render

PERSISTED_DEPLOYMENT_STATUSES = (STATUS_CREATED, STATUS_AWAITING_BLUEPRINT, STATUS_LIVE)
EFFECTIVE_DEPLOYMENT_STATUSES = (
    STATUS_CREATED,
    STATUS_AWAITING_BLUEPRINT,
    STATUS_DEPLOYING,
    STATUS_LIVE,
    STATUS_FAILED,
)
VALID_STATUSES = PERSISTED_DEPLOYMENT_STATUSES

EffectiveDeploymentStatusLiteral = Literal[
    "created",
    "awaiting_blueprint",
    "deploying",
    "live",
    "failed",
]


class DeploymentStatus(BaseModel):
    provider: str = "render_blueprint"
    status: EffectiveDeploymentStatusLiteral = STATUS_CREATED
    urls: dict[str, str] = Field(default_factory=dict)  # {web, api} confirmadas por el usuario
    slug: str | None = None
    updated_at: str | None = None
    dashboard_url: str | None = None
    commit_sha: str | None = None
    error: str | None = None
    warning: str | None = None
    render_binding: dict[str, str] | None = Field(default=None, exclude=True)


class DeploymentStateResponse(BaseModel):
    project_id: str
    deployment: DeploymentStatus | None
    # Enlace 1-Click de Render (Blueprint) y URLs esperadas (deterministas por slug).
    deploy_url: str | None = None
    expected_urls: dict[str, str] = Field(default_factory=dict)
    render_connected: bool = False


class DeploymentUpdateRequest(BaseModel):
    """Confirmación manual del usuario tras completar el wizard de Render."""

    status: str = Field(
        default=STATUS_LIVE,
        pattern=f"^({'|'.join(PERSISTED_DEPLOYMENT_STATUSES)})$",
    )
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
