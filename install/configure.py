"""Run with the official Python container; no host Python installation required."""
import base64
import argparse
import re
import secrets
from pathlib import Path


def config_values(config: str) -> dict[str, str]:
    values = {}
    for line in config.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def validate_config(config: str) -> None:
    values = config_values(config)
    unresolved = [key for key, value in values.items() if re.search(r"__[A-Z][A-Z0-9_]*__", value)]
    if unresolved:
        raise ValueError(
            ".env.docker contiene marcadores sin generar: " + ", ".join(unresolved)
            + ". No copies .env.example como .env.docker; el instalador genera la configuración."
        )
    if not values.get("KOSMO_REGISTRY"):
        raise ValueError("Configura KOSMO_REGISTRY con el valor de .env.example del ZIP publicado.")
    required = ("KOSMO_VERSION", "KOSMO_PROJECT", "POSTGRES_PASSWORD", "JWT_SECRET_KEY", "ENCRYPTION_KEY")
    if any(not values.get(key) for key in required):
        raise ValueError(".env.docker está incompleto. Conserva la configuración original de instalaciones existentes.")
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", values["KOSMO_VERSION"]):
        raise ValueError("KOSMO_VERSION no es una etiqueta válida de Docker")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", values["KOSMO_PROJECT"]):
        raise ValueError("KOSMO_PROJECT no es un nombre válido de Docker Compose")
    if values.get("KOSMO_UPDATE_CHANNEL", "latest") not in ("latest", "edge", "pinned"):
        raise ValueError("KOSMO_UPDATE_CHANNEL debe ser latest, edge o pinned")


def generate_config(directory: Path) -> str:
    version = (directory / "VERSION").read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", version) or re.fullmatch(r"__[A-Z][A-Z0-9_]*__", version):
        raise ValueError("VERSION no es una etiqueta válida de Docker")
    replacements = {
        "__VERSION__": version,
        "__PROJECT__": "kosmo-" + secrets.token_hex(6),
        "__POSTGRES_PASSWORD__": secrets.token_hex(32),
        "__JWT_SECRET_KEY__": secrets.token_hex(32),
        "__ENCRYPTION_KEY__": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    }
    config = (directory / ".env.example").read_text(encoding="utf-8")
    for marker, value in replacements.items():
        config = config.replace(marker, value)
    validate_config(config)
    return config


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate", action="store_true")
    options = parser.parse_args()
    directory = Path(__file__).resolve().parent
    try:
        if options.validate:
            validate_config((directory / ".env.docker").read_text(encoding="utf-8-sig"))
            print("Configuración del instalador válida.")
        else:
            print(generate_config(directory), end="")
    except ValueError as error:
        parser.exit(1, str(error) + "\n")
