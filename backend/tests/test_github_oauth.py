import json
import time
import unittest
import urllib.parse
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from fastapi import HTTPException

from app.core.config import settings
from app.core.crypto import _fernet
from app.modules.github.service import GitHubService


class TestGitHubOAuth(unittest.TestCase):
    def setUp(self):
        for name, value in {
            "encryption_key": Fernet.generate_key().decode(),
            "github_redirect_uri": "",
            "app_env": "development",
            "backend_cors_origins": "http://localhost:3000,http://127.0.0.1:3000",
        }.items():
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.service = GitHubService()

    def test_get_oauth_authorize_url_missing_client_id(self):
        with patch.object(settings, "github_client_id", None):
            with self.assertRaises(HTTPException) as ctx:
                self.service.get_oauth_authorize_url("user-1", "supabase-jwt")
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("github_oauth_not_configured", str(ctx.exception.detail))

    def test_get_oauth_authorize_url_success(self):
        with (
            patch.object(settings, "github_client_id", "test-client-id"),
            patch.object(settings, "github_client_secret", "test-secret"),
        ):
            url = self.service.get_oauth_authorize_url("user-123", "jwt-abc")
            self.assertTrue(url.startswith("https://github.com/login/oauth/authorize"))
            self.assertIn("client_id=test-client-id", url)
            self.assertIn("scope=repo%2Cread%3Auser", url)
            self.assertIn("state=", url)

            # Decrypt state and verify payload
            parsed = urllib.parse.urlparse(url)
            query = urllib.parse.parse_qs(parsed.query)
            state_token = query["state"][0]
            decrypted = _fernet().decrypt(state_token.encode(), ttl=900).decode()
            payload = json.loads(decrypted)
            self.assertEqual(payload["user_id"], "user-123")
            self.assertTrue(payload["nonce"])
            self.assertNotIn("access_token", payload)
            self.assertNotIn("jwt-abc", url)

    def test_production_older_installer_uses_public_port(self):
        with (
            patch.object(settings, "github_client_id", "test-client-id"),
            patch.object(settings, "github_client_secret", "test-secret"),
            patch.object(settings, "app_env", "production"),
        ):
            url = self.service.get_oauth_authorize_url("user-123")
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            self.assertEqual(query["redirect_uri"], ["http://localhost:3000/api/v1/github/oauth/callback"])
            payload = json.loads(_fernet().decrypt(query["state"][0].encode(), ttl=900))
            self.assertEqual(payload["redirect_uri"], query["redirect_uri"][0])

    def test_explicit_callback_supports_custom_port(self):
        with patch.object(settings, "github_redirect_uri", "http://localhost:4567/api/v1/github/oauth/callback"):
            self.assertEqual(self.service._oauth_redirect_uri(), "http://localhost:4567/api/v1/github/oauth/callback")

    def test_same_callback_works_in_console_and_docker(self):
        callback = "http://localhost:8000/api/v1/github/oauth/callback"
        for mode in ("development", "production"):
            with (
                self.subTest(mode=mode),
                patch.object(settings, "app_env", mode),
                patch.object(settings, "github_redirect_uri", callback),
                patch.object(settings, "github_client_id", "test-client-id"),
                patch.object(settings, "github_client_secret", "test-secret"),
            ):
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.service.get_oauth_authorize_url("user-123")).query)
                self.assertEqual(query["redirect_uri"], [callback])

    def test_invalid_callback_fails_before_authorization(self):
        for url in ("ftp://localhost/api/v1/github/oauth/callback", "http://localhost:bad/api/v1/github/oauth/callback",
                    "http://user:password@localhost:3000/api/v1/github/oauth/callback",
                    "http://localhost:3000/wrong", "http://localhost:3000/api/v1/github/oauth/callback?token=secret"):
            with self.subTest(url=url), patch.object(settings, "github_redirect_uri", url):
                with self.assertRaises(HTTPException) as ctx:
                    self.service._oauth_redirect_uri()
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertNotIn(url, str(ctx.exception.detail))

    def test_production_missing_origin_fails_before_authorization(self):
        with patch.object(settings, "app_env", "production"), patch.object(settings, "backend_cors_origins", ""):
            with self.assertRaises(HTTPException):
                self.service._oauth_redirect_uri()

    def test_handle_oauth_callback_invalid_state(self):
        html = self.service.handle_oauth_callback("code-123", "invalid-state-token")
        self.assertIn("KOSMO_GITHUB_OAUTH_ERROR", html)
        self.assertIn("Error al vincular con GitHub", html)

    def test_handle_oauth_callback_success(self):
        callback = "http://localhost:3000/api/v1/github/oauth/callback"
        state_payload = {"user_id": "user-456", "nonce": "random-nonce", "ts": time.time(), "redirect_uri": callback}
        valid_state = _fernet().encrypt(json.dumps(state_payload).encode()).decode()

        mock_token_resp = MagicMock()
        mock_token_resp.status_code = 200
        mock_token_resp.json.return_value = {
            "access_token": "gho_test1234567890",
            "token_type": "bearer",
            "scope": "repo,read:user",
        }

        with (
            patch.object(settings, "github_client_id", "my-client-id"),
            patch.object(settings, "github_client_secret", "my-secret"),
            patch("httpx.post", return_value=mock_token_resp) as mock_post,
            patch.object(settings, "github_redirect_uri", "http://localhost:4567/api/v1/github/oauth/callback"),
            patch.object(self.service.api_keys_service, "save_key") as mock_save,
        ):
            html = self.service.handle_oauth_callback("auth-code-1", valid_state)
            self.assertIn("KOSMO_GITHUB_OAUTH_SUCCESS", html)
            self.assertIn("¡Conexión Exitosa con GitHub!", html)
            self.assertEqual(mock_post.call_args.kwargs["data"]["redirect_uri"], callback)
            mock_save.assert_called_once_with("", "user-456", "github", "gho_test1234567890")
