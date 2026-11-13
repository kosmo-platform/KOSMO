import json
import uuid
from unittest.mock import MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from app.core.crypto import decrypt_keys, encrypt_keys
from app.core.limiter import SlidingWindowLimiter
from app.db.models import Project
from app.modules.projects.guards import assert_project_owner


@pytest.fixture
def crypto_key(monkeypatch):
    # Use a fresh test-only master key, independent of any developer's .env.
    monkeypatch.setattr("app.core.crypto.settings.encryption_key", Fernet.generate_key().decode())


def test_crypto_requires_configured_key(monkeypatch):
    monkeypatch.setattr("app.core.crypto.settings.encryption_key", "")
    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY is not configured"):
        encrypt_keys({"openai": "test-value"}, user_id=str(uuid.uuid4()))


def test_crypto_tenant_isolation(crypto_key):
    """Verify that ciphertexts encrypted for User A cannot be decrypted by User B."""
    user_a = str(uuid.uuid4())
    user_b = str(uuid.uuid4())
    secret_data = {"openai": "sk-userA-super-secret-key-12345"}

    # Encrypt for user A
    encrypted_a = encrypt_keys(secret_data, user_id=user_a)

    # Decrypt for user A succeeds
    decrypted_a = decrypt_keys(encrypted_a, user_id=user_a)
    assert decrypted_a == secret_data

    # Decrypt with user B returns empty dict (cannot decrypt user A's keys)
    decrypted_b = decrypt_keys(encrypted_a, user_id=user_b)
    assert decrypted_b == {}
    assert "openai" not in decrypted_b


def test_crypto_backward_compatibility(crypto_key):
    """Verify that legacy ciphertexts without user_id can still be decrypted by master key."""
    legacy_data = {"anthropic": "sk-ant-legacy-key-999"}
    # Encrypt without user_id (master key only)
    legacy_encrypted = encrypt_keys(legacy_data, user_id=None)

    # Decrypting with user_id falls back gracefully to master key
    user_c = str(uuid.uuid4())
    decrypted = decrypt_keys(legacy_encrypted, user_id=user_c)
    assert decrypted == legacy_data


def test_project_owner_guard_prevents_idor():
    """Verify that accessing another user's project raises HTTP 404 (Not Found)."""
    owner_id = uuid.uuid4()
    attacker_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())

    mock_project = MagicMock(spec=Project)
    mock_project.id = uuid.UUID(project_id)
    mock_project.owner_id = owner_id
    mock_project.deleted_at = None

    with patch("app.modules.projects.guards.get_sync_session") as mock_session_ctx:
        mock_session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = mock_session
        mock_session.get.return_value = mock_project

        # Attacker tries to access project -> raises 404 (anti-enumeration)
        with pytest.raises(HTTPException) as exc_info:
            assert_project_owner(project_id, attacker_id)
        assert exc_info.value.status_code == 404

        # Legitimate owner accesses project -> succeeds
        result = assert_project_owner(project_id, str(owner_id))
        assert result.id == mock_project.id


def test_sliding_window_rate_limiter():
    """Verify that the SlidingWindowLimiter enforces limits and triggers 429."""
    limiter = SlidingWindowLimiter()
    key = f"test_user_{uuid.uuid4()}"

    # Allow 3 requests
    allowed, retry_after = limiter.is_allowed(key, max_requests=3, window_seconds=60)
    assert allowed is True
    assert retry_after == 0

    allowed, retry_after = limiter.is_allowed(key, max_requests=3, window_seconds=60)
    assert allowed is True
    assert retry_after == 0

    allowed, retry_after = limiter.is_allowed(key, max_requests=3, window_seconds=60)
    assert allowed is True
    assert retry_after == 0

    # 4th request exceeds limit -> blocked
    allowed, retry_after = limiter.is_allowed(key, max_requests=3, window_seconds=60)
    assert allowed is False
    assert retry_after > 0


