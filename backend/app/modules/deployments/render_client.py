"""Cliente HTTP puro de la API pública de Render (api.render.com/v1).

Sin lógica de negocio: solo transporte + parseo defensivo + errores tipados.
Contrato verificado contra el OpenAPI oficial (render-public-api-1.json):
  - GET  /v1/owners                          → workspaces de la API key
  - GET  /v1/services?ownerId=&name=&type=   → búsqueda por nombre
  - POST /v1/services                        → crea web_service/static_site desde repo GitHub
  - GET  /v1/services/{id}                   → detalles (serviceDetails.url, slug, dashboardUrl)
  - GET  /v1/services/{id}/deploys?limit=1   → último deploy (status enum render)
  - POST /v1/services/{id}/deploys           → trigger de redeploy (best-effort)
"""
from __future__ import annotations

import contextlib
from typing import Any

import httpx

RENDER_API = "https://api.render.com/v1"
TIMEOUT = 30.0


class RenderAPIError(Exception):
    """Error tipado de la API de Render: code es estable para el frontend."""

    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


def _map_error(status: int, body: Any) -> RenderAPIError:
    message = ""
    if isinstance(body, dict):
        message = str(body.get("message") or body.get("error") or "").strip()
    if not message:
        message = f"HTTP {status}"
    lowered = message.lower()

    if status in (401, 403):
        return RenderAPIError("render_auth_failed", "Tu API key de Render no es válida o expiró", status)
    if "github" in lowered or "git provider" in lowered or "connected" in lowered or "unauthorized repo" in lowered:
        return RenderAPIError(
            "render_github_not_connected",
            "Conecta tu cuenta de GitHub en Render (Account Settings → Git Providers)",
            status,
        )
    if "already exists" in lowered or "not unique" in lowered or ("name" in lowered and "taken" in lowered):
        return RenderAPIError(
            "render_name_conflict", f"Ya existe un servicio con ese nombre en tu cuenta Render: {message}", status
        )
    if "commit" in lowered or ("empty" in lowered and "branch" in lowered):
        return RenderAPIError(
            "render_no_commits", "El repositorio aún no tiene commits para desplegar", status
        )
    if status == 429:
        return RenderAPIError("render_rate_limited", "Límite de peticiones de la API de Render alcanzado", status)
    return RenderAPIError("render_api_error", f"Render: {message[:400]}", status)


class RenderClient:
    def __init__(self, api_key: str) -> None:
        self._client = httpx.Client(
            base_url=RENDER_API,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=TIMEOUT,
        )

    def close(self) -> None:
        self._client.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise RenderAPIError("render_network_error", f"No se pudo contactar la API de Render: {exc}") from exc
        if response.status_code >= 400:
            body: Any = None
            try:
                body = response.json()
            except Exception:
                body = response.text
            raise _map_error(response.status_code, body)
        return response.json()

    # ── Workspaces ────────────────────────────────────────────────────────

    def owners(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/owners")
        owners = data if isinstance(data, list) else (data.get("owner") or data.get("owners") or [])
        return [o for o in owners if isinstance(o, dict)]

    # ── Services ──────────────────────────────────────────────────────────

    def find_services(self, owner_id: str, name: str, service_type: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"ownerId": owner_id, "name": name, "limit": "20"}
        if service_type:
            params["type"] = service_type
        data = self._request("GET", "/services", params=params)
        return data if isinstance(data, list) else []

    def create_service(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/services", json=payload)

    def get_service(self, service_id: str) -> dict[str, Any]:
        return self._request("GET", f"/services/{service_id}")

    def latest_deploy(self, service_id: str) -> dict[str, Any] | None:
        data = self._request("GET", f"/services/{service_id}/deploys", params={"limit": "1"})
        if isinstance(data, list) and data:
            first = data[0]
            return first if isinstance(first, dict) else None
        if isinstance(data, dict):
            return data.get("deploy") or None
        return None

    def trigger_deploy(self, service_id: str) -> None:
        """Redeploy manual (best-effort: Render auto-despliega en cada push de todas formas)."""
        with contextlib.suppress(RenderAPIError):
            self._request("POST", f"/services/{service_id}/deploys", json={})
