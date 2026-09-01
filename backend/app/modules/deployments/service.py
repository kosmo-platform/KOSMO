"""DeploymentService — despliegue del código generado a Render (Fase 8+).

Flujo automático tras el push a GitHub (el usuario solo aporta su API key de Render):
  1. slug determinista desde el repo ({slug}-api / {slug}-web).
  2. workspace (ownerId) desde la API key (GET /v1/owners).
  3. si no existen, crea los servicios con POST /v1/services (web_service docker +
     static_site) apuntando al repo/branch; autoDeploy="yes" → Render despliega solo.
  4. los pushes siguientes auto-despliegan en Render; KOSMO solo hace poll de estado.
  5. estado persistido en projects.deployment (jsonb) — sobrevive recargas.

Errores tipados (códigos estables para el frontend): render_key_missing,
render_auth_failed, render_github_not_connected, render_no_commits,
render_name_conflict, render_rate_limited, render_workspace_missing, github_repo_missing.

NOTA: la API de Render no permite crear Blueprints; se crean los servicios directamente
(v1.18+ OpenAPI verificado). El render.yaml del repo sirve igual para el flujo manual
del dashboard (New → Blueprint → auto-detecta render.yaml).
"""
from __future__ import annotations

import contextlib
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

from app.db.supabase import get_supabase_user_client
from app.modules.api_keys.service import ApiKeysService
from app.modules.deployments.render_client import RenderAPIError, RenderClient
from app.modules.deployments.schemas import (
    STATUS_CREATED,
    STATUS_DEPLOYING,
    STATUS_FAILED,
    DeploymentStatus,
    aggregate_status,
)

logger = logging.getLogger("deployments")


def slugify(name: str) -> str:
    """Slug determinista para nombres de servicio/URLs de Render ([a-z0-9-])."""
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:40]
    return s or "app"