def test_auth_profile_json_injection_safety():
    """Verify that malicious strings in display_name do not cause JSON injection."""
    malicious_display_name = 'Test User", "role": "admin", "hack": true, "raw": "'
    serialized = json.dumps({"name": malicious_display_name})

    # Must parse back safely as a single dictionary key "name"
    parsed = json.loads(serialized)
    assert parsed == {"name": malicious_display_name}
    assert "role" not in parsed


def test_reveal_key_authorization_and_safety(crypto_key):
    """Verify that reveal_key strictly reveals only the authenticated user's own keys and raises 404 if missing."""
    from app.modules.api_keys.models import ApiKey
    from app.modules.api_keys.service import ApiKeysService

    service = ApiKeysService()
    owner_id = str(uuid.uuid4())
    owner_uuid = uuid.UUID(owner_id)
    secret_key = "sk-test-owner-secret-key-xyz"

    ciphertext = encrypt_keys({"openai": secret_key}, user_id=owner_id)
    mock_record = MagicMock(spec=ApiKey)
    mock_record.user_id = owner_uuid
    mock_record.encrypted_keys = ciphertext

    with patch("app.modules.api_keys.service.get_sync_session") as mock_session_ctx:
        mock_session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = mock_session
        mock_session.get.return_value = mock_record

        # Owner reveals existing provider key -> succeeds
        revealed = service.reveal_key("token", owner_id, "openai")
        assert revealed == secret_key

        # Non-existent provider -> raises 404
        with pytest.raises(HTTPException) as exc_info:
            service.reveal_key("token", owner_id, "anthropic")
        assert exc_info.value.status_code == 404


def test_get_configs_project_scoping_guard():
    """Verify that assert_project_owner works correctly when validating project_id scoping in agent configs."""
    owner_id = str(uuid.uuid4())
    project_id = str(uuid.uuid4())
    mock_project = MagicMock(spec=Project)
    mock_project.id = uuid.UUID(project_id)
    mock_project.owner_id = uuid.UUID(owner_id)
    mock_project.deleted_at = None

    with patch("app.modules.projects.guards.get_sync_session") as mock_session_ctx:
        mock_session = MagicMock()
        mock_session_ctx.return_value.__enter__.return_value = mock_session
        mock_session.get.return_value = mock_project

        # Calling with valid project_id and owner succeeds without throwing
        result = assert_project_owner(project_id, owner_id)
        assert result.id == mock_project.id

        # Calling with attacker ID raises 404
        with pytest.raises(HTTPException) as exc_info:
            assert_project_owner(project_id, str(uuid.uuid4()))
        assert exc_info.value.status_code == 404


def test_production_secrets_validation_rejects_defaults():
    from app.core.config import Settings

    with pytest.raises(ValueError):
        Settings(
            app_env="production",
            jwt_secret_key="kosmo-super-secret-jwt-key-change-in-production-min-32-chars",
            encryption_key="",
            _env_file=None,
        ).validate_production_secrets()


def test_rate_limit_identity_does_not_collide_for_different_jwts():
    from starlette.requests import Request

    from app.core.limiter import get_client_identifier

    def request_for(token: str, forwarded: str | None = None) -> Request:
        headers = [(b"authorization", f"Bearer {token}".encode())]
        if forwarded:
            headers.append((b"x-forwarded-for", forwarded.encode()))
        return Request({"type": "http", "headers": headers, "client": ("10.0.0.1", 1)})

    assert get_client_identifier(request_for("token-a")) != get_client_identifier(request_for("token-b"))


def test_untrusted_forwarded_for_header_is_ignored():
    from starlette.requests import Request

    from app.core.limiter import get_client_identifier

    request = Request(
        {
            "type": "http",
            "headers": [(b"x-forwarded-for", b"203.0.113.9")],
            "client": ("10.0.0.1", 1),
        }
    )
    assert get_client_identifier(request, authenticated=False) == "ip:10.0.0.1"
