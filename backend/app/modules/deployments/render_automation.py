"""Workspace-scoped opt-in deployment for KOSMO's generated Render Blueprint."""
from __future__ import annotations

import base64
import re
import uuid
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from app.db.session import get_sync_session
from app.modules.api_keys.service import ApiKeysService
from app.modules.codegen.templates import (
    AUTOMATIC_RENDER_BLUEPRINT,
    automatic_render_slug,
    automatic_render_yaml,
    render_yaml_for,
)
from app.modules.deployments.models import Deployment
from app.modules.deployments.render_client import RenderClient, RenderError, render_id
from app.modules.deployments.schemas import STATUS_AWAITING_BLUEPRINT, DeploymentStatus
from app.modules.deployments.service import (
    build_expected_render_urls,
    build_render_subdomain_prefix,
)
from app.modules.projects.models import Project

PROVIDER = "render_automatic"
_COMMIT = re.compile(r"[a-f0-9]{40}")
_REPO = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+")
_FAILED_DEPLOYS = {"build_failed", "pre_deploy_failed", "update_failed", "canceled"}


def _github_contents(repo: str, ref: str, path: str, github_token: str | None) -> str | None:
    headers = {"Accept": "application/vnd.github.raw+json"}
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    try:
        response = httpx.get(
            f"https://api.github.com/repos/{repo}/contents/{path}",
            headers=headers, params={"ref": ref}, timeout=10.0, follow_redirects=False,
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        if len(response.content) > 16_384:
            raise RenderError("render_blueprint_modified", 409)
        contents = response.text
        if response.headers.get("Content-Type", "").startswith("application/json"):
            payload = response.json()
            contents = base64.b64decode(payload["content"]).decode("utf-8")
    except (httpx.HTTPError, ValueError, KeyError):
        raise RenderError("render_github_unavailable") from None
    return contents.replace("\r\n", "\n").strip()


def _verify_blueprint(repo: str, ref: str, slug: str, project_id: str, github_token: str | None) -> bool:
    contents = _github_contents(repo, ref, AUTOMATIC_RENDER_BLUEPRINT, github_token)
    if contents is None:
        return False
    if contents not in {
        automatic_render_yaml(slug, project_id, engine).strip() for engine in ("sqlite", "postgres")
    }:
        raise RenderError("render_blueprint_modified", 409)
    return True


def _ensure_automatic_file(repo: str, branch: str, slug: str, project_id: str, github_token: str | None) -> None:
    if _verify_blueprint(repo, branch, slug, project_id, github_token):
        return
    if not github_token:
        raise RenderError("render_blueprint_file_missing", 409)
    previous = _github_contents(repo, branch, "render.yaml", github_token)
    engine = next((
        engine for engine in ("sqlite", "postgres")
        if previous == render_yaml_for("fastapi-react", slug, engine=engine).strip()
    ), None)
    if not engine:
        raise RenderError("render_blueprint_file_missing", 409)
    # GitHub's Contents API refuses to overwrite an existing file without its blob SHA.
    # This also makes a retry safe if a concurrent push added it in the meantime.
    try:
        response = httpx.put(
            f"https://api.github.com/repos/{repo}/contents/{AUTOMATIC_RENDER_BLUEPRINT}",
            headers={"Authorization": f"Bearer {github_token}", "Accept": "application/vnd.github+json"},
            json={
                "branch": branch, "message": "chore: preparar el despliegue automático en Render",
                "content": base64.b64encode(automatic_render_yaml(slug, project_id, engine).encode()).decode("ascii"),
            },
            timeout=10.0, follow_redirects=False,
        )
        if response.status_code == 201:
            return
        if response.status_code in {409, 422} and _verify_blueprint(repo, branch, slug, project_id, github_token):
            return
    except httpx.HTTPError:
        raise RenderError("render_github_unavailable") from None
    raise RenderError("render_blueprint_publish_failed", 409)


def _matches_binding(blueprint: dict, binding: dict[str, str]) -> bool:
    return (
        blueprint.get("ownerId") == binding["workspace"]
        and blueprint.get("name") == binding["name"]
        and (blueprint.get("repo") or "").removesuffix(".git").lower() == binding["repo"].lower()
        and blueprint.get("branch") == binding["branch"]
        and blueprint.get("path") == AUTOMATIC_RENDER_BLUEPRINT
    )


def _public_service_url(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme == "https" and re.fullmatch(r"[a-z0-9-]+\.onrender\.com", parsed.netloc):
        return f"https://{parsed.netloc}"
    return None


def _dashboard_url(binding: dict[str, str]) -> str:
    return binding.get("dashboard_url", "https://dashboard.render.com/")


def _render_status(client: RenderClient, binding: dict[str, str]) -> DeploymentStatus:
    blueprint_id = render_id(binding["id"], "exs")
    state = DeploymentStatus(
        provider=PROVIDER, status="deploying",
        dashboard_url=_dashboard_url(binding),
    )
    blueprint = client.blueprint(blueprint_id)
    if not _matches_binding(blueprint, binding):
        raise RenderError("render_blueprint_mismatch", 409)
    if blueprint.get("status") in {"created", "paused", "error"}:
        state.status = "failed"
        state.error = {
            "created": "render_approval_pending", "paused": "render_blueprint_paused",
            "error": "render_plan_failed",
        }[blueprint["status"]]
        return state

    service_ids = {
        resource.get("type"): resource.get("id")
        for resource in blueprint.get("resources", [])
        if resource.get("type") in {"static_site", "web_service"}
    }
    if len(service_ids) != 2:
        return state
    builds = {kind: client.deployment(service_id) for kind, service_id in service_ids.items()}
    if any(build.get("status") in _FAILED_DEPLOYS for build in builds.values()):
        state.status, state.error = "failed", "render_build_failed"
        return state
    commits = {(build.get("commit") or {}).get("id", "") for build in builds.values()}
    if not all(build.get("status") == "live" for build in builds.values()) or len(commits) != 1:
        return state
    commit = commits.pop()
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return state

    urls = {}
    for kind, service_id in service_ids.items():
        service = client.service(service_id)
        url = _public_service_url((service.get("serviceDetails") or {}).get("url") or "")
        if not url:
            return state
        urls["web" if kind == "static_site" else "api"] = url
    if urls != build_expected_render_urls(binding["slug"]):
        state.status, state.error = "failed", "render_hostname_conflict"
        return state
    state.urls = urls
    state.status, state.commit_sha = "live", commit
    return state


class RenderAutomation:
    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        self.keys = ApiKeysService()

    def key(self) -> str | None:
        return self.keys.get_key(self.user_id, "render")

    def start(self, project_id: str) -> DeploymentStatus:
        key = self.key()
        if not key:
            raise RenderError("render_connect_required", 409)
        client = RenderClient(key)
        workspace = client.workspace()
        github_token = self.keys.get_key(self.user_id, "github")
        error = None
        with get_sync_session() as session:
            project = session.scalar(select(Project).where(
                Project.id == uuid.UUID(project_id), Project.owner_id == uuid.UUID(self.user_id),
                Project.deleted_at.is_(None),
            ).with_for_update())
            if project is None:
                raise RenderError("project_not_found", 404)
            repo = (project.github_repo_name or "").strip()
            if not _REPO.fullmatch(repo) or repo.split("/")[-1] in {".", ".."}:
                raise RenderError("render_repo_required", 409)
            branch = project.github_branch or "main"
            slug = build_render_subdomain_prefix(repo.split("/")[-1], str(project.id))
            binding = {
                "name": f"kosmo-{project.id.hex}", "workspace": workspace,
                "repo": f"https://github.com/{repo}", "branch": branch,
                "slug": automatic_render_slug(slug, project_id),
            }
            row = session.scalar(select(Deployment).where(Deployment.project_id == project.id))
            if row and row.status == "live" and not row.render_blueprint:
                raise RenderError("render_manual_existing", 409)
            if row and row.render_blueprint:
                if any(row.render_blueprint.get(k) != v for k, v in binding.items()):
                    raise RenderError("render_blueprint_mismatch", 409)
                binding = dict(row.render_blueprint)
            result = None
            if "id" not in binding:
                blueprint_id = client.find_blueprint(workspace, binding["name"], binding["repo"], branch)
                if not blueprint_id:
                    _ensure_automatic_file(repo, branch, slug, project_id, github_token)
                    result = client.create(workspace, binding["name"], binding["repo"], branch, AUTOMATIC_RENDER_BLUEPRINT)
                    blueprint_id = render_id(result.get("blueprint", {}).get("id"), "exs")
                binding["id"] = blueprint_id
                if row is None:
                    row = Deployment(project_id=project.id)
                    session.add(row)
                row.provider = PROVIDER
                row.status = STATUS_AWAITING_BLUEPRINT
                row.slug = slug
                row.render_blueprint = binding
                session.flush()
            try:
                self._approve_if_needed(client, binding, result, repo, slug, project_id, github_token)
            except RenderError as exc:
                # Keep the ID even when approval fails so a retry can resume the same Blueprint.
                error = exc
            row.render_blueprint = dict(binding)
        if error is not None:
            raise error
        return DeploymentStatus(
            provider=PROVIDER, status="deploying",
            dashboard_url=_dashboard_url(binding),
        )

    @staticmethod
    def _approve_if_needed(
        client: RenderClient, binding: dict[str, str], result: dict | None, repo: str,
        slug: str, project_id: str, github_token: str | None,
    ) -> None:
        blueprint_id = binding["id"]
        blueprint = client.blueprint(blueprint_id)
        if not _matches_binding(blueprint, binding):
            raise RenderError("render_blueprint_mismatch", 409)
        if blueprint.get("status") != "created":
            return
        result = result if result is not None else client.plan(blueprint_id)
        sync = result.get("sync") or {}
        dashboard = sync.get("dashboardUrl")
        if isinstance(dashboard, str) and dashboard.startswith("https://dashboard.render.com/"):
            binding["dashboard_url"] = dashboard
        if result.get("planningOutcome") != "planned" or sync.get("state") != "created":
            raise RenderError("render_plan_failed", 422)
        if sync.get("requiredManualEnvVars"):
            raise RenderError("render_manual_variables", 422)
        sha = (sync.get("commit") or {}).get("id", "")
        if not isinstance(sha, str) or not _COMMIT.fullmatch(sha):
            raise RenderError("render_invalid_response")
        if not _verify_blueprint(repo, sha, slug, project_id, github_token):
            raise RenderError("render_blueprint_file_missing", 409)
        client.approve(blueprint_id)

    @staticmethod
    def status(key: str | None, binding: dict[str, str]) -> DeploymentStatus:
        if not key:
            return DeploymentStatus(
                provider=PROVIDER, status="failed", error="render_connect_required",
                dashboard_url=_dashboard_url(binding),
            )
        try:
            return _render_status(RenderClient(key), binding)
        except RenderError as exc:
            return DeploymentStatus(
                provider=PROVIDER, status="failed", error=exc.code, dashboard_url=_dashboard_url(binding),
            )
