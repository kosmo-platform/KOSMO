from typing import Any

import httpx

from app.core.errors import http_error
from app.modules.api_keys.service import ApiKeysService
from app.modules.github.schemas import GitHubStatusResponse, GitPushRequest, GitRepoInfo


class GitHubService:
    def __init__(self):
        self.api_keys_service = ApiKeysService()

    def get_status(self, access_token: str, user_id: str) -> GitHubStatusResponse:
        keys = self.api_keys_service.get_keys(access_token, user_id)
        gh_token = keys.get("github")
        if not gh_token:
            return GitHubStatusResponse(connected=False)

        try:
            response = httpx.get(
                "https://api.github.com/user",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
                timeout=5.0,
            )
            if response.status_code == 200:
                data = response.json()
                return GitHubStatusResponse(
                    connected=True, username=data.get("login"), avatar_url=data.get("avatar_url")
                )
            return GitHubStatusResponse(connected=True)
        except Exception:
            return GitHubStatusResponse(connected=True)

    def list_repos(self, access_token: str, user_id: str) -> list[GitRepoInfo]:
        gh_token = self._get_gh_token(access_token, user_id)

        try:
            # We fetch user's repos (including private ones) sorted by updated
            response = httpx.get(
                "https://api.github.com/user/repos?sort=updated&per_page=100",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
                timeout=15.0,
            )
            response.raise_for_status()
            return [GitRepoInfo(**repo) for repo in response.json()]
        except Exception as e:
            raise http_error(f"Error fetching repositories: {e!s}", status_code=500) from e

    def create_repo(
        self, access_token: str, user_id: str, name: str, private: bool, description: str
    ) -> GitRepoInfo:
        gh_token = self._get_gh_token(access_token, user_id)

        try:
            response = httpx.post(
                "https://api.github.com/user/repos",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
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
            raise http_error(f"GitHub Error: {e.response.text}", status_code=e.response.status_code) from e
        except Exception as e:
            raise http_error(f"Error creating repository: {e!s}", status_code=500) from e

    def push_files(
        self, access_token: str, user_id: str, payload: GitPushRequest
    ) -> dict[str, Any]:
        gh_token = self._get_gh_token(access_token, user_id)
        headers = {
            "Authorization": f"Bearer {gh_token}",
            "Accept": "application/vnd.github.v3+json",
        }
        base_url = f"https://api.github.com/repos/{payload.repo_name}"

        try:
            # Check if repo exists; if not, create it
            repo_resp = httpx.get(base_url, headers=headers)
            if repo_resp.status_code == 404:
                _owner, repo_name = payload.repo_name.split("/")
                self.create_repo(
                    access_token,
                    user_id,
                    name=repo_name,
                    private=False,
                    description="KOSMO Generated App",
                )

            # 1. Get latest commit SHA for branch
            ref_resp = httpx.get(f"{base_url}/git/ref/heads/{payload.branch}", headers=headers)

            is_empty_repo = False
            latest_commit_sha = None
            base_tree_sha = None

            if ref_resp.status_code == 404:
                is_empty_repo = True
            else:
                ref_resp.raise_for_status()
                latest_commit_sha = ref_resp.json()["object"]["sha"]

                # 2. Get base tree SHA
                commit_resp = httpx.get(
                    f"{base_url}/git/commits/{latest_commit_sha}", headers=headers
                )
                commit_resp.raise_for_status()
                base_tree_sha = commit_resp.json()["tree"]["sha"]

            # 3. Create tree with new files
            tree = []
            for file in payload.files:
                tree.append(
                    {"path": file.path, "mode": "100644", "type": "blob", "content": file.content}
                )

            tree_payload = {"tree": tree}
            if base_tree_sha:
                tree_payload["base_tree"] = base_tree_sha

            tree_resp = httpx.post(f"{base_url}/git/trees", headers=headers, json=tree_payload)
            tree_resp.raise_for_status()
            new_tree_sha = tree_resp.json()["sha"]

            # 4. Create commit
            commit_payload = {
                "message": payload.message,
                "tree": new_tree_sha,
            }
            if latest_commit_sha:
                commit_payload["parents"] = [latest_commit_sha]
            else:
                commit_payload["parents"] = []

            create_commit_resp = httpx.post(
                f"{base_url}/git/commits", headers=headers, json=commit_payload
            )
            create_commit_resp.raise_for_status()
            new_commit_sha = create_commit_resp.json()["sha"]
            new_commit_url = create_commit_resp.json()["html_url"]

            # 5. Update or create branch reference
            if is_empty_repo:
                update_ref_resp = httpx.post(
                    f"{base_url}/git/refs",
                    headers=headers,
                    json={"ref": f"refs/heads/{payload.branch}", "sha": new_commit_sha},
                )
            else:
                update_ref_resp = httpx.patch(
                    f"{base_url}/git/refs/heads/{payload.branch}",
                    headers=headers,
                    json={"sha": new_commit_sha},
                )
            update_ref_resp.raise_for_status()

            return {"success": True, "commit_sha": new_commit_sha, "commit_url": new_commit_url}
        except httpx.HTTPStatusError as e:
            raise http_error(
                f"GitHub Push Error: {e.response.text}", status_code=e.response.status_code
            ) from e
        except Exception as e:
            raise http_error(f"Error pushing to GitHub: {e!s}", status_code=500) from e

    def list_commits(
        self, access_token: str, user_id: str, repo_name: str, branch: str = "main"
    ) -> list[dict]:
        gh_token = self._get_gh_token(access_token, user_id)
        try:
            response = httpx.get(
                f"https://api.github.com/repos/{repo_name}/commits",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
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

    def pull_files(
        self, access_token: str, user_id: str, repo_name: str, branch: str = "main"
    ) -> list[dict]:
        """Pull all tracked files from the GitHub repo and return their contents."""
        gh_token = self._get_gh_token(access_token, user_id)
        tracked_paths = [
            "SDD/brief.md",
            "SDD/roadmap.md",
            "src/README.md",
        ]
        # Also fetch the tree to find spec docs dynamically
        try:
            tree_resp = httpx.get(
                f"https://api.github.com/repos/{repo_name}/git/trees/{branch}",
                headers={
                    "Authorization": f"Bearer {gh_token}",
                    "Accept": "application/vnd.github.v3+json",
                },
                params={"recursive": "1"},
                timeout=15.0,
            )
            if tree_resp.status_code == 200:
                tree = tree_resp.json().get("tree", [])
                for item in tree:
                    if item.get("type") == "blob" and item["path"].startswith("SDD/") and item["path"] not in tracked_paths:
                            tracked_paths.append(item["path"])
        except Exception:
            pass

        results = []
        for path in tracked_paths:
            try:
                resp = httpx.get(
                    f"https://api.github.com/repos/{repo_name}/contents/{path}",
                    headers={
                        "Authorization": f"Bearer {gh_token}",
                        "Accept": "application/vnd.github.v3+json",
                    },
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

    def _get_gh_token(self, access_token: str, user_id: str) -> str:
        keys = self.api_keys_service.get_keys(access_token, user_id)
        gh_token = keys.get("github")
        if not gh_token:
            raise http_error("GitHub no está conectado", status_code=401)
        return gh_token
