"""DeploymentService — estado del despliegue a Render SIN API key (flujo Blueprint).

Flujo (estilo BESSER / 1-Click de Render):
  1. codegen genera render.yaml + Dockerfile deterministas y los pushea a GitHub.
  2. El usuario pulsa "Desplegar": el front abre
     https://render.com/deploy?repo=https://github.com/{repo} (el wizard de Render lee
     el render.yaml, pide conectar GitHub si hace falta y crear los servicios — sin API
     key y sin tarjeta para instancias Free).
  3. El usuario confirma/pega la URL de la app → KOSMO la guarda en la tabla deployments.
  4. Pushes siguientes: Render re-despliega automáticamente (autoDeployTrigger: commit).
     KOSMO no necesita poll: las URLs son deterministas ({slug}-api/-web.onrender.com).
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


def slugify(name: str, salt: str | None = None) -> str:
    """Slug determinista para nombres de servicio/URLs de Render ([a-z0-9-])."""
    slug_text = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    slug_text = re.sub(r"-{2,}", "-", slug_text)
    if salt:
        clean_salt = re.sub(r"[^a-z0-9]+", "", str(salt).strip().lower())[:6]
        if clean_salt and not slug_text.endswith(clean_salt):
            slug_text = f"{slug_text[:25]}-{clean_salt}".strip("-") if slug_text else clean_salt
    slug_text = slug_text[:40].strip("-")
    return slug_text or "app"


def deploy_url_for(repo: str) -> str:
    """Enlace 1-Click de Render (Blueprint) para el repo."""
    return f"https://render.com/deploy?repo=https://github.com/{repo}"


def expected_urls_for(slug: str) -> dict[str, str]:
    """URLs deterministas de los servicios definidos en el render.yaml generado."""
    return {
        "api": f"https://{slug}-api.onrender.com",
        "web": f"https://{slug}-web.onrender.com",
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
                    urls = {
                        url_key: url_value
                        for url_key, url_value in (("web", deployment_row.web_url), ("api", deployment_row.api_url))
                        if url_value
                    }
                    deployment_payload = {
                        "provider": deployment_row.provider,
                        "status": deployment_row.status,
                        "urls": urls,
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
    def _save(project_id: str, deployment: DeploymentStatus) -> None:
        project_uuid = uuid.UUID(project_id)
        urls = deployment.urls or {}
        with get_sync_session() as session:
            deployment_row = session.scalar(
                select(Deployment).where(Deployment.project_id == project_uuid)
            )
            if deployment_row:
                deployment_row.status = deployment.status
                deployment_row.provider = deployment.provider
                deployment_row.web_url = urls.get("web")
                deployment_row.api_url = urls.get("api")
                deployment_row.slug = deployment.slug
                deployment_row.updated_at = datetime.now(UTC)
            else:
                session.add(
                    Deployment(
                        project_id=project_uuid,
                        status=deployment.status,
                        provider=deployment.provider,
                        web_url=urls.get("web"),
                        api_url=urls.get("api"),
                        slug=deployment.slug,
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
    def _resolve_slug_from_state(
        current: DeploymentStatus | None,
        repo: str,
        project_id: str,
    ) -> str:
        if current and current.slug:
            return current.slug
        repo_short_name = repo.split("/")[-1] if repo else ""
        return slugify(repo_short_name, salt=project_id)

    # ── Estado + links para el front ──────────────────────────────────────

    def _build_state_from_project(
        self,
        user_id: str,
        project_id: str,
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str], str]:
        project_state = self._load_project_deployment_state(project_id, user_id=user_id)
        repo = (project_state.get("github_repo_name") or "").strip()
        deploy_url = deploy_url_for(repo) if repo else None
        current = self._parse_deployment_status(project_state.get("deployment"))
        slug = self._resolve_slug_from_state(current, repo, project_id)
        expected_urls = expected_urls_for(slug) if slug else {}
        return current, deploy_url, expected_urls, slug

    def get_state(
        self, user_id: str, project_id: str
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str]]:
        current, deploy_url, expected_urls, _slug = self._build_state_from_project(user_id, project_id)
        return current, deploy_url, expected_urls

    def update_status(
        self,
        user_id: str,
        project_id: str,
        payload: DeploymentUpdateRequest,
    ) -> tuple[DeploymentStatus, str | None, dict[str, str]]:
        current, deploy_url, expected_urls, slug = self._build_state_from_project(user_id, project_id)

        merged_urls: dict[str, str] = dict(current.urls) if current and current.urls else {}
        for key, url_value in (payload.urls or {}).items():
            if url_value:
                merged_urls[key] = url_value.strip()

        status = payload.status or (current.status if current else STATUS_LIVE)

        updated = DeploymentStatus(
            provider="render_blueprint",
            status=status,
            urls=merged_urls,
            slug=slug,
        )
        self._save(project_id, updated)
        return updated, deploy_url, expected_urls
