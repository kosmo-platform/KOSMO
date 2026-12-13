"""Workspace-scoped opt-in deployment for KOSMO's generated Render Blueprint."""
from __future__ import annotations

import base64
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit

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
TRACKED_PROVIDER = "render_tracked"
_COMMIT = re.compile(r"[a-f0-9]{40}")
_REPO = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+")
_FAILED_DEPLOYS = {"build_failed", "pre_deploy_failed", "update_failed", "canceled"}
_SERVICE_SUFFIXES = {"static_site": "web", "web_service": "api"}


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
        if previous in {
            render_yaml_for("fastapi-react", slug, engine=engine, legacy=legacy).strip()
            for legacy in (False, True)
        }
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


def _github_tip(repo: str, branch: str, token: str | None) -> str | None:
    if not token or not repo.startswith("https://github.com/"):
        return None
    repo_name = repo.removeprefix("https://github.com/")
    if not _REPO.fullmatch(repo_name) or repo_name.split("/")[-1] in {".", ".."}:
        return None
    try:
        response = httpx.get(
            f"https://api.github.com/repos/{repo_name}/commits/{quote(branch, safe='')}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.sha"},
            timeout=6.0, follow_redirects=False,
        )
        sha = response.text.strip()
        if response.is_success and _COMMIT.fullmatch(sha):
            return sha
    except httpx.HTTPError:
        pass
    return None


def _deployment_warning(services: dict[str, dict]) -> str | None:
    if any(s.get("autoDeployTrigger") == "off" or s.get("autoDeploy") in (False, "no") for s in services.values()):
        return "render_autodeploy_off"
    for service in services.values():
        filters = service.get("buildFilter") or {}
        if (service.get("rootDir") or "").strip("./") or filters.get("paths") or filters.get("ignoredPaths"):
            return "render_autodeploy_filtered"
    if any(s.get("autoDeployTrigger") == "checksPass" for s in services.values()):
        return "render_autodeploy_checks"
    return None


def _service_deployment_status(
    client: RenderClient, state: DeploymentStatus, services: dict[str, dict],
    expected_urls: dict[str, str], repo: str, branch: str, github_token: str | None,
) -> DeploymentStatus:
    if any(
        (service.get("repo") or "").rstrip("/").removesuffix(".git").lower() != repo.lower()
        or service.get("branch") != branch for service in services.values()
    ):
        state.status, state.error = "failed", "render_service_branch_mismatch"
        return state
    if any(s.get("suspended") == "suspended" for s in services.values()):
        state.status, state.error = "failed", "render_service_suspended"
        return state

    state.warning = _deployment_warning(services)
    with ThreadPoolExecutor(max_workers=3) as pool:
        build_futures = {kind: pool.submit(client.deployment, service.get("id")) for kind, service in services.items()}
        tip_future = pool.submit(_github_tip, repo, branch, github_token)
        builds = [future.result() for future in build_futures.values()]
        latest = tip_future.result()
    if any(build.get("status") in _FAILED_DEPLOYS for build in builds):
        state.status, state.error = "failed", "render_build_failed"
        return state
    if not all(build.get("status") == "live" for build in builds):
        return state
    commits = [(build.get("commit") or {}).get("id", "") for build in builds]
    commit = commits[0]
    if commit != commits[1] or not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return state

    urls = {
        kind: _public_service_url((service.get("serviceDetails") or {}).get("url") or "")
        for kind, service in services.items()
    }
    if None in urls.values():
        return state
    if urls != expected_urls:
        state.status, state.error = "failed", "render_hostname_conflict"
        return state
    state.urls = expected_urls
    state.commit_sha = commit
    if not latest or latest == commit:
        state.status = "live"
    return state


def _render_status(client: RenderClient, binding: dict[str, str], github_token: str | None = None) -> DeploymentStatus:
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

    service_refs = [
        resource for resource in blueprint.get("resources", []) or []
        if resource.get("type") in _SERVICE_SUFFIXES
    ]
    if sorted(resource["type"] for resource in service_refs) != sorted(_SERVICE_SUFFIXES):
        return state
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            _SERVICE_SUFFIXES[resource["type"]]: pool.submit(client.service, resource.get("id"))
            for resource in service_refs
        }
        services = {kind: future.result() for kind, future in futures.items()}
    return _service_deployment_status(
        client, state, services, build_expected_render_urls(binding["slug"]),
        binding["repo"], binding["branch"], github_token,
    )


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
                    if row.status == "live":
                        raise RenderError("render_blueprint_mismatch", 409)
                else:
                    binding = dict(row.render_blueprint)
            if "id" in binding:
                try:
                    existing_bp = client.blueprint(render_id(binding["id"], "exs"))
                    if not _matches_binding(existing_bp, binding):
                        raise RenderError("render_blueprint_mismatch", 409)
                except RenderError as exc:
                    if exc.code == "render_not_available":
                        binding.pop("id", None)
                        binding.pop("dashboard_url", None)
                    else:
                        raise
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
                row.slug = binding["slug"]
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
    def status(key: str | None, binding: dict[str, str], github_token: str | None = None) -> DeploymentStatus:
        if not key:
            return DeploymentStatus(
                provider=PROVIDER, status="failed", error="render_connect_required",
                dashboard_url=_dashboard_url(binding),
            )
        try:
            return _render_status(RenderClient(key), binding, github_token)
        except RenderError as exc:
            return DeploymentStatus(
                provider=PROVIDER, status="failed", error=exc.code, dashboard_url=_dashboard_url(binding),
            )

    @staticmethod
    def track_existing(
        key: str, repo_name: str, branch: str, slug: str, github_token: str | None,
    ) -> DeploymentStatus | None:
        """Read a pair created from render.yaml in the connected workspace."""
        client = RenderClient(key)
        names_by_type = {kind: f"{slug}-{suffix}" for kind, suffix in _SERVICE_SUFFIXES.items()}
        matches = [
            service
            for service in client.services_by_name(*names_by_type.values())
            if service.get("name") == names_by_type.get(service.get("type"))
        ]
        if not matches:
            return None
        services_by_type = {service["type"]: service for service in matches}
        if len(matches) != len(services_by_type):
            raise RenderError("render_conflict", 409)

        dashboard = next((s.get("dashboardUrl") for s in services_by_type.values() if s.get("dashboardUrl")), None)
        state = DeploymentStatus(
            provider=TRACKED_PROVIDER, status="deploying",
            dashboard_url=dashboard if isinstance(dashboard, str) and dashboard.startswith(
                "https://dashboard.render.com/"
            ) else "https://dashboard.render.com/",
        )
        if services_by_type.keys() != names_by_type.keys():
            return state
        services = {_SERVICE_SUFFIXES[kind]: service for kind, service in services_by_type.items()}
        return _service_deployment_status(
            client, state, services, build_expected_render_urls(slug),
            f"https://github.com/{repo_name}", branch, github_token,
        )
