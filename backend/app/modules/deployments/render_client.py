"""Opt-in client for the Blueprint endpoints used by Render's official CLI."""
from __future__ import annotations

import re
from typing import Any

import httpx

from app.core.external_services import RENDER_API_BASE_URL

RENDER_API = RENDER_API_BASE_URL


class RenderError(Exception):
    def __init__(self, code: str, status: int = 502) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def validate_render_id(value: Any, prefix: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(rf"{prefix}-[a-z0-9]+", value):
        raise RenderError("render_invalid_response")
    return value


class RenderClient:
    def __init__(self, key: str) -> None:
        self._headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = httpx.request(
                method, RENDER_API + path, headers=self._headers,
                timeout=12.0, follow_redirects=False, **kwargs,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            code, public_status = {
                401: ("render_invalid_key", 400),
                402: ("render_billing_required", 402),
                403: ("render_access_denied", 403),
                404: ("render_not_available", 404),
                409: ("render_conflict", 409),
                422: ("render_plan_failed", 422),
                429: ("render_rate_limited", 429),
            }.get(status, ("render_unavailable", 502))
            raise RenderError(code, public_status) from None
        except (httpx.HTTPError, ValueError):
            raise RenderError("render_unavailable") from None

    def workspace(self) -> str:
        rows = self._request("GET", "/owners", params={"limit": 2})
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise RenderError("render_workspace_required", 400)
        owner = rows[0].get("owner")
        if not isinstance(owner, dict):
            raise RenderError("render_invalid_response")
        return validate_render_id(owner.get("id"), r"(?:tea|usr)")

    def find_blueprint(self, workspace: str, name: str, repo: str, branch: str) -> str | None:
        params = {"ownerId": workspace, "limit": 100}
        matches: list[dict[str, Any]] = []
        for _ in range(20):
            rows = self._request("GET", "/blueprints", params=params)
            if not isinstance(rows, list):
                raise RenderError("render_invalid_response")
            for row in rows:
                blueprint = row.get("blueprint") if isinstance(row, dict) else None
                if not isinstance(blueprint, dict):
                    raise RenderError("render_invalid_response")
                if blueprint.get("name") == name:
                    matches.append(blueprint)
                elif (
                    (blueprint.get("repo") or "").removesuffix(".git").lower() == repo.lower()
                    and blueprint.get("branch") == branch
                ):
                    raise RenderError("render_existing_blueprint", 409)
            if len(rows) < 100 or not isinstance(rows[-1], dict) or not rows[-1].get("cursor"):
                break
            params["cursor"] = rows[-1]["cursor"]
        else:
            raise RenderError("render_conflict", 409)
        if len(matches) > 1:
            raise RenderError("render_conflict", 409)
        return validate_render_id(matches[0].get("id"), "exs") if matches else None

    def create(self, workspace: str, name: str, repo: str, branch: str, path: str) -> dict:
        return self._request("POST", "/blueprints", json={
            "ownerId": workspace,
            "name": name,
            "source": {"repo": repo, "branch": branch, "path": path},
            "autoSync": False,
            "existingResources": "create_new",
        })

    def blueprint(self, blueprint_id: str) -> dict:
        return self._request("GET", f"/blueprints/{validate_render_id(blueprint_id, 'exs')}")

    def plan(self, blueprint_id: str) -> dict:
        return self._request("POST", f"/blueprints/{validate_render_id(blueprint_id, 'exs')}/syncs")

    def approve(self, blueprint_id: str) -> dict:
        return self._request("POST", f"/blueprints/{validate_render_id(blueprint_id, 'exs')}/approve", json={})

    def service(self, service_id: str) -> dict:
        return self._request("GET", f"/services/{validate_render_id(service_id, 'srv')}")

    def services_by_name(self, *names: str) -> list[dict]:
        rows = self._request("GET", "/services", params={"name": names, "includePreviews": False, "limit": 100})
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("service"), dict) for row in rows
        ):
            raise RenderError("render_invalid_response")
        return [row["service"] for row in rows if row["service"].get("name") in names]

    def deployment(self, service_id: str) -> dict:
        rows = self._request(
            "GET", f"/services/{validate_render_id(service_id, 'srv')}/deploys", params={"limit": 1}
        )
        if not isinstance(rows, list):
            raise RenderError("render_invalid_response")
        if not rows:
            return {}
        first = rows[0]
        if not isinstance(first, dict) or not isinstance(first.get("deploy"), dict):
            raise RenderError("render_invalid_response")
        return first["deploy"]
