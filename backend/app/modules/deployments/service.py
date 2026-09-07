"""DeploymentService — estado del despliegue a Render SIN API key (flujo Blueprint).

Flujo (estilo BESSER / 1-Click de Render):
  1. codegen genera render.yaml + Dockerfile deterministas y los pushea a GitHub.
  2. El usuario pulsa "Desplegar": el front abre
     https://render.com/deploy?repo=https://github.com/{repo} (el wizard de Render lee
     el render.yaml, pide conectar GitHub si hace falta y crear los servicios — sin API
     key y sin tarjeta para instancias Free).
  3. El usuario confirma/pega la URL de la app → KOSMO la guarda en projects.deployment.
  4. Pushes siguientes: Render re-despliega automáticamente (autoDeployTrigger: commit).
     KOSMO no necesita poll: las URLs son deterministas ({slug}-api/-web.onrender.com).

Decisión de arquitectura: la API de Render se descartó porque su creación programática
de servicios exige tarjeta (402 PaymentRequired documentado en el OpenAPI). Este módulo
es SOLO gestor de estado: sin cliente HTTP a Render.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

from app.db.supabase import get_supabase_user_client
from app.modules.deployments.schemas import (
    STATUS_AWAITING,
    STATUS_LIVE,
    DeploymentStatus,
    DeploymentUpdateRequest,
)

logger = logging.getLogger("deployments")


def slugify(name: str) -> str:
    """Slug determinista para nombres de servicio/URLs de Render ([a-z0-9-])."""
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:40]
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
    def _project_row(access_token: str, project_id: str) -> dict[str, Any]:
        client = get_supabase_user_client(access_token)
        try:
            row = (
                client.table("projects")
                .select("github_repo_name,github_branch,deployment")
                .eq("id", project_id)
                .maybe_single()
                .execute()
            )
        except Exception as exc:
            raise DeploymentError(
                "deployment_storage_error",
                f"No se pudo leer el estado de despliegue (¿migración pendiente?): {exc}",
            ) from exc
        if not row or not getattr(row, "data", None):
            raise DeploymentError("project_not_found", "Proyecto no encontrado")
        return row.data

    @staticmethod
    def _save(access_token: str, project_id: str, deployment: DeploymentStatus) -> None:
        deployment.updated_at = datetime.now(UTC).isoformat()
        client = get_supabase_user_client(access_token)
        client.table("projects").update(
            {"deployment": json.loads(deployment.model_dump_json())}
        ).eq("id", project_id).execute()

    @staticmethod
    def get_deployment(access_token: str, user_id: str, project_id: str) -> DeploymentStatus | None:
        raw = DeploymentService._project_row(access_token, project_id).get("deployment")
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
        row = self._project_row(access_token, project_id)
        repo = (row.get("github_repo_name") or "").strip()
        deployment = self.get_deployment(access_token, user_id, project_id)

        if not repo:
            return deployment, None, {}

        slug = slugify(repo.split("/")[-1])
        return deployment, deploy_url_for(repo), expected_urls_for(slug)

    # ── Confirmación manual del wizard ────────────────────────────────────

    def update(
        self,
        access_token: str,
        user_id: str,
        project_id: str,
        payload: DeploymentUpdateRequest,
    ) -> DeploymentStatus:
        row = self._project_row(access_token, project_id)
        repo = (row.get("github_repo_name") or "").strip()
        if not repo:
            raise DeploymentError(
                "github_repo_missing", "Vincula un repositorio antes de desplegar"
            )

        current = self.get_deployment(access_token, user_id, project_id)
        slug = slugify(repo.split("/")[-1])

        urls = {k: v for k, v in (payload.urls or {}).items() if k in ("web", "api")}
        if not urls and payload.status == STATUS_LIVE:
            # Sin URLs confirmadas: se asumen las deterministas del blueprint generado.
            urls = expected_urls_for(slug)

        deployment = DeploymentStatus(
            provider="render_blueprint",
            status=payload.status,
            urls=urls,
            slug=slug,
        )
        self._save(access_token, project_id, deployment)

        verb = "Confirmado despliegue" if payload.status == STATUS_LIVE else "Estado de despliegue"
        logger.info(
            "%s: project=%s status=%s urls=%s (prev=%s)",
            verb,
            project_id,
            deployment.status,
            deployment.urls,
            current.status if current else None,
        )
        return deployment


def mark_awaiting(access_token: str, user_id: str, project_id: str) -> DeploymentStatus:
    """Marca el estado `awaiting_blueprint` cuando el usuario abre el 1-Click."""
    return DeploymentService().update(
        access_token,
        user_id,
        project_id,
        DeploymentUpdateRequest(status=STATUS_AWAITING, urls={}),
    )
