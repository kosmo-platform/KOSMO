"""Build a distributable ZIP using an explicit allowlist; never copy live secrets."""
import argparse
import hashlib
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "compose.yaml", ".env.example", "configure.py", "release.py", "kosmo.ps1", "kosmo.sh",
    "README.md",
)


def package_install(version: str, output: Path, *, registry: str, github_client_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", version) or re.fullmatch(r"__[A-Z][A-Z0-9_]*__", version):
        raise ValueError("La versión debe ser una etiqueta válida de Docker")
    if not re.fullmatch(r"ghcr\.io/[a-z0-9][a-z0-9-]*", registry):
        raise ValueError("El registro debe ser ghcr.io/PROPIETARIO (en minúsculas)")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", github_client_id):
        raise ValueError("Configura el Client ID público de la OAuth App de KOSMO")
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"kosmo-{version}.zip"
    contents = {name: (ROOT / "install" / name).read_bytes() for name in FILES}
    contents[".env.example"] = (
        contents[".env.example"]
        .replace(b"__REGISTRY__", registry.encode("ascii"))
        .replace(b"__GITHUB_CLIENT_ID__", github_client_id.encode("ascii"))
    )
    contents["VERSION"] = f"{version}\n".encode()
    contents["postgres/init-auth.sql"] = (ROOT / "docker/postgres/init-auth.sql").read_bytes()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, data in sorted(contents.items()):
            if name.endswith((".sh", ".py", ".yaml", ".md", ".sql")):
                data = data.replace(b"\r\n", b"\n")
            if name.endswith(".ps1") and not data.startswith(b"\xef\xbb\xbf"):
                data = b"\xef\xbb\xbf" + data
            entry = zipfile.ZipInfo(f"kosmo/{name}")
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            bundle.writestr(entry, data)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--github-client-id", required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "dist-install")
    options = parser.parse_args()
    try:
        print(package_install(
            options.version, options.output,
            registry=options.registry, github_client_id=options.github_client_id,
        ))
    except ValueError as error:
        parser.exit(1, f"{error}\n")
