import json
import time
import unittest
import urllib.parse
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.core.config import settings
from app.core.crypto import _fernet
from app.modules.github.service import GitHubService


class TestGitHubOAuth(unittest.TestCase):
    def setUp(self):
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
            self.assertEqual(payload["access_token"], "jwt-abc")

    def test_handle_oauth_callback_invalid_state(self):
        html = self.service.handle_oauth_callback("code-123", "invalid-state-token")
        self.assertIn("KOSMO_GITHUB_OAUTH_ERROR", html)
        self.assertIn("Error al vincular con GitHub", html)

    def test_handle_oauth_callback_success(self):
        state_payload = {"user_id": "user-456", "access_token": "jwt-xyz", "ts": time.time()}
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
            patch("httpx.post", return_value=mock_token_resp),
            patch.object(self.service.api_keys_service, "save_key") as mock_save,
        ):
            html = self.service.handle_oauth_callback("auth-code-1", valid_state)
            self.assertIn("KOSMO_GITHUB_OAUTH_SUCCESS", html)
            self.assertIn("¡Conexión Exitosa con GitHub!", html)
            mock_save.assert_called_once_with("jwt-xyz", "user-456", "github", "gho_test1234567890")
