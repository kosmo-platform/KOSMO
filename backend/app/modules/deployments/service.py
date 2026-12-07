"""DeploymentService — estado del despliegue a Render SIN API key (flujo Blueprint).

Flujo (estilo BESSER / 1-Click de Render):
  1. codegen genera render.yaml + Dockerfile deterministas y los pushea a GitHub.
  2. El usuario pulsa "Desplegar": el front abre
     https://render.com/deploy?repo=https://github.com/{repo} (el wizard de Render lee
     el render.yaml, pide conectar GitHub si hace falta y crear los servicios — sin API
     key y sin tarjeta para instancias Free).
  3. El usuario confirma/pega la URL de la app → KOSMO la guarda en la tabla deployments.
  4. Pushes siguientes: Render re-despliega automáticamente (autoDeployTrigger: commit).
     KOSMO no necesita poll: las URLs son deterministas ({service_slug}-api/-web.onrender.com).
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.deployments.models import Deployment
from app.modules.deployments.schemas import (
    STATUS_LIVE,
    DeploymentStatus,
    DeploymentUpdateRequest,
)
from app.modules.projects.models import Project

logger = logging.getLogger("deployments")


def build_render_service_slug(service_name: str, id_suffix: str | None = None) -> str:
    """Normaliza el nombre del servicio a un identificador URL seguro de Render ([a-z0-9-])."""
    normalized_slug = re.sub(r"[^a-z0-9]+", "-", service_name.strip().lower()).strip("-")
    normalized_slug = re.sub(r"-{2,}", "-", normalized_slug)
    if id_suffix:
        clean_suffix = re.sub(r"[^a-z0-9]+", "", str(id_suffix).strip().lower())[:6]
        if clean_suffix and not normalized_slug.endswith(clean_suffix):
            normalized_slug = (
                f"{normalized_slug[:25]}-{clean_suffix}".strip("-")
                if normalized_slug
                else clean_suffix
            )
    normalized_slug = normalized_slug[:40].strip("-")
    return normalized_slug or "app"


def build_render_one_click_deploy_url(github_repo: str) -> str:
    """Enlace 1-Click de Render (Blueprint) para el repositorio en GitHub."""
    return f"https://render.com/deploy?repo=https://github.com/{github_repo}"


def build_expected_render_urls(service_slug: str) -> dict[str, str]:
    """URLs deterministas de los servicios definidos en el render.yaml generado."""
    return {
        "api": f"https://{service_slug}-api.onrender.com",
        "web": f"https://{service_slug}-web.onrender.com",
    }


class DeploymentError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class DeploymentService:
    # ── Lectura/escritura del estado persistido ───────────────────────────

    @staticmethod
    def _load_project_deployment_state(project_id: str, user_id: str = "") -> dict[str, Any]:
        try:
            project_uuid = uuid.UUID(project_id)
            user_uuid = uuid.UUID(user_id) if user_id else None
            with get_sync_session() as session:
                project = session.get(Project, project_uuid)
                if not project or project.deleted_at is not None:
                    raise DeploymentError("project_not_found", "Proyecto no encontrado")
                if user_uuid is not None and project.owner_id != user_uuid:
                    raise DeploymentError("project_not_found", "Proyecto no encontrado")
                deployment_row = session.scalar(
                    select(Deployment).where(Deployment.project_id == project_uuid)
                )
                deployment_payload = None
                if deployment_row:
                    service_urls = {
                        url_key: url_value
                        for url_key, url_value in (("web", deployment_row.web_url), ("api", deployment_row.api_url))
                        if url_value
                    }
                    deployment_payload = {
                        "provider": deployment_row.provider,
                        "status": deployment_row.status,
                        "urls": service_urls,
                        "slug": deployment_row.slug,
                        "updated_at": deployment_row.updated_at.isoformat() if deployment_row.updated_at else None,
                    }
                return {
                    "github_repo_name": project.github_repo_name,
                    "github_branch": project.github_branch,
                    "deployment": deployment_payload,
                }
        except DeploymentError:
            raise
        except Exception as exc:
            raise DeploymentError(
                "deployment_storage_error",
                "No se pudo leer el estado de despliegue",
            ) from exc

    @staticmethod
    def _save_deployment_status(project_id: str, deployment_status: DeploymentStatus) -> None:
        project_uuid = uuid.UUID(project_id)
        service_urls = deployment_status.urls or {}
        with get_sync_session() as session:
            deployment_row = session.scalar(
                select(Deployment).where(Deployment.project_id == project_uuid)
            )
            if deployment_row:
                deployment_row.status = deployment_status.status
                deployment_row.provider = deployment_status.provider
                deployment_row.web_url = service_urls.get("web")
                deployment_row.api_url = service_urls.get("api")
                deployment_row.slug = deployment_status.slug
                deployment_row.updated_at = datetime.now(UTC)
            else:
                session.add(
                    Deployment(
                        project_id=project_uuid,
                        status=deployment_status.status,
                        provider=deployment_status.provider,
                        web_url=service_urls.get("web"),
                        api_url=service_urls.get("api"),
                        slug=deployment_status.slug,
                    )
                )
            session.flush()

    @staticmethod
    def _parse_deployment_status(raw_deployment: Any) -> DeploymentStatus | None:
        if not raw_deployment:
            return None
        try:
            return DeploymentStatus.model_validate(raw_deployment)
        except Exception:
            return None

    @staticmethod
    def _resolve_render_service_slug(
        current_status: DeploymentStatus | None,
        github_repo: str,
        project_id: str,
    ) -> str:
        if current_status and current_status.slug:
            return current_status.slug
        repository_short_name = github_repo.split("/")[-1] if github_repo else ""
        return build_render_service_slug(repository_short_name, id_suffix=project_id)

    # ── Estado + links para el front ──────────────────────────────────────

    def _build_state_from_project(
        self,
        user_id: str,
        project_id: str,
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str], str]:
        project_state = self._load_project_deployment_state(project_id, user_id=user_id)
        github_repo = (project_state.get("github_repo_name") or "").strip()
        one_click_deploy_url = build_render_one_click_deploy_url(github_repo) if github_repo else None
        current_status = self._parse_deployment_status(project_state.get("deployment"))
        service_slug = self._resolve_render_service_slug(current_status, github_repo, project_id)
        expected_urls = build_expected_render_urls(service_slug) if service_slug else {}
        return current_status, one_click_deploy_url, expected_urls, service_slug

    def get_state(
        self, user_id: str, project_id: str
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str]]:
        current_status, one_click_deploy_url, expected_urls, _service_slug = self._build_state_from_project(
            user_id, project_id
        )
        return current_status, one_click_deploy_url, expected_urls

    def update_status(
        self,
        user_id: str,
        project_id: str,
        payload: DeploymentUpdateRequest,
    ) -> tuple[DeploymentStatus, str | None, dict[str, str]]:
        current_status, one_click_deploy_url, expected_urls, service_slug = self._build_state_from_project(
            user_id, project_id
        )

        merged_urls: dict[str, str] = dict(current_status.urls) if current_status and current_status.urls else {}
        for url_key, url_value in (payload.urls or {}).items():
            if url_value:
                merged_urls[url_key] = url_value.strip()

        next_status = payload.status or (current_status.status if current_status else STATUS_LIVE)

        updated_status = DeploymentStatus(
            provider="render_blueprint",
            status=next_status,
            urls=merged_urls,
            slug=service_slug,
        )
        self._save_deployment_status(project_id, updated_status)
        return updated_status, one_click_deploy_url, expected_urls
