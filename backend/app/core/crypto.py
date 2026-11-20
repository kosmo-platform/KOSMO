import base64
import json
import logging
import re
from collections.abc import Iterable

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)

from app.core.config import settings

PROVIDER_PREFIXES: dict[str, str] = {
    "openai": "sk-",
    "google": "AIza",
    "anthropic": "sk-ant-",
    "deepseek": "sk-",
}


def _master_fernet() -> Fernet:
    if not settings.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY is not configured")
    return Fernet(settings.encryption_key.encode())


def _user_fernet(user_id: str | None = None) -> Fernet:
    """Derives a tenant-isolated Fernet key using PBKDF2HMAC with user_id as salt."""
    if not settings.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY is not configured")
    if not user_id:
        return _master_fernet()

    salt = f"kosmo:{user_id}".encode()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100_000,
    )
    derived = base64.urlsafe_b64encode(kdf.derive(settings.encryption_key.encode("utf-8")))
    return Fernet(derived)


def _fernet(user_id: str | None = None) -> Fernet:
    return _user_fernet(user_id)


def encrypt_keys(keys: dict[str, str], user_id: str | None = None) -> str:
    """Encrypts provider API keys dict with tenant-isolated key derivation."""
    return _user_fernet(user_id).encrypt(json.dumps(keys).encode()).decode()


def decrypt_keys(ciphertext: str, user_id: str | None = None) -> dict[str, str]:
    """Decrypts provider API keys dict. Supports user-derived keys with fallback to master."""
    if not ciphertext:
        return {}

    # Try tenant-isolated key first
    if user_id:
        try:
            return json.loads(_user_fernet(user_id).decrypt(ciphertext.encode()))
        except InvalidToken:
            pass  # Fall back to master key for backward compatibility with legacy entries

    try:
        return json.loads(_master_fernet().decrypt(ciphertext.encode()))
    except InvalidToken:
        logger.warning(
            "No se pudo desencriptar las claves API. Es posible que ENCRYPTION_KEY haya cambiado."
        )
        return {}


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "..."
    return f"{key[:4]}...{key[-4:]}"


_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"((?:Authorization\s*:\s*(?:Bearer|Basic)|\bBearer)\s+)[^\s\"';,]{8,}", re.IGNORECASE),
)


def redact_secrets(text: str, extra_secrets: Iterable[str] | None = None) -> str:
    """Enmascara tokens y API keys antes de emitir logs, SSE o persistir errores en BD."""
    if not text:
        return text
    cleaned = str(text)
    if extra_secrets:
        for secret in extra_secrets:
            candidate = str(secret or "").strip()
            if len(candidate) >= 8 and candidate in cleaned:
                cleaned = cleaned.replace(candidate, mask_key(candidate))
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(
            lambda m: (f"{m.group(1)}[REDACTED]" if m.lastindex else "[REDACTED]"),
            cleaned,
        )
    return cleaned
