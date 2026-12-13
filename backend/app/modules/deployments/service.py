"""DeploymentService — estado del despliegue a Render SIN API key (flujo Blueprint).

Flujo (estilo BESSER / 1-Click de Render):
  1. codegen genera render.yaml + Dockerfile deterministas y los pushea a GitHub.
  2. El usuario pulsa "Desplegar": el front abre
     https://render.com/deploy?repo=https://github.com/{repo} (el wizard de Render lee
     el render.yaml, pide conectar GitHub si hace falta y crear los servicios — sin API
     key y sin tarjeta para instancias Free).
  3. El usuario confirma/pega la URL de la app → KOSMO la guarda en la tabla deployments.
  4. Pushes siguientes: Render re-despliega automáticamente (autoDeployTrigger: commit).
     KOSMO no necesita poll: las URLs son deterministas ({render_subdomain_prefix}-api/-web.onrender.com).
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.render_naming import build_render_subdomain_prefix
from app.db.session import get_sync_session
from app.modules.deployments.models import Deployment
from app.modules.deployments.schemas import (
    STATUS_LIVE,
    DeploymentStateResponse,
    DeploymentStatus,
    DeploymentUpdateRequest,
)
from app.modules.projects.models import Project

logger = logging.getLogger("deployments")
_TRANSIENT_RENDER_ERRORS = frozenset(
    {"render_rate_limited", "render_unavailable", "render_github_unavailable"}
)


def build_render_one_click_deploy_url(github_repo: str) -> str:
    """Enlace 1-Click de Render (Blueprint) para el repositorio en GitHub."""
    return f"https://render.com/deploy?repo=https://github.com/{github_repo}"


def build_expected_render_urls(render_subdomain_prefix: str) -> dict[str, str]:
    """URLs deterministas de los servicios definidos en el render.yaml generado."""
    return {
        "api": f"https://{render_subdomain_prefix}-api.onrender.com",
        "web": f"https://{render_subdomain_prefix}-web.onrender.com",
    }


class DeploymentError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class DeploymentService:
    # ── Lectura/escritura del estado persistido ───────────────────────────

    @staticmethod
    def _load_project_and_deployment_record(
        project_id: str, user_id: str = ""
    ) -> dict[str, Any]:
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
                        "render_binding": deployment_row.render_blueprint,
                    }
                return {
                    "github_repo_name": project.github_repo_name,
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
    def sync_live_snapshot(project_id: str, live_status: DeploymentStatus, slug: str | None = None) -> None:
        """Persiste en BD la transición `live` detectada vía Render para preservar URLs offline."""
        if live_status.status != STATUS_LIVE or not live_status.urls:
            return
        project_uuid = uuid.UUID(project_id)
        try:
            with get_sync_session() as session:
                deployment_row = session.scalar(
                    select(Deployment).where(Deployment.project_id == project_uuid)
                )
                if deployment_row is None:
                    deployment_row = Deployment(
                        project_id=project_uuid,
                        provider=live_status.provider,
                        status=STATUS_LIVE,
                        web_url=live_status.urls.get("web"),
                        api_url=live_status.urls.get("api"),
                        slug=slug or live_status.slug,
                    )
                    session.add(deployment_row)
                else:
                    deployment_row.provider = live_status.provider
                    deployment_row.status = STATUS_LIVE
                    deployment_row.web_url = live_status.urls.get("web") or deployment_row.web_url
                    deployment_row.api_url = live_status.urls.get("api") or deployment_row.api_url
                    if slug or live_status.slug:
                        deployment_row.slug = slug or live_status.slug
                    deployment_row.updated_at = datetime.now(UTC)
                session.flush()
        except Exception as exc:
            logger.debug("No se pudo sincronizar snapshot live (project=%s): %s", project_id, exc)

    @staticmethod
    def _save_deployment_status(project_id: str, deployment_status: DeploymentStatus) -> None:
        project_uuid = uuid.UUID(project_id)
        service_urls = deployment_status.urls or {}
        with get_sync_session() as session:
            session.scalar(select(Project.id).where(Project.id == project_uuid).with_for_update())
            deployment_row = session.scalar(
                select(Deployment).where(Deployment.project_id == project_uuid)
            )
            if deployment_row:
                if deployment_row.render_blueprint:
                    raise DeploymentError("render_already_managed", "Render administra este despliegue.")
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
    def _parse_deployment_status(persisted_deployment_data: Any) -> DeploymentStatus | None:
        if not persisted_deployment_data:
            return None
        try:
            return DeploymentStatus.model_validate(persisted_deployment_data)
        except Exception:
            return None

    @staticmethod
    def _resolve_render_subdomain_prefix(
        current_status: DeploymentStatus | None,
        github_repo: str,
        project_id: str,
    ) -> str:
        if current_status and current_status.slug:
            return current_status.slug
        repository_short_name = github_repo.split("/")[-1] if github_repo else ""
        return build_render_subdomain_prefix(
            repository_short_name, project_id_suffix=project_id
        )

    # ── Estado + links para el front ──────────────────────────────────────

    def _build_state_from_project(
        self,
        user_id: str,
        project_id: str,
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str], str]:
        project_state = self._load_project_and_deployment_record(project_id, user_id=user_id)
        github_repo = (project_state.get("github_repo_name") or "").strip()
        one_click_deploy_url = (
            build_render_one_click_deploy_url(github_repo)
            if github_repo else None
        )
        current_status = self._parse_deployment_status(project_state.get("deployment"))
        render_subdomain_prefix = self._resolve_render_subdomain_prefix(
            current_status, github_repo, project_id
        )
        expected_urls = (
            build_expected_render_urls(render_subdomain_prefix)
            if render_subdomain_prefix
            else {}
        )
        return current_status, one_click_deploy_url, expected_urls, render_subdomain_prefix

    def get_state(
        self, user_id: str, project_id: str
    ) -> tuple[DeploymentStatus | None, str | None, dict[str, str]]:
        current_status, one_click_deploy_url, expected_urls, _render_subdomain_prefix = (
            self._build_state_from_project(user_id, project_id)
        )
        return current_status, one_click_deploy_url, expected_urls

    @staticmethod
    def _preserve_live_urls_while_deploying(
        candidate_status: DeploymentStatus,
        persisted_status: DeploymentStatus | None,
    ) -> DeploymentStatus:
        if (
            candidate_status.status == "deploying"
            and not candidate_status.urls
            and persisted_status is not None
            and persisted_status.status == STATUS_LIVE
            and persisted_status.urls
        ):
            return candidate_status.model_copy(update={"urls": persisted_status.urls})
        return candidate_status

    def _refresh_bound_render_status(
        self,
        *,
        user_id: str,
        project_id: str,
        automation: Any,
        render_key: str | None,
        repo: str | None,
        branch: str,
        deployment_status: DeploymentStatus,
        persisted_status: DeploymentStatus | None,
        expected_urls: dict[str, str],
    ) -> tuple[DeploymentStatus, dict[str, str]]:
        binding = deployment_status.render_binding or {}
        if binding.get("slug"):
            expected_urls = build_expected_render_urls(binding["slug"])
        expected_repo_url = f"https://github.com/{repo}".lower() if repo else ""
        if binding.get("repo", "").lower() != expected_repo_url or binding.get("branch") != branch:
            return (
                DeploymentStatus(
                    provider=deployment_status.provider,
                    status="failed",
                    error="render_service_branch_mismatch",
                    dashboard_url=binding.get("dashboard_url"),
                ),
                expected_urls,
            )

        github_key = automation.keys.get_key(user_id, "github") if render_key else None
        live_status = automation.status(render_key, binding, github_key)
        if (
            live_status.status == "failed"
            and live_status.error in _TRANSIENT_RENDER_ERRORS
            and persisted_status is not None
            and persisted_status.status == STATUS_LIVE
            and persisted_status.urls
        ):
            return (
                persisted_status.model_copy(
                    update={"warning": live_status.error, "dashboard_url": live_status.dashboard_url}
                ),
                expected_urls,
            )

        refreshed = self._preserve_live_urls_while_deploying(live_status, persisted_status)
        if refreshed.status == STATUS_LIVE and refreshed.urls:
            self.sync_live_snapshot(project_id, refreshed, slug=binding.get("slug"))
        return refreshed, expected_urls

    def _detect_existing_render_services(
        self,
        *,
        user_id: str,
        project_id: str,
        automation: Any,
        render_key: str,
        repo: str,
        branch: str,
        deployment_status: DeploymentStatus | None,
        persisted_status: DeploymentStatus | None,
    ) -> DeploymentStatus | None:
        from app.modules.deployments.render_client import RenderError

        slug = (
            deployment_status.slug
            if deployment_status and deployment_status.slug
            else build_render_subdomain_prefix(repo.split("/")[-1], project_id)
        )
        try:
            github_key = automation.keys.get_key(user_id, "github")
            detected = automation.track_existing(render_key, repo, branch, slug, github_key)
            if not detected:
                return deployment_status
            refreshed = self._preserve_live_urls_while_deploying(detected, persisted_status)
            if refreshed.status == STATUS_LIVE and refreshed.urls:
                self.sync_live_snapshot(project_id, refreshed, slug=slug)
            return refreshed
        except RenderError as error:
            if deployment_status and deployment_status.status in {"awaiting_blueprint", STATUS_LIVE}:
                return deployment_status.model_copy(update={"warning": error.code})
            return deployment_status

    def resolve_project_deployment_state(
        self,
        user_id: str,
        project: Project,
        *,
        automation: Any | None = None,
    ) -> DeploymentStateResponse:
        """Resuelve el estado combinado de Render Blueprint/auto-tracking para un proyecto."""
        from app.modules.deployments.render_automation import RenderAutomation

        project_id = str(project.id)
        deployment_status, one_click_deploy_url, expected_urls = self.get_state(user_id, project_id)
        persisted_status = deployment_status
        active_automation = automation if automation is not None else RenderAutomation(user_id)
        render_key = active_automation.key()
        repo = project.github_repo_name
        branch = project.github_branch or "main"

        if deployment_status and deployment_status.render_binding:
            deployment_status, expected_urls = self._refresh_bound_render_status(
                user_id=user_id,
                project_id=project_id,
                automation=active_automation,
                render_key=render_key,
                repo=repo,
                branch=branch,
                deployment_status=deployment_status,
                persisted_status=persisted_status,
                expected_urls=expected_urls,
            )
        elif render_key and repo:
            deployment_status = self._detect_existing_render_services(
                user_id=user_id,
                project_id=project_id,
                automation=active_automation,
                render_key=render_key,
                repo=repo,
                branch=branch,
                deployment_status=deployment_status,
                persisted_status=persisted_status,
            )

        return DeploymentStateResponse(
            project_id=project_id,
            deployment=deployment_status,
            deploy_url=one_click_deploy_url,
            expected_urls=expected_urls,
            render_connected=bool(render_key),
        )

    def update_status(
        self,
        user_id: str,
        project_id: str,
        update_request: DeploymentUpdateRequest,
    ) -> tuple[DeploymentStatus, str | None, dict[str, str]]:
        current_status, one_click_deploy_url, expected_urls, render_subdomain_prefix = (
            self._build_state_from_project(user_id, project_id)
        )

        merged_urls: dict[str, str] = dict(current_status.urls) if current_status and current_status.urls else {}
        for url_key, url_value in (update_request.urls or {}).items():
            if url_value:
                merged_urls[url_key] = url_value.strip()

        next_status = update_request.status or (current_status.status if current_status else STATUS_LIVE)

        updated_status = DeploymentStatus(
            provider="render_blueprint",
            status=next_status,
            urls=merged_urls,
            slug=render_subdomain_prefix,
        )
        self._save_deployment_status(project_id, updated_status)
        return updated_status, one_click_deploy_url, expected_urls
