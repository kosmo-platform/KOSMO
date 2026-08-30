import base64
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import quote

import httpx

from app.core.errors import http_error
from app.modules.api_keys.service import ApiKeysService
from app.modules.github.schemas import GitHubStatusResponse, GitPushRequest, GitRepoInfo

GITHUB_API = "https://api.github.com"
GITHUB_HEADERS = {"Accept": "application/vnd.github.v3+json"}

MAX_PUSH_RETRIES = 3


class GitHubService:
    def __init__(self):
        self.api_keys_service = ApiKeysService()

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
            if response.status_code in (401, 403):
                return GitHubStatusResponse(connected=False, error="pat_invalid")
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
            raise http_error(f"Error fetching repositories: {e!s}", status_code=500) from e
        except Exception as e:
            raise http_error(f"Error fetching repositories: {e!s}", status_code=500) from e

    def create_repo(
        self, access_token: str, user_id: str, name: str, private: bool, description: str
    ) -> GitRepoInfo:
        gh_token = self._get_gh_token(access_token, user_id)

        try:
            response = httpx.post(
                f"{GITHUB_API}/user/repos",
                headers={**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"},
                json={
                    "name": name,
                    "private": private,
                    "description": description,
                    "auto_init": True,
                },
                timeout=15.0,
            )
            response.raise_for_status()
            return GitRepoInfo(**response.json())
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 422:
                raise http_error("repo_name_taken: Ya existe un repo con ese nombre", status_code=409) from e
            raise http_error(f"GitHub Error: {e.response.text}", status_code=e.response.status_code) from e
        except Exception as e:
            raise http_error(f"Error creating repository: {e!s}", status_code=500) from e

    # ── Validation ────────────────────────────────────────────────────────

    def validate_repo(self, access_token: str, user_id: str, repo_name: str) -> GitRepoInfo:
        """Verify the PAT is valid and the repo exists and is accessible.

        Raises typed HTTP errors: pat_not_configured, pat_invalid, pat_scopes_missing,
        repo_not_found, repo_forbidden.
        """
        gh_token = self._get_gh_token(access_token, user_id)
        headers = {**GITHUB_HEADERS, "Authorization": f"Bearer {gh_token}"}

        user_resp = httpx.get(f"{GITHUB_API}/user", headers=headers, timeout=10.0)
        if user_resp.status_code in (401, 403):
            raise http_error("pat_invalid: Tu GitHub PAT no es válido", status_code=401)
        if user_resp.status_code != 200:
            raise http_error("pat_invalid: No se pudo validar tu GitHub PAT", status_code=502)

        scopes = (user_resp.headers.get("x-oauth-scopes") or "").lower()
        if scopes and "repo" not in scopes and "write" not in scopes:
            raise http_error(
                "pat_scopes_missing: Tu PAT necesita el permiso repo (contents:write)",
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

    # ── Codegen: push del workspace y clone-restore ──────────────────────

    PUSH_SKIP_DIRS: ClassVar[set[str]] = {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache"}
    PUSH_SKIP_FILES: ClassVar[set[str]] = {"opencode.json", ".env"}
    MAX_PUSH_FILES: ClassVar[int] = 2000
    MAX_FILE_BYTES: ClassVar[int] = 1_000_000

    def push_generated_code(
        self,
        access_token: str,
        user_id: str,
        repo_name: str,
        branch: str,
        workspace_dir: str,
        message: str,
    ) -> dict[str, Any]:
        """Sube el workspace generado (src/ + specs/ + AGENTS.md + .gitignore) al repo.

        Excluye opencode.json, .env, dependencias instaladas y archivos grandes.
        """
        root = Path(workspace_dir)
        files: list[Any] = []
        for path in sorted(root.rglob("*")):
            if len(files) >= self.MAX_PUSH_FILES:
                break
            if not path.is_file() or any(part in self.PUSH_SKIP_DIRS for part in path.parts):
                continue
            if path.name in self.PUSH_SKIP_FILES:
                continue
            if path.stat().st_size > self.MAX_FILE_BYTES:
                continue
            rel = path.relative_to(root).as_posix()
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            files.append({"path": rel, "content": content})

        payload = GitPushRequest(
            repo_name=repo_name,
            branch=branch,
            message=message,
            files=files,
        )
        return self.push_files(access_token, user_id, payload)

    def clone_workspace(
        self,
        access_token: str,
        user_id: str,
        repo_name: str,
        branch: str,
        destination: str,
    ) -> None:
        """Restaura src/ del repo vía git clone (modo retention=delete).

        El token viaja por header extra (config local del clone), nunca en la URL.
        """
        gh_token = self._get_gh_token(access_token, user_id)
        dest = Path(destination)
        dest.mkdir(parents=True, exist_ok=True)

        import subprocess

        auth = base64.b64encode(f"x-access-token:{gh_token}".encode()).decode()
        cmd = [
            "git", "-c", f"http.extraHeader=Authorization: Basic {auth}",
            "clone", "--depth", "1", "--branch", branch,
            f"https://github.com/{repo_name}", str(dest / "src"),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise http_error(
                f"clone_workspace: no se pudo clonar el repositorio — {result.stderr[:300]}",
                status_code=500,
            )

    # ── Internal ──────────────────────────────────────────────────────────

    def _get_gh_token(self, access_token: str, user_id: str) -> str:
        keys = self.api_keys_service.get_keys(access_token, user_id)
        gh_token = keys.get("github")
        if not gh_token:
            raise http_error("GitHub no está conectado", status_code=401)
        return gh_token
