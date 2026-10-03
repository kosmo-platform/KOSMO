"""Resolve a public release channel to one complete, immutable KOSMO delivery."""
import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from configure import config_values, validate_config

SERVICES = ("frontend", "backend", "codegen-runner")
REVISION = "org.opencontainers.image.revision"
ACCEPT = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json"


def read_json(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": "KOSMO-installer", **(headers or {})})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def manifest(registry, service, version):
    owner = registry.split("/", 1)[1]
    package = "kosmo-" + service
    query = urllib.parse.urlencode({"service": "ghcr.io", "scope": f"repository:{owner}/{package}:pull"})
    access = read_json("https://ghcr.io/token?" + query)
    token = access.get("token") or access.get("access_token")
    if not token:
        raise ValueError("GHCR no permite la descarga pública de " + package)
    return read_json(
        f"https://ghcr.io/v2/{owner}/{package}/manifests/{version}",
        {"Authorization": "Bearer " + token, "Accept": ACCEPT},
    )


def valid_version(version):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", version) or re.fullmatch(r"__[A-Z][A-Z0-9_]*__", version):
        raise ValueError("La versión no es una etiqueta válida de Docker")
    return version


def resolve(directory: Path, requested=None):
    config = (directory / ".env.docker").read_text(encoding="utf-8-sig")
    validate_config(config)
    values = config_values(config)
    channel = values.get("KOSMO_UPDATE_CHANNEL", "latest")
    if requested:
        valid_version(requested)
        if requested not in ("latest", "edge"):
            return requested
        channel = requested
    if channel == "pinned":
        return values["KOSMO_VERSION"]
    registry = values.get("KOSMO_REGISTRY", "ghcr.io/cesarpantoja1")
    if not re.fullmatch(r"ghcr\.io/[a-z0-9][a-z0-9-]*", registry):
        raise ValueError("El canal automático requiere un registro ghcr.io/PROPIETARIO")
    revision = None
    try:
        # The backend channel is promoted last, after all immutable manifests pass.
        pointer = manifest(registry, "backend", channel)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        # A missing channel must never downgrade an already updated installation.
        version = valid_version(values["KOSMO_VERSION"])
        if version in ("latest", "edge"):
            version = valid_version((directory / "VERSION").read_text(encoding="utf-8-sig").strip())
        if version in ("latest", "edge"):
            raise ValueError("El canal aún no está publicado y el paquete no tiene una versión inicial") from None
        print("El canal aún no está publicado; se conserva la versión configurada.", file=sys.stderr)
    else:
        revision = pointer.get("annotations", {}).get(REVISION, "")
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("El canal no identifica una entrega completa. Revisa la publicación del CD.")
        version = "sha-" + revision

    def verify(service):
        data = manifest(registry, service, version)
        platforms = {(item.get("platform", {}).get("os"), item.get("platform", {}).get("architecture")) for item in data.get("manifests", [])}
        if not {("linux", "amd64"), ("linux", "arm64")} <= platforms:
            raise ValueError("La entrega está incompleta: faltan plataformas en kosmo-" + service)
        if revision and data.get("annotations", {}).get(REVISION) != revision:
            raise ValueError("Las imágenes no corresponden a la misma entrega; la instalación se conserva")

    with ThreadPoolExecutor(max_workers=3) as executor:
        list(executor.map(verify, SERVICES))
    return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version")
    options = parser.parse_args()
    try:
        print(resolve(Path(__file__).resolve().parent, options.version))
    except urllib.error.HTTPError as error:
        parser.exit(1, f"No se pudo consultar la entrega pública (HTTP {error.code}). La instalación se conserva.\n")
    except (urllib.error.URLError, TimeoutError):
        parser.exit(1, "No se pudo consultar GHCR. Revisa Internet y vuelve a ejecutar el inicio.\n")
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + "\n")
