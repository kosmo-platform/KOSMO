import base64
import contextlib
import contextvars
import os
import re
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.errors import http_error
from app.core.external_services import GITHUB_API_BASE_URL
from app.core.git_security import (
    GIT_ENV_ALLOWLIST,
    build_sanitized_git_environment,
    sanitize_git_workspace,
)
from app.db.session import get_sync_session
from app.modules.api_keys.service import ApiKeysService
from app.modules.github.device_flow import GitHubDeviceFlow
from app.modules.github.schemas import (
    GitFile,
    GitHubStatusResponse,
    GitPushRequest,
    GitRepoInfo,
    ProjectSpecsPullResponse,
    ProjectSpecsPushResponse,
    UpdatedSpecificationDocument,
)
from app.modules.projects.models import INTERNAL_DOCUMENT_KEYS, Document, Project, Spec
from app.modules.projects.specs_repository_layout import (
    build_project_specs_files,
    resolve_document_from_repo_path,
)

GITHUB_API = GITHUB_API_BASE_URL
GITHUB_HEADERS = {"Accept": "application/vnd.github.v3+json"}

MAX_PUSH_RETRIES = 3
_REPOSITORY_SLUG_RE = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+")
_GIT_COMMIT_SHA_RE = re.compile(r"[a-f0-9]{40}")
_GIT_PROCESS_CB: contextvars.ContextVar[Any] = contextvars.ContextVar("_GIT_PROCESS_CB", default=None)


