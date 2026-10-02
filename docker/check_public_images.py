"""Check GHCR delivery without Docker credentials or a GitHub account token."""
import argparse
import json
import re
import urllib.error
import urllib.parse
import urllib.request

SERVICES = ("frontend", "backend", "codegen-runner")
MANIFEST_TYPES = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json"
)


class PublicImageError(RuntimeError):
    pass


def read_json(url: str, headers=None):
    request = urllib.request.Request(
        url, headers={"User-Agent": "KOSMO-delivery-check", **(headers or {})}
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def check_image(registry: str, service: str, version: str) -> None:
    if not re.fullmatch(r"ghcr\.io/[a-z0-9][a-z0-9-]*", registry):
        raise ValueError("El registro debe ser ghcr.io/PROPIETARIO")
    if service not in SERVICES or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", version):
        raise ValueError("Imagen o versión no válida")
    owner = registry.split("/", 1)[1]
    package = f"kosmo-{service}"
    image = f"{registry}/{package}:{version}"
    query = urllib.parse.urlencode({
        "service": "ghcr.io", "scope": f"repository:{owner}/{package}:pull"
    })
    try:
        # Request an anonymous pull token. Never use GITHUB_TOKEN or Docker login.
        access = read_json(f"https://ghcr.io/token?{query}")
        token = access.get("token") or access.get("access_token")
        if not token:
            raise PublicImageError(f"{image}: GHCR no devolvió un permiso de descarga anónimo")
        manifest = read_json(
            f"https://ghcr.io/v2/{owner}/{package}/manifests/{version}",
            {"Authorization": f"Bearer {token}", "Accept": MANIFEST_TYPES},
        )
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise PublicImageError(
                f"{image}: descarga anónima rechazada. Configura este paquete como Public "
                f"en Package settings > Change visibility: "
                f"https://github.com/users/{owner}/packages/container/{package}/settings"
            ) from None
        if error.code == 404:
            raise PublicImageError(f"{image}: la versión publicada no se encuentra en GHCR") from None
        raise PublicImageError(f"{image}: GHCR respondió HTTP {error.code}") from None
    architectures = {
        (entry.get("platform", {}).get("os"), entry.get("platform", {}).get("architecture"))
        for entry in manifest.get("manifests", [])
    }
    if not {("linux", "amd64"), ("linux", "arm64")} <= architectures:
        raise PublicImageError(f"{image}: faltan las plataformas Linux AMD64 o ARM64")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", default="ghcr.io/cesarpantoja1")
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    failed = False
    for service in SERVICES:
        try:
            check_image(args.registry, service, args.version)
            print(f"OK: {args.registry}/kosmo-{service}:{args.version}, público, AMD64 y ARM64")
        except (PublicImageError, ValueError, urllib.error.URLError) as error:
            # No response bodies or registry tokens in logs.
            print(f"::error::{error}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
