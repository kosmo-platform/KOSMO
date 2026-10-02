"""Run with the official Python container; no host Python installation required."""
import base64
import re
import secrets
from pathlib import Path


def generate_config(directory: Path) -> str:
    version = (directory / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", version):
        raise ValueError("VERSION no es una etiqueta válida de Docker")
    replacements = {
        "__VERSION__": version,
        "__POSTGRES_PASSWORD__": secrets.token_hex(32),
        "__JWT_SECRET_KEY__": secrets.token_hex(32),
        "__ENCRYPTION_KEY__": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    }
    config = (directory / ".env.example").read_text(encoding="utf-8")
    for marker, value in replacements.items():
        config = config.replace(marker, value)
    return config


if __name__ == "__main__":
    print(generate_config(Path(__file__).resolve().parent), end="")
