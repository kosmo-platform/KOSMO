from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.schemas import AuthSessionResponse, ProfileResponse


def test_refresh_accepts_httponly_cookie_without_body() -> None:
    session = AuthSessionResponse(
        access_token="fresh-access",
        refresh_token="rotated-refresh",
        expires_in=3600,
        user=ProfileResponse(id="user-1", email="user@example.com", display_name="User"),
    )
    with patch("app.modules.auth.router.AuthService") as service_cls:
        service_cls.return_value.refresh_token.return_value = session
        response = TestClient(app).post(
            "/api/v1/auth/refresh",
            headers={"cookie": "kosmo_refresh=old-refresh"},
        )

    assert response.status_code == 200
    assert response.json()["access_token"] == "fresh-access"
    service_cls.return_value.refresh_token.assert_called_once_with("old-refresh")
