import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.config import Settings, settings
from app.modules.auth.dependencies import CurrentUser, get_current_user
from app.modules.github.device_flow import DEVICE_URL, SCOPES, TOKEN_URL, GitHubDeviceFlow
from app.modules.github.router import router
from app.modules.github.service import GitHubService, _run_git


def response(data, status=200, url=TOKEN_URL, headers=None):
    return httpx.Response(status, json=data, headers=headers, request=httpx.Request("POST", url))


class TestGitHubDeviceFlow(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.keys = MagicMock()
        self.stored = {}
        self.keys.save_key.side_effect = lambda session, uid, provider, value: self.stored.update(
            {uid: value}
        )
        self.keys.get_keys.side_effect = lambda session, uid: (
            {"github": self.stored[uid]} if uid in self.stored else {}
        )
        self.flow = GitHubDeviceFlow(self.keys)
        for patcher in [
            patch.object(settings, "github_client_id", "test-client"),
            patch("app.modules.github.device_flow.time.monotonic", side_effect=lambda: self.now),
        ]:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.post = patch("app.modules.github.device_flow.httpx.post").start()
        self.addCleanup(patch.stopall)

    def start(self, uid="user-1", interval=5, expires=900):
        self.post.return_value = response(
            {
                "device_code": "test-device-code",
                "user_code": "ABCD-EFGH",
                "verification_uri": "https://github.com/login/device",
                "expires_in": expires,
                "interval": interval,
            },
            url=DEVICE_URL,
        )
        return self.flow.start(uid)

    def approve(self, authorization, uid="user-1"):
        self.now += 10
        self.post.return_value = response(
            {"access_token": "test-oauth-token", "scope": ",".join(SCOPES)}
        )
        return self.flow.poll("kosmo-session", uid, authorization.authorization_id)

    def test_start_only_uses_public_client_id_and_never_returns_device_code(self):
        device = self.start()
        payload = self.post.call_args.kwargs["data"]
        self.assertEqual(payload["client_id"], "test-client")
        self.assertEqual(set(payload["scope"].split()), SCOPES)
        self.assertNotIn("client_secret", payload)
        self.assertNotIn("device_code", device.model_dump())
        self.assertNotIn("test-device-code", device.model_dump_json())
        self.assertNotIn("redirect_uri", payload)

    def test_client_id_is_read_from_environment_without_a_shared_default(self):
        with patch.dict("os.environ", {"GITHUB_CLIENT_ID": ""}):
            self.assertEqual(Settings(_env_file=None).github_client_id, "")
        with patch.dict("os.environ", {"GITHUB_CLIENT_ID": "custom-app"}):
            self.assertEqual(Settings(_env_file=None).github_client_id, "custom-app")

    def test_missing_client_id_and_disabled_device_flow_have_safe_errors(self):
        with (
            patch.object(settings, "github_client_id", ""),
            self.assertRaises(HTTPException) as ctx,
        ):
            self.flow.start("user-1")
        self.assertEqual(ctx.exception.status_code, 400)
        self.post.assert_not_called()
        self.post.return_value = response(
            {"error": "device_flow_disabled", "error_description": "private upstream information"}
        )
        with self.assertRaises(HTTPException) as ctx:
            self.flow.start("user-1")
        self.assertIn("Enable Device Flow", ctx.exception.detail)
        self.assertNotIn("private upstream", ctx.exception.detail)

    def test_rejects_untrusted_verification_url(self):
        self.post.return_value = response(
            {
                "device_code": "x",
                "user_code": "ABCD-EFGH",
                "expires_in": 900,
                "verification_uri": "https://example.com/phishing",
            }
        )
        with self.assertRaises(HTTPException) as ctx:
            self.flow.start("user-1")
        self.assertEqual(ctx.exception.status_code, 502)

    def test_poll_never_exceeds_provider_interval(self):
        device = self.start(interval=8)
        calls = self.post.call_count
        self.assertEqual(
            self.flow.poll("session", "user-1", device.authorization_id).status, "pending"
        )
        self.assertEqual(self.post.call_count, calls)
        self.now += 8
        self.post.return_value = response({"error": "authorization_pending"})
        self.assertEqual(
            self.flow.poll("session", "user-1", device.authorization_id).status, "pending"
        )
        self.flow.poll("session", "user-1", device.authorization_id)
        self.assertEqual(self.post.call_count, calls + 1)

    def test_slow_down_adds_five_seconds_and_respects_provider_interval(self):
        device = self.start()
        self.now += 5
        self.post.return_value = response({"error": "slow_down", "interval": 12})
        result = self.flow.poll("session", "user-1", device.authorization_id)
        self.assertEqual(result.interval, 12)
        count = self.post.call_count
        self.now += 11
        self.flow.poll("session", "user-1", device.authorization_id)
        self.assertEqual(self.post.call_count, count)
        self.now += 1
        self.post.return_value = response({"error": "slow_down"})
        self.assertEqual(self.flow.poll("session", "user-1", device.authorization_id).interval, 17)

    def test_authorization_is_owner_bound_and_cannot_be_replayed(self):
        device = self.start()
        with self.assertRaises(HTTPException) as ctx:
            self.flow.poll("session", "user-2", device.authorization_id)
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(HTTPException):
            self.flow.cancel("user-2", device.authorization_id)
        self.assertEqual(self.approve(device).status, "authorized")
        self.keys.save_key.assert_called_once_with(
            "kosmo-session", "user-1", "github", "test-oauth-token"
        )
        payload = self.post.call_args.kwargs["data"]
        self.assertEqual(payload["grant_type"], "urn:ietf:params:oauth:grant-type:device_code")
        self.assertNotIn("client_secret", payload)
        with self.assertRaises(HTTPException):
            self.flow.poll("session", "user-1", device.authorization_id)

    def test_cancel_or_disconnect_prevents_a_late_token_from_being_saved(self):
        for operation in ("cancel", "disconnect"):
            device = self.start()
            self.now += 5

            def late_response(*args, operation=operation, device=device, **kwargs):
                if operation == "cancel":
                    self.flow.cancel("user-1", device.authorization_id)
                else:
                    self.flow.disconnect("session", "user-1")
                return response({"access_token": "late-token", "scope": ",".join(SCOPES)})

            self.post.side_effect = late_response
            with self.assertRaises(HTTPException):
                self.flow.poll("session", "user-1", device.authorization_id)
            self.keys.save_key.assert_not_called()
            self.post.side_effect = None

    def test_parallel_polls_do_not_exchange_a_device_code_twice(self):
        device = self.start()
        self.now += 5

        def reentrant_post(*args, **kwargs):
            self.assertEqual(
                self.flow.poll("session", "user-1", device.authorization_id).status, "pending"
            )
            return response({"error": "authorization_pending"})

        self.post.side_effect = reentrant_post
        self.flow.poll("session", "user-1", device.authorization_id)
        self.assertEqual(self.post.call_count, 2)

    def test_new_start_supersedes_the_previous_attempt(self):
        first = self.start()
        second = self.start()
        with self.assertRaises(HTTPException):
            self.flow.poll("session", "user-1", first.authorization_id)
        self.assertEqual(self.approve(second).status, "authorized")

    def test_expiration_and_denial_are_terminal_without_saving_tokens(self):
        for upstream, expected in [("access_denied", "denied"), ("expired_token", "expired")]:
            device = self.start()
            self.now += 5
            self.post.return_value = response({"error": upstream})
            self.assertEqual(
                self.flow.poll("session", "user-1", device.authorization_id).status, expected
            )
        device = self.start(expires=5)
        self.now += 5
        count = self.post.call_count
        self.assertEqual(
            self.flow.poll("session", "user-1", device.authorization_id).status, "expired"
        )
        self.assertEqual(self.post.call_count, count)
        self.keys.save_key.assert_not_called()

    def test_rejects_missing_scopes_and_unhandled_expiring_tokens(self):
        for token_data in [
            {"access_token": "x", "scope": "read:user,public_repo"},
            {
                "access_token": "x",
                "scope": ",".join(SCOPES),
                "expires_in": 28800,
                "refresh_token": "refresh",
            },
        ]:
            device = self.start()
            self.now += 5
            self.post.return_value = response(token_data)
            with self.assertRaises(HTTPException):
                self.flow.poll("session", "user-1", device.authorization_id)
            self.keys.save_key.assert_not_called()

    def test_network_error_is_safe_and_can_be_retried(self):
        device = self.start()
        self.now += 5
        self.post.side_effect = httpx.ReadTimeout("must not echo device code")
        with self.assertRaises(HTTPException) as ctx:
            self.flow.poll("session", "user-1", device.authorization_id)
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertNotIn("must not echo", ctx.exception.detail)
        self.post.side_effect = None
        self.assertEqual(self.approve(device).status, "authorized")

    def test_new_token_is_used_for_repo_creation_and_codegen_git_without_secret(self):
        device = self.start()
        self.approve(device)
        service = GitHubService()
        service.api_keys_service = self.keys
        self.post.return_value = response(
            {
                "id": 1,
                "name": "generated",
                "full_name": "owner/generated",
                "private": False,
                "html_url": "https://github.com/owner/generated",
            }
        )
        repo = service.create_repo("session", "user-1", "generated", "Generated by KOSMO")
        self.assertFalse(repo.private)
        self.assertIs(self.post.call_args.kwargs["json"]["private"], False)
        self.assertEqual(
            self.post.call_args.kwargs["headers"]["Authorization"], "Bearer test-oauth-token"
        )
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("app.modules.github.service._run_git", return_value="") as git,
        ):
            self.assertTrue(
                service.prepare_workspace_repo(
                    "session", "user-1", "owner/generated", "main", temporary
                )
            )
            self.assertEqual(git.call_args.args[0][0], "clone")
            self.assertEqual(git.call_args.kwargs["token"], "test-oauth-token")
        with patch("app.modules.github.service._run_git") as git:
            git.side_effect = ["", " M code.py", "", "commit-sha", ""]
            with patch.object(service, "prepare_workspace_repo"):
                service.commit_and_push_workspace(
                    "session",
                    "user-1",
                    "owner/generated",
                    "main",
                    str(Path.cwd()),
                    "Código generado",
                )
            self.assertEqual(git.call_args.kwargs["token"], "test-oauth-token")
            self.assertIn("push", git.call_args.args[0])

    def test_github_forbidden_does_not_delete_a_valid_connection(self):
        service = GitHubService()
        service.api_keys_service = self.keys
        self.stored["user-1"] = "existing-token"
        with patch("app.modules.github.service.httpx.get", return_value=response({}, status=403)):
            self.assertFalse(service.get_status("session", "user-1").connected)
        self.keys.delete_key.assert_not_called()

    def test_repository_creation_checks_the_visibility_returned_by_github(self):
        service = GitHubService()
        service.api_keys_service = self.keys
        self.stored["user-1"] = "existing-token"
        self.post.return_value = response(
            {
                "id": 1,
                "name": "generated",
                "full_name": "owner/generated",
                "private": True,
                "visibility": "private",
                "html_url": "https://github.com/owner/generated",
            },
            status=201,
        )
        with self.assertRaises(HTTPException) as ctx:
            service.create_repo("session", "user-1", "generated", "")
        self.assertEqual(ctx.exception.detail, "github_repo_not_public")

    def test_git_uses_environment_header_not_url_or_arguments(self):
        with patch("app.modules.github.service.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            _run_git(["push", "origin", "HEAD:main"], Path.cwd(), "test-oauth-token")
            self.assertNotIn("test-oauth-token", str(run.call_args.args))
            header = run.call_args.kwargs["env"]["GIT_CONFIG_VALUE_0"]
            self.assertIn(base64.b64encode(b"x-access-token:test-oauth-token").decode(), header)


class TestDeviceRoutes(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(router, prefix="/api/v1")
        self.client = TestClient(self.app)

    def test_all_device_routes_require_a_kosmo_session(self):
        for route in ["start", "poll", "cancel"]:
            result = self.client.post(
                f"/api/v1/github/oauth/device/{route}",
                json={"authorization_id": "opaque-id-that-is-long-enough"},
            )
            self.assertEqual(result.status_code, 401)
        self.assertEqual(self.client.get("/api/v1/github/oauth/authorize").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/github/oauth/callback").status_code, 404)

    def test_authenticated_poll_uses_current_user_and_returns_no_token(self):
        self.app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            "owner", None, "session"
        )
        from app.modules.github.router import service

        with patch.object(
            service.device_flow, "poll", return_value={"status": "authorized", "interval": 5}
        ) as poll:
            result = self.client.post(
                "/api/v1/github/oauth/device/poll",
                json={"authorization_id": "opaque-id-that-is-long-enough"},
            )
            self.assertEqual(result.json(), {"status": "authorized", "interval": 5})
            poll.assert_called_once_with("session", "owner", "opaque-id-that-is-long-enough")

    def test_repo_creation_rejects_private_visibility_before_calling_github(self):
        self.app.dependency_overrides[get_current_user] = lambda: CurrentUser("owner", None, "session")
        with patch("app.modules.github.router.service.create_repo") as create:
            for visibility in ({"private": True}, {"visibility": "private"}):
                with self.subTest(visibility=visibility):
                    result = self.client.post("/api/v1/github/repos", json={"name": "generated", **visibility})
                    self.assertEqual(result.status_code, 422)
            create.assert_not_called()

    def test_repo_creation_accepts_omitting_visibility(self):
        self.app.dependency_overrides[get_current_user] = lambda: CurrentUser("owner", None, "session")
        repo = {
            "id": 1,
            "name": "generated",
            "full_name": "owner/generated",
            "private": False,
            "html_url": "https://github.com/owner/generated",
        }
        with patch("app.modules.github.router.service.create_repo", return_value=repo) as create:
            result = self.client.post("/api/v1/github/repos", json={"name": "generated"})
            self.assertEqual(result.status_code, 200)
            self.assertFalse(result.json()["private"])
            create.assert_called_once_with("session", "owner", "generated", "")