class DeploymentError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class DeploymentService:
    def __init__(self) -> None:
        self._keys_service = ApiKeysService()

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
            # Incluye el caso "columna deployment inexistente" (migración pendiente):
            # el endpoint responde un error tipado en vez de un 500 opaco.
            raise DeploymentError(
                "deployment_storage_error",
                f"No se pudo leer el estado de despliegue (¿migración pendiente?): {exc}",
            ) from exc
        if not row.data:
            raise DeploymentError("project_not_found", "Proyecto no encontrado")
        return row.data

    @staticmethod
    def get_deployment(access_token: str, user_id: str, project_id: str) -> DeploymentStatus | None:
        raw = DeploymentService._project_row(access_token, project_id).get("deployment")
        if not raw:
            return None
        try:
            return DeploymentStatus.model_validate(raw)
        except Exception:
            return None

    @staticmethod
    def _save_deployment(access_token: str, project_id: str, deployment: DeploymentStatus) -> None:
        deployment.updated_at = datetime.now(UTC).isoformat()
        client = get_supabase_user_client(access_token)
        client.table("projects").update(
            {"deployment": json.loads(deployment.model_dump_json())}
        ).eq("id", project_id).execute()

    # ── Payloads deterministas de los servicios ───────────────────────────

    @staticmethod
    def _api_service_payload(
        slug: str, repo: str, branch: str, owner_id: str, web_url: str
    ) -> dict[str, Any]:
        return {
            "type": "web_service",
            "name": f"{slug}-api",
            "ownerId": owner_id,
            "repo": f"https://github.com/{repo}",
            "branch": branch,
            "autoDeploy": "yes",
            "envVars": [
                {"key": "DATABASE_URL", "value": "sqlite:////data/app.db"},
                {
                    "key": "BACKEND_CORS_ORIGINS",
                    "value": f"{web_url},http://localhost:5173,http://localhost:3000",
                },
                {"key": "PYTHON_VERSION", "value": "3.12.0"},
            ],
            "serviceDetails": {
                "runtime": "docker",
                "plan": "free",
                "healthCheckPath": "/health",
                "disk": {"name": f"{slug}-data", "mountPath": "/data", "sizeGB": 1},
                "envSpecificDetails": {"dockerfilePath": "./Dockerfile", "dockerContext": "."},
            },
        }

    @staticmethod
    def _web_service_payload(slug: str, repo: str, branch: str, owner_id: str, api_url: str) -> dict[str, Any]:
        return {
            "type": "static_site",
            "name": f"{slug}-web",
            "ownerId": owner_id,
            "repo": f"https://github.com/{repo}",
            "branch": branch,
            "rootDir": "src/frontend",
            "autoDeploy": "yes",
            "envVars": [{"key": "VITE_API_URL", "value": api_url}],
            "serviceDetails": {
                "buildCommand": "bun install && bun run build",
                "publishPath": "dist",
            },
        }

    # ── Flujo de despliegue ───────────────────────────────────────────────

    def deploy(self, access_token: str, user_id: str, project_id: str) -> DeploymentStatus:
        row = self._project_row(access_token, project_id)
        repo = (row.get("github_repo_name") or "").strip()
        if not repo:
            raise DeploymentError("github_repo_missing", "Vincula un repositorio antes de desplegar")
        branch = (row.get("github_branch") or "main").strip() or "main"

        api_key = self._keys_service.get_keys(access_token, user_id).get("render")
        if not api_key:
            raise DeploymentError(
                "render_key_missing",
                "Configura tu API Key de Render en Ajustes → API Keys (Integraciones)",
            )

        slug = slugify(repo.split("/")[-1])
        api_url = f"https://{slug}-api.onrender.com"
        web_url = f"https://{slug}-web.onrender.com"

        client = RenderClient(api_key)
        try:
            owners = client.owners()
            if not owners:
                raise DeploymentError(
                    "render_workspace_missing",
                    "Tu API key de Render no tiene acceso a ningún workspace",
                )
            owner_id = owners[0].get("id") or owners[0].get("owner", {}).get("id")
            if not owner_id:
                raise DeploymentError("render_workspace_missing", "No se pudo obtener tu workspace de Render")

            api_service = _find_or_create(
                client, owner_id, f"{slug}-api", "web_service",
                self._api_service_payload(slug, repo, branch, owner_id, web_url),
            )
            web_service = _find_or_create(
                client, owner_id, f"{slug}-web", "static_site",
                self._web_service_payload(slug, repo, branch, owner_id, api_url),
            )
        except RenderAPIError as exc:
            raise DeploymentError(exc.code, exc.message) from exc
        finally:
            client.close()

        deployment = DeploymentStatus(
            provider="render",
            status=STATUS_DEPLOYING,
            owner_id=owner_id,
            service_ids={
                "api": api_service.get("id", ""),
                "web": web_service.get("id", ""),
            },
            urls={"api": api_url, "web": web_url},
            slug=slug,
        )
        self._save_deployment(access_token, project_id, deployment)

        # Una lectura fresca: si Render ya reporta estados, reflejarlos de inmediato.
        with contextlib.suppress(Exception):
            return self.refresh_status(access_token, user_id, project_id)
        return deployment

    def refresh_status(self, access_token: str, user_id: str, project_id: str) -> DeploymentStatus:
        """Poll del estado real en Render (deploys de ambos servicios) + actualización persistida."""
        deployment = self.get_deployment(access_token, user_id, project_id)
        if deployment is None:
            return DeploymentStatus(status=STATUS_CREATED)

        api_key = self._keys_service.get_keys(access_token, user_id).get("render")
        if not api_key:
            return deployment

        service_ids = [sid for sid in deployment.service_ids.values() if sid]
        if not service_ids:
            return deployment

        client = RenderClient(api_key)
        render_states: list[str] = []
        urls = dict(deployment.urls)
        try:
            for sid in service_ids:
                deploy = client.latest_deploy(sid)
                if deploy:
                    render_states.append(str(deploy.get("status") or ""))
                with contextlib.suppress(RenderAPIError):
                    details = client.get_service(sid)
                    sd = details.get("serviceDetails") or {}
                    if isinstance(sd, dict) and sd.get("url"):
                        key = "api" if details.get("type") == "web_service" else "web"
                        urls[key] = str(sd["url"])
                    if details.get("suspended") == "suspended":
                        render_states.append("deactivated")
        except RenderAPIError as exc:
            if exc.code == "render_auth_failed":
                deployment.error_code = exc.code
                deployment.error = exc.message
                deployment.status = STATUS_FAILED
                self._save_deployment(access_token, project_id, deployment)
                return deployment
            logger.warning("refresh_status de Render falló (%s): %s", exc.code, exc.message)
        finally:
            client.close()

        next_status = aggregate_status(render_states)
        unchanged = next_status == deployment.status and urls == deployment.urls
        deployment.status = next_status
        deployment.urls = urls
        # Solo escribir cuando algo cambió (el poll del front es cada 10 s).
        if not unchanged:
            self._save_deployment(access_token, project_id, deployment)
        return deployment

    def render_configured(self, access_token: str, user_id: str) -> bool:
        return bool(self._keys_service.get_keys(access_token, user_id).get("render"))


def _find_or_create(
    client: RenderClient,
    owner_id: str,
    name: str,
    service_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Reutiliza el servicio si ya existe en el workspace (idempotente entre runs)."""
    existing = client.find_services(owner_id, name, service_type)
    if existing:
        return existing[0]
    created = client.create_service(payload)
    return created if isinstance(created, dict) else {}