class GitHubService:
    def __init__(self):
        self.api_keys_service = ApiKeysService()
        self.device_flow = GitHubDeviceFlow(self.api_keys_service)

    # ── Status ────────────────────────────────────────────────────────────

    def get_status(self, access_token: str, user_id: str) -> GitHubStatusResponse:
        keys = self.api_keys_service.get_keys(access_token, user_id)
        gh_token = keys.get("github")
        if not gh_token:
            return GitHubStatusResponse(connected=False, error="not_configured")

        try:
            response = httpx.get(
                f"{GITHUB_API}/user",
                headers={**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"},
                timeout=5.0,
            )
            if response.status_code == 200:
                data = response.json()
                return GitHubStatusResponse(
                    connected=True,
                    username=data.get("login"),
                    avatar_url=data.get("avatar_url"),
                )
            if response.status_code == 401:
                self.api_keys_service.delete_key(access_token, user_id, "github")
                return GitHubStatusResponse(connected=False, error="not_configured")
            return GitHubStatusResponse(connected=False, error="unknown")
        except Exception:
            return GitHubStatusResponse(connected=False, error="network_error")

    # ── Repos ─────────────────────────────────────────────────────────────

    def list_repos(self, access_token: str, user_id: str) -> list[GitRepoInfo]:
        gh_token = self._get_gh_token(access_token, user_id)

        try:
            repos: list[GitRepoInfo] = []
            url = f"{GITHUB_API}/user/repos?sort=updated&per_page=100"
            while url:
                response = httpx.get(
                    url,
                    headers={**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"},
                    timeout=15.0,
                )
                response.raise_for_status()
                repos.extend(GitRepoInfo(**repo) for repo in response.json())
                url = response.links.get("next", {}).get("url", "") if response.links else ""
            return repos
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:
                self.api_keys_service.delete_key(access_token, user_id, "github")
                raise http_error("github_unauthorized: Tu sesión de GitHub OAuth no es válida o expiró. Conéctate nuevamente con OAuth.", status_code=401) from e
            raise http_error(f"Error fetching repositories: {e!s}", status_code=500) from e
        except Exception as e:
            raise http_error(f"Error fetching repositories: {e!s}", status_code=500) from e

    def create_repo(
        self, access_token: str, user_id: str, name: str, description: str
    ) -> GitRepoInfo:
        gh_token = self._get_gh_token(access_token, user_id)

        try:
            response = httpx.post(
                f"{GITHUB_API}/user/repos",
                headers={**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"},
                json={
                    "name": name,
                    "private": False,
                    "description": description,
                    "auto_init": True,
                },
                timeout=15.0,
            )
            response.raise_for_status()
            data = response.json()
            repo = GitRepoInfo(**data)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 422:
                raise http_error("repo_name_taken: Ya existe un repo con ese nombre", status_code=409) from e
            raise http_error(f"GitHub Error: {e.response.text}", status_code=e.response.status_code) from e
        except Exception as e:
            raise http_error(f"Error creating repository: {e!s}", status_code=500) from e

        if repo.private or data.get("visibility", "public") != "public":
            raise http_error("github_repo_not_public", status_code=502)
        return repo

    # ── Validation ────────────────────────────────────────────────────────

    def validate_repo(self, access_token: str, user_id: str, repo_name: str) -> GitRepoInfo:
        """Verify the GitHub access token is valid and the repo exists and is accessible.

        Raises typed HTTP errors: pat_not_configured, pat_invalid, pat_scopes_missing,
        repo_not_found, repo_forbidden.
        """
        gh_token = self._get_gh_token(access_token, user_id)
        headers = {**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"}

        user_resp = httpx.get(f"{GITHUB_API}/user", headers=headers, timeout=10.0)
        if user_resp.status_code == 401:
            self.api_keys_service.delete_key(access_token, user_id, "github")
            raise http_error("github_unauthorized: Tu sesión de GitHub OAuth no es válida o expiró", status_code=401)
        if user_resp.status_code != 200:
            raise http_error("github_unauthorized: No se pudo validar tu cuenta de GitHub", status_code=502)

        scopes = set((user_resp.headers.get("x-oauth-scopes") or "").lower().replace(",", " ").split())
        if scopes and "repo" not in scopes:
            raise http_error(
                "github_scopes_missing: La conexión de GitHub necesita permisos de repositorio (repo / contents:write)",
                status_code=403,
            )

        repo_resp = httpx.get(f"{GITHUB_API}/repos/{repo_name}", headers=headers, timeout=10.0)
        if repo_resp.status_code == 404:
            raise http_error("repo_not_found: El repositorio no existe", status_code=404)
        if repo_resp.status_code in (401, 403):
            raise http_error("repo_forbidden: No tienes acceso a ese repositorio", status_code=403)
        if repo_resp.status_code != 200:
            raise http_error("repo_not_found: No se pudo verificar el repositorio", status_code=502)

        data = repo_resp.json()
        return GitRepoInfo(
            id=data["id"],
            name=data["name"],
            full_name=data["full_name"],
            private=bool(data.get("private")),
            html_url=data["html_url"],
            updated_at=data.get("updated_at"),
        )

    # ── Push ──────────────────────────────────────────────────────────────

    def push_files(
        self, access_token: str, user_id: str, payload: GitPushRequest
    ) -> dict[str, Any]:
        gh_token = self._get_gh_token(access_token, user_id)
        headers = {**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"}
        base_url = f"{GITHUB_API}/repos/{payload.repo_name}"
        encoded_branch = quote(payload.branch, safe="")

        repo_resp = httpx.get(base_url, headers=headers, timeout=15.0)
        if repo_resp.status_code == 404:
            raise http_error(
                "repo_not_found: El repositorio no existe. Vincúlalo desde la configuración del proyecto",
                status_code=404,
            )
        repo_resp.raise_for_status()

        last_error: Exception | None = None
        for attempt in range(MAX_PUSH_RETRIES):
            try:
                ref_resp = httpx.get(
                    f"{base_url}/git/ref/heads/{encoded_branch}", headers=headers, timeout=15.0
                )
                is_empty_repo = ref_resp.status_code == 404
                latest_commit_sha = None
                base_tree_sha = None
                if not is_empty_repo:
                    ref_resp.raise_for_status()
                    latest_commit_sha = ref_resp.json()["object"]["sha"]
                    commit_resp = httpx.get(
                        f"{base_url}/git/commits/{latest_commit_sha}", headers=headers, timeout=15.0
                    )
                    commit_resp.raise_for_status()
                    base_tree_sha = commit_resp.json()["tree"]["sha"]

                tree: list[dict[str, Any]] = []
                for file in payload.files:
                    tree.append(
                        {"path": file.path, "mode": "100644", "type": "blob", "content": file.content}
                    )
                for deleted_path in payload.deleted_paths:
                    tree.append({"path": deleted_path, "mode": "100644", "type": "blob", "sha": None})

                tree_payload: dict[str, Any] = {"tree": tree}
                if base_tree_sha:
                    tree_payload["base_tree"] = base_tree_sha
                tree_resp = httpx.post(f"{base_url}/git/trees", headers=headers, json=tree_payload, timeout=30.0)
                tree_resp.raise_for_status()
                new_tree_sha = tree_resp.json()["sha"]

                commit_payload: dict[str, Any] = {"message": payload.message, "tree": new_tree_sha}
                if latest_commit_sha:
                    commit_payload["parents"] = [latest_commit_sha]
                create_commit_resp = httpx.post(
                    f"{base_url}/git/commits", headers=headers, json=commit_payload, timeout=15.0
                )
                create_commit_resp.raise_for_status()
                new_commit_sha = create_commit_resp.json()["sha"]
                new_commit_url = create_commit_resp.json()["html_url"]

                if is_empty_repo:
                    update_ref_resp = httpx.post(
                        f"{base_url}/git/refs",
                        headers=headers,
                        json={"ref": f"refs/heads/{payload.branch}", "sha": new_commit_sha},
                        timeout=15.0,
                    )
                else:
                    update_ref_resp = httpx.patch(
                        f"{base_url}/git/refs/heads/{encoded_branch}",
                        headers=headers,
                        json={"sha": new_commit_sha},
                        timeout=15.0,
                    )
                update_ref_resp.raise_for_status()

                return {"success": True, "commit_sha": new_commit_sha, "commit_url": new_commit_url}
            except httpx.HTTPStatusError as e:
                last_error = e
                if e.response.status_code in (409, 422) and attempt < MAX_PUSH_RETRIES - 1:
                    continue
                raise http_error(
                    f"GitHub Push Error: {e.response.text}", status_code=e.response.status_code
                ) from e
            except Exception as e:
                last_error = e
                raise http_error(f"Error pushing to GitHub: {e!s}", status_code=500) from e

        raise http_error(f"Error pushing to GitHub: {last_error}", status_code=500)

    # ── Commits ───────────────────────────────────────────────────────────

    def list_commits(
        self, access_token: str, user_id: str, repo_name: str, branch: str = "main"
    ) -> list[dict]:
        gh_token = self._get_gh_token(access_token, user_id)
        try:
            response = httpx.get(
                f"{GITHUB_API}/repos/{repo_name}/commits",
                headers={**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"},
                params={"sha": branch, "per_page": 20},
                timeout=15.0,
            )
            response.raise_for_status()
            commits = []
            for c in response.json():
                commits.append(
                    {
                        "sha": c["sha"],
                        "message": c["commit"]["message"],
                        "author": c["commit"]["author"]["name"],
                        "date": c["commit"]["author"]["date"],
                        "avatar_url": c["author"]["avatar_url"] if c.get("author") else None,
                        "html_url": c["html_url"],
                    }
                )
            return commits
        except httpx.HTTPStatusError as e:
            raise http_error(f"GitHub Error: {e.response.text}", status_code=e.response.status_code) from e
        except Exception as e:
            raise http_error(f"Error fetching commits: {e!s}", status_code=500) from e

    # ── Pull ──────────────────────────────────────────────────────────────

    def pull_files(
        self, access_token: str, user_id: str, repo_name: str, branch: str = "main"
    ) -> list[dict]:
        """Pull every blob under specs/ from the GitHub repo (unified layout)."""
        gh_token = self._get_gh_token(access_token, user_id)
        headers = {**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"}
        encoded_branch = quote(branch, safe="")

        paths: list[str] = []
        try:
            tree_resp = httpx.get(
                f"{GITHUB_API}/repos/{repo_name}/git/trees/{encoded_branch}",
                headers=headers,
                params={"recursive": "1"},
                timeout=15.0,
            )
            if tree_resp.status_code == 200:
                for item in tree_resp.json().get("tree", []):
                    path = item.get("path", "")
                    if item.get("type") == "blob" and path.startswith("specs/"):
                        paths.append(path)
        except Exception:
            pass

        results = []
        for path in paths:
            try:
                resp = httpx.get(
                    f"{GITHUB_API}/repos/{repo_name}/contents/{path}",
                    headers=headers,
                    params={"ref": branch},
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    import base64

                    data = resp.json()
                    content = base64.b64decode(data["content"]).decode("utf-8")
                    results.append({"path": path, "content": content, "sha": data.get("sha", "")})
            except Exception:
                pass

        return results

    def fetch_repository_text_file(
        self,
        repo_name: str,
        ref: str,
        path: str,
        github_token: str | None = None,
        *,
        max_bytes: int = 16_384,
        http_get: Callable[..., Any] = httpx.get,
    ) -> str | None:
        """Fetch bounded UTF-8 text from a GitHub repository file, returning None on 404."""
        headers = {"Accept": "application/vnd.github.raw+json"}
        if github_token:
            headers["Authorization"] = f"Bearer {github_token}"
        response = http_get(
            f"{GITHUB_API}/repos/{repo_name}/contents/{path}",
            headers=headers,
            params={"ref": ref},
            timeout=10.0,
            follow_redirects=False,
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        if len(response.content) > max_bytes:
            raise ValueError("github_file_too_large")
        contents = response.text
        if response.headers.get("Content-Type", "").startswith("application/json"):
            payload = response.json()
            contents = base64.b64decode(payload["content"]).decode("utf-8")
        return contents.replace("\r\n", "\n").strip()

    def create_repository_file_if_missing(
        self,
        repo_name: str,
        branch: str,
        path: str,
        content_text: str,
        message: str,
        github_token: str,
        *,
        http_put: Callable[..., Any] = httpx.put,
    ) -> str:
        """Create a file via GitHub Contents API when absent; returns 'created', 'conflict', or 'failed'."""
        response = http_put(
            f"{GITHUB_API}/repos/{repo_name}/contents/{path}",
            headers={"Authorization": f"Bearer {github_token}", "Accept": "application/vnd.github+json"},
            json={
                "branch": branch,
                "message": message,
                "content": base64.b64encode(content_text.encode("utf-8")).decode("ascii"),
            },
            timeout=10.0,
            follow_redirects=False,
        )
        if response.status_code == 201:
            return "created"
        if response.status_code in {409, 422}:
            return "conflict"
        return "failed"

    def fetch_branch_head_commit_sha(
        self,
        repo_url: str,
        branch: str,
        github_token: str | None,
        *,
        http_get: Callable[..., Any] = httpx.get,
    ) -> str | None:
        """Return latest 40-char commit SHA on a branch when reachable, else None."""
        if not github_token or not repo_url.startswith("https://github.com/"):
            return None
        repo_name = repo_url.removeprefix("https://github.com/")
        if not _REPOSITORY_SLUG_RE.fullmatch(repo_name) or repo_name.split("/")[-1] in {".", ".."}:
            return None
        try:
            response = http_get(
                f"{GITHUB_API}/repos/{repo_name}/commits/{quote(branch, safe='')}",
                headers={"Authorization": f"Bearer {github_token}", "Accept": "application/vnd.github.sha"},
                timeout=6.0,
                follow_redirects=False,
            )
            sha = response.text.strip()
            if response.is_success and _GIT_COMMIT_SHA_RE.fullmatch(sha):
                return sha
        except httpx.HTTPError:
            pass
        return None

    def list_project_specs_files(self, project_id: str) -> list[dict[str, str]]:
        """Construye la lista exportable de `specs/` usando el layout canónico del backend."""
        try:
            project_uuid = uuid.UUID(str(project_id).strip())
        except (ValueError, AttributeError) as exc:
            raise http_error("project_not_found", status_code=404) from exc
        with get_sync_session() as session:
            stmt = (
                select(Project)
                .where(Project.id == project_uuid)
                .options(
                    selectinload(Project.documents),
                    selectinload(Project.specs).selectinload(Spec.dependencies),
                )
            )
            project = session.execute(stmt).scalar_one_or_none()
            if not project:
                raise http_error("project_not_found", status_code=404)

            ordered_specs = sorted(project.specs, key=lambda spec: spec.position)
            documents_payload = [
                {
                    "doc_key": doc.doc_key,
                    "spec_id": str(doc.spec_id) if doc.spec_id else None,
                    "content": doc.content,
                    "generated": doc.generated,
                }
                for doc in project.documents
            ]
            specs_payload = [
                {
                    "id": str(spec.id),
                    "name": spec.name,
                    "position": spec.position,
                    "dependencies": [str(dep.id) for dep in spec.dependencies],
                }
                for spec in ordered_specs
            ]
            return build_project_specs_files(documents_payload, specs_payload)

    def push_project_specs(
        self,
        access_token: str,
        user_id: str,
        project: Project,
        message: str,
        selected_paths: list[str] | None = None,
    ) -> ProjectSpecsPushResponse:
        if not project.github_repo_name:
            raise http_error(
                "repo_not_found: El repositorio no existe. Vincúlalo desde la configuración del proyecto",
                status_code=404,
            )
        all_files = self.list_project_specs_files(str(project.id))
        if selected_paths is not None:
            allowed_paths = set(selected_paths)
            export_files = [entry for entry in all_files if entry["path"] in allowed_paths]
        else:
            export_files = all_files
        if not export_files:
            raise http_error("No hay archivos seleccionados para publicar.", status_code=400)

        push_result = self.push_files(
            access_token,
            user_id,
            GitPushRequest(
                repo_name=project.github_repo_name,
                branch=project.github_branch or "main",
                message=message,
                files=[GitFile(path=entry["path"], content=entry["content"]) for entry in export_files],
            ),
        )
        return ProjectSpecsPushResponse(
            success=bool(push_result.get("success", True)),
            commit_sha=str(push_result.get("commit_sha", "")),
            commit_url=str(push_result.get("commit_url", "")),
            files_count=len(export_files),
        )

    def pull_project_specs(
        self,
        access_token: str,
        user_id: str,
        project: Project,
    ) -> ProjectSpecsPullResponse:
        from app.modules.codegen.lock import (
            CodegenLock,
            LockedError,
            locked_error_to_http_exception,
        )
        from app.modules.codegen.service import CodegenService

        if not project.github_repo_name:
            raise http_error(
                "repo_not_found: El repositorio no existe. Vincúlalo desde la configuración del proyecto",
                status_code=404,
            )
        project_id_str = str(project.id)
        active_run = CodegenService.get_active_generation(project_id_str)
        lock = CodegenLock(access_token, project_id_str)
        try:
            lock.assert_project_accessible(active_run)
        except LockedError as exc:
            raise locked_error_to_http_exception(exc) from exc

        pulled_files = self.pull_files(
            access_token,
            user_id,
            project.github_repo_name,
            project.github_branch or "main",
        )
        updated_documents: list[UpdatedSpecificationDocument] = []
        with get_sync_session() as session:
            valid_spec_ids = {
                str(spec_id)
                for spec_id in session.execute(
                    select(Spec.id).where(Spec.project_id == project.id)
                )
                .scalars()
                .all()
            }
            resolved_entries: list[tuple[Any, uuid.UUID | None, str]] = []
            for entry in pulled_files:
                target = resolve_document_from_repo_path(str(entry.get("path") or ""))
                if not target or target.document_key in INTERNAL_DOCUMENT_KEYS:
                    continue
                if target.specification_id and target.specification_id not in valid_spec_ids:
                    continue
                spec_uuid: uuid.UUID | None = None
                if target.specification_id is not None:
                    try:
                        spec_uuid = uuid.UUID(target.specification_id)
                    except ValueError:
                        continue
                try:
                    lock.assert_doc_writable(target.document_key, target.specification_id, active_run)
                    if target.specification_id:
                        lock.assert_phase_order(target.specification_id)
                except LockedError as exc:
                    raise locked_error_to_http_exception(exc) from exc
                resolved_entries.append((target, spec_uuid, str(entry.get("content") or "")))

            for target, spec_uuid, content in resolved_entries:
                stmt = select(Document).where(
                    Document.project_id == project.id,
                    Document.doc_key == target.document_key,
                    Document.spec_id.is_(None)
                    if spec_uuid is None
                    else Document.spec_id == spec_uuid,
                )
                existing_doc = session.execute(stmt).scalar_one_or_none()
                if existing_doc:
                    existing_doc.content = content
                    existing_doc.generated = bool(content.strip())
                else:
                    session.add(
                        Document(
                            project_id=project.id,
                            spec_id=spec_uuid,
                            doc_key=target.document_key,
                            content=content,
                            generated=bool(content.strip()),
                        )
                    )
                updated_documents.append(
                    UpdatedSpecificationDocument(
                        document_key=target.document_key,
                        specification_id=target.specification_id,
                    )
                )
            session.commit()

        return ProjectSpecsPullResponse(
            downloaded_files_count=len(pulled_files),
            updated_documents=updated_documents,
        )

    # ── Codegen: workspace como repo git (push/commit/restore nativos) ─────

    def prepare_workspace_repo(
        self,
        access_token: str,
        user_id: str,
        repo_name: str,
        branch: str,
        workspace_dir: str,
        *,
        pull_if_present: bool = False,
        process_cb: Any = None,
    ) -> bool:
        """Garantiza que el workspace sea un repo git vinculado al repositorio.

        - Si ya tiene .git → opcionalmente sincroniza cambios remotos (--ff-only) si está limpio.
        - Si el workspace está vacío → git clone --depth 1 (repo completo: src/ + specs/).
        - Si tiene archivos sin .git (vinculación tardía) → git init + remote add origin.

        Devuelve True si clonó/creó el repo (para emitir el estado "cloning").
        El token viaja por variables de entorno GIT_CONFIG_* (nunca en argv ni URL).
        """
        token_ctx = _GIT_PROCESS_CB.set(process_cb) if process_cb is not None else None
        try:
            gh_token = self._get_gh_token(access_token, user_id)
            ws = Path(workspace_dir)
            url = f"https://github.com/{repo_name}"
            if (ws / ".git").exists() or (ws / ".git").is_symlink():
                _sanitize_git_workspace(ws)
            initialized = (ws / ".git").exists()
            if initialized:
                remote = _run_git(["remote", "get-url", "origin"], cwd=ws)
                if remote.removesuffix(".git") != url:
                    raise http_error("El workspace está vinculado a otro repositorio; revisa la configuración", status_code=409)
                try:
                    _run_git(["rev-parse", "--verify", "HEAD"], cwd=ws)
                    if pull_if_present and not _run_git(["status", "--porcelain"], cwd=ws):
                        with contextlib.suppress(HTTPException):
                            _run_git(["fetch", "--depth", "1", "origin", "--", branch], cwd=ws, token=gh_token)
                            _run_git(["merge", "--ff-only", "FETCH_HEAD"], cwd=ws)
                    return False
                except HTTPException:
                    pass  # Reintentar un init/fetch interrumpido sin sobrescribir archivos.

            ws.mkdir(parents=True, exist_ok=True)

            if not any(ws.iterdir()):
                try:
                    _run_git(["clone", "--depth", "1", "--branch", branch, "--", url, "."], cwd=ws, token=gh_token)
                    return True
                except HTTPException:
                    pass  # repo vacío (sin commits) → init + primer commit

            # Consultar antes de crear .git: una credencial inválida no deja un repo parcial.
            remote_head = _run_git(["ls-remote", "--heads", "--", url, f"refs/heads/{branch}"], cwd=ws, token=gh_token)
            if not initialized:
                _run_git(["init", "-b", branch], cwd=ws)
                _run_git(["remote", "add", "origin", url], cwd=ws)
            # Vinculación tardía: conservar archivos locales y basar el primer commit
            # en la rama remota existente (por ejemplo, el push previo de specs).
            if remote_head:
                _run_git(["fetch", "--depth", "1", "origin", "--", branch], cwd=ws, token=gh_token)
                _run_git(["reset", "--mixed", "FETCH_HEAD"], cwd=ws)
            return True
        finally:
            if token_ctx is not None:
                _GIT_PROCESS_CB.reset(token_ctx)

    def commit_and_push_workspace(
        self,
        access_token: str,
        user_id: str,
        repo_name: str,
        branch: str,
        workspace_dir: str,
        message: str,
        *,
        process_cb: Any = None,
    ) -> dict[str, Any]:
        """Commit + push git nativo del workspace (git add -A detecta borrados/renombres).

        La identidad del commit es fija (KOSMO). Si no hay cambios, no crea commit.
        El .gitignore del workspace excluye node_modules/.venv/.env/opencode.json.
        """
        token_ctx = _GIT_PROCESS_CB.set(process_cb) if process_cb is not None else None
        try:
            ws = Path(workspace_dir)
            _sanitize_git_workspace(ws)
            self.prepare_workspace_repo(
                access_token, user_id, repo_name, branch, workspace_dir, process_cb=process_cb
            )
            gh_token = self._get_gh_token(access_token, user_id)
            _sanitize_git_workspace(ws)

            with contextlib.suppress(Exception):
                tracked_egg = [
                    p
                    for p in _run_git(["ls-files"], cwd=ws).splitlines()
                    if ".egg-info/" in p or p.endswith(".egg-info")
                ]
                if tracked_egg:
                    _run_git(["rm", "-rf", "--cached", "--ignore-unmatch", "--", *tracked_egg], cwd=ws)
            _run_git(["add", "-A"], cwd=ws)
            no_changes = not _run_git(["status", "--porcelain"], cwd=ws)
            if not no_changes:
                _run_git(
                    ["-c", "user.name=KOSMO", "-c", "user.email=kosmo@kosmo.local", "commit", "--no-verify", "-m", message],
                    cwd=ws,
                )
            sha = _run_git(["rev-parse", "HEAD"], cwd=ws)
            try:
                _run_git(["push", "--no-verify", "-u", "origin", f"HEAD:{branch}"], cwd=ws, token=gh_token)
            except HTTPException:
                raise http_error(
                    "push rechazado: el repositorio cambió externamente. Sincroniza manualmente desde el panel de Git.",
                    status_code=409,
                ) from None
            return {
                "success": True,
                "commit_sha": sha,
                "commit_url": f"https://github.com/{repo_name}/commit/{sha}",
                "no_changes": no_changes,
            }
        finally:
            if token_ctx is not None:
                _GIT_PROCESS_CB.reset(token_ctx)

    def disconnect(self, access_token: str, user_id: str) -> None:
        self.device_flow.disconnect(access_token, user_id)

    # ── Internal ──────────────────────────────────────────────────────────

    def _get_gh_token(self, access_token: str, user_id: str) -> str:
        keys = self.api_keys_service.get_keys(access_token, user_id)
        gh_token = keys.get("github")
        if not gh_token:
            raise http_error("GitHub no está conectado", status_code=401)
        return gh_token


_GIT_ENV_ALLOWLIST = GIT_ENV_ALLOWLIST
_git_environment = build_sanitized_git_environment
_sanitize_git_workspace = sanitize_git_workspace


def _run_git(args: list[str], cwd: Path, token: str | None = None) -> str:
    """Ejecuta git con el token OAuth como http.extraHeader vía variables de entorno.

    GIT_CONFIG_COUNT/KEY_0/VALUE_0 evita exponer el token en argv (visible en ps).
    No hereda el entorno del backend y desactiva hooks/configuración no confiable.
    """
    from app.core.crypto import redact_secrets

    env = _git_environment()
    if token:
        auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {auth}"

    process_cb = _GIT_PROCESS_CB.get()
    if process_cb is None:
        result = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            env=env,
            timeout=300,
        )
        if result.returncode != 0:
            safe_err = redact_secrets(result.stderr.strip()[:400], [token] if token else ())
            raise http_error(f"git {args[0]}: {safe_err}", status_code=500)
        return result.stdout.strip()

    proc = subprocess.Popen(
        ["git", *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=(os.name != "nt"),
    )
    with contextlib.suppress(Exception):
        process_cb(proc)
    try:
        stdout, stderr = proc.communicate(timeout=300)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(Exception):
            proc.kill()
            proc.communicate()
        raise http_error(f"git {args[0]}: timeout tras 300s", status_code=504) from None
    finally:
        with contextlib.suppress(Exception):
            process_cb(None)

    if proc.returncode != 0:
        safe_err = redact_secrets((stderr or "").strip()[:400], [token] if token else ())
        raise http_error(f"git {args[0]}: {safe_err}", status_code=500)
    return (stdout or "").strip()
