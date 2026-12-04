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
    STATUS_AWAITING,
    STATUS_LIVE,
    DeploymentStatus,
    DeploymentUpdateRequest,
)
from app.modules.projects.models import Project

logger = logging.getLogger("deployments")


def slugify(name: str, salt: str | None = None) -> str:
    """Slug determinista para nombres de servicio/URLs de Render ([a-z0-9-])."""
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    if salt:
        clean_salt = re.sub(r"[^a-z0-9]+", "", str(salt).strip().lower())[:6]
        if clean_salt and not s.endswith(clean_salt):
            s = f"{s[:25]}-{clean_salt}".strip("-") if s else clean_salt
    s = s[:40].strip("-")
    return s or "app"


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
    def _project_row(access_token: str, project_id: str, user_id: str = "") -> dict[str, Any]:
        try:
            p_uuid = uuid.UUID(project_id)
            u_uuid = uuid.UUID(user_id) if user_id else None
            with get_sync_session() as session:
                proj = session.get(Project, p_uuid)
                if not proj or proj.deleted_at is not None:
                    raise DeploymentError("project_not_found", "Proyecto no encontrado")
                if u_uuid is not None and proj.owner_id != u_uuid:
                    raise DeploymentError("project_not_found", "Proyecto no encontrado")
                dep = session.scalar(select(Deployment).where(Deployment.project_id == p_uuid))
                dep_dict = None
                if dep:
                    urls = {
                        k: v
                        for k, v in (("web", dep.web_url), ("api", dep.api_url))
                        if v
                    }
                    dep_dict = {
                        "provider": dep.provider,
                        "status": dep.status,
                        "urls": urls,
                        "slug": dep.slug,
                        "updated_at": dep.updated_at.isoformat() if dep.updated_at else None,
                    }
                return {
                    "github_repo_name": proj.github_repo_name,
                    "github_branch": proj.github_branch,
                    "deployment": dep_dict,
                }
        except DeploymentError:
            raise
        except Exception as exc:
            raise DeploymentError(
                "deployment_storage_error",
                "No se pudo leer el estado de despliegue",
            ) from exc

    @staticmethod
    def _save(access_token: str, project_id: str, deployment: DeploymentStatus) -> None:
        p_uuid = uuid.UUID(project_id)
        urls = deployment.urls or {}
        with get_sync_session() as session:
            row = session.scalar(select(Deployment).where(Deployment.project_id == p_uuid))
            if row:
                row.status = deployment.status
                row.provider = deployment.provider
                row.web_url = urls.get("web")
                row.api_url = urls.get("api")
                row.slug = deployment.slug
                row.updated_at = datetime.now(UTC)
            else:
                session.add(
                    Deployment(
                        project_id=p_uuid,
                        status=deployment.status,
                        provider=deployment.provider,
                        web_url=urls.get("web"),
                        api_url=urls.get("api"),
                        slug=deployment.slug,
                    )
                )
            session.flush()

    @staticmethod
    def get_deployment(access_token: str, user_id: str, project_id: str) -> DeploymentStatus | None:
        raw = DeploymentService._project_row(access_token, project_id, user_id=user_id).get("deployment")
        if not raw:
            return None
        try:
            return DeploymentStatus.model_validate(raw)
        except Exception:
            return None

    # ── Estado + links para el front ──────────────────────────────────────

    def get_state(
        self, access_token: str, user_id: str, project_id: str
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str]]:
        row = self._project_row(access_token, project_id, user_id=user_id)
        repo = (row.get("github_repo_name") or "").strip()
        deploy_url = deploy_url_for(repo) if repo else None

        current = DeploymentService.get_deployment(access_token, user_id, project_id)
        slug = (current.slug if current and current.slug else None) or slugify(repo.split("/")[-1] if repo else "", salt=project_id)
        expected = expected_urls_for(slug) if slug else {}

        return current, deploy_url, expected

    def mark_awaiting_blueprint(
        self, access_token: str, user_id: str, project_id: str
    ) -> tuple[DeploymentStatus, str | None, dict[str, str]]:
        row = self._project_row(access_token, project_id, user_id=user_id)
        repo = (row.get("github_repo_name") or "").strip()
        if not repo:
            raise DeploymentError(
                "repo_not_linked",
                "El proyecto no tiene repositorio de GitHub vinculado.",
            )

        current = DeploymentService.get_deployment(access_token, user_id, project_id)
        slug = (current.slug if current and current.slug else None) or slugify(repo.split("/")[-1], salt=project_id)
        expected = expected_urls_for(slug)

        updated = DeploymentStatus(
            provider="render_blueprint",
            status=STATUS_AWAITING,
            urls=current.urls if current else {},
            slug=slug,
        )
        self._save(access_token, project_id, updated)
        return updated, deploy_url_for(repo), expected

    def update_status(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        payload: DeploymentUpdateRequest,
    ) -> tuple[DeploymentStatus, str | None, dict[str, str]]:
        current, deploy_url, expected = self.get_state(access_token, user_id, project_id)
        slug = (current.slug if current and current.slug else None) or (
            slugify(
                (self._project_row(access_token, project_id, user_id=user_id).get("github_repo_name") or "").split("/")[-1],
                salt=project_id,
            )
        )

        merged_urls: dict[str, str] = dict(current.urls) if current and current.urls else {}
        for key, val in (payload.urls or {}).items():
            if val:
                merged_urls[key] = val.strip()

        status = payload.status or (current.status if current else STATUS_LIVE)

        updated = DeploymentStatus(
            provider="render_blueprint",
            status=status,
            urls=merged_urls,
            slug=slug,
        )
        self._save(access_token, project_id, updated)
        return updated, deploy_url, expected
