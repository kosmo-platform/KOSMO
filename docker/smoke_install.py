"""Verify an isolated installation using already pulled/built images; no real API keys."""
import argparse
import json
import os
import re
import socket
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from package_install import ROOT, package_install


def run(*args: str, capture: bool = False) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=capture)
    return result.stdout.strip() if capture else ""


def smoke(version: str, registry: str, github_client_id: str) -> None:
    project = f"kosmo-smoke-{os.urandom(4).hex()}"
    staging = ROOT / "dist-install"
    staging.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="smoke-", dir=staging) as temporary:
        # All cleanup is restricted to the task's own newly created directory.
        directory = Path(temporary).resolve()
        if not directory.is_relative_to(staging.resolve()):
            raise RuntimeError("Directorio de prueba fuera de dist-install")
        archive = package_install(version, directory, registry=registry, github_client_id=github_client_id)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(directory)
        install = directory / "kosmo"
        config = run("python", str(install / "configure.py"), capture=True)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            with socket.socket() as api_listener:
                api_listener.bind(("127.0.0.1", 0))
                api_port = api_listener.getsockname()[1]
        config = config.replace("KOSMO_PORT=3000", f"KOSMO_PORT={port}")
        config = config.replace("KOSMO_API_PORT=8000", f"KOSMO_API_PORT={api_port}")
        config = re.sub(r"^KOSMO_PROJECT=.*$", f"KOSMO_PROJECT={project}", config, flags=re.MULTILINE)
        config = config.replace("KOSMO_UPDATE_CHANNEL=latest", "KOSMO_UPDATE_CHANNEL=pinned")
        env_file = install / ".env.docker"
        env_file.write_text(config, encoding="utf-8")
        prefix = ["docker", "compose", "-p", project, "--env-file", str(env_file), "-f", str(install / "compose.yaml")]
        runner_image = f"{registry}/kosmo-codegen-runner:{version}"
        base = f"http://127.0.0.1:{port}"

        def api(path: str, body=None, token=None, method=None):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            request = urllib.request.Request(base + "/api/v1" + path, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response) if response.status != 204 else None

        try:
            # Test dependencies live only in this disposable container, never in
            # the published runtime image or a user's installation.
            run("docker", "run", "--rm", "--entrypoint", "sh", f"{registry}/kosmo-backend:{version}", "-ec",
                "python -m pip install --quiet --target /tmp/kosmo-tests pytest==9.1.1 && PYTHONPATH=/tmp/kosmo-tests python -m pytest tests/test_agent_initialization.py tests/test_model_pricing.py -q")
            run("docker", "run", "--rm", "--entrypoint", "python", f"{registry}/kosmo-backend:{version}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_codegen_container_runtime.py")
            run("docker", "run", "--rm", "--entrypoint", "python", f"{registry}/kosmo-backend:{version}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_github_oauth.py")
            run("docker", "run", "--rm", "--entrypoint", "python", f"{registry}/kosmo-backend:{version}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_codegen_publication.py")
            run("docker", "run", "--rm", "--entrypoint", "python", f"{registry}/kosmo-backend:{version}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_codegen_verification.py")
            run("docker", "run", "--rm", "--entrypoint", "python", f"{registry}/kosmo-backend:{version}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_design_generation.py")
            run("docker", "run", "--rm", "--entrypoint", "ruff", runner_image, "--version")
            run(*prefix, "up", "-d", "--wait", "--wait-timeout", "180", "db", "codegen-daemon")
            # Load the runner into the dedicated daemon. Also works before GHCR
            # packages have been made public, and never copies registry credentials.
            saver = subprocess.Popen(["docker", "save", runner_image], stdout=subprocess.PIPE)
            try:
                subprocess.run([*prefix, "exec", "-T", "codegen-daemon", "docker", "load"], stdin=saver.stdout, check=True)
            finally:
                if saver.stdout:
                    saver.stdout.close()
                if saver.wait() != 0:
                    raise RuntimeError("No se pudo cargar la imagen runner")
            run(*prefix, "up", "-d", "--wait", "--wait-timeout", "600")
            run(*prefix, "exec", "-T", "backend", "python", "-c", f"from app.modules.codegen.strategies._container_runtime import RuntimeEnvironment; client=RuntimeEnvironment.get_docker_client(); assert client.images.get('{runner_image}').id")
            with urllib.request.urlopen(base + "/auth", timeout=30) as response:
                html = response.read().decode()
                assert response.status == 200 and "<html" in html.lower(), "SSR no disponible"
                assert response.headers.get("X-Content-Type-Options") == "nosniff"
            asset = re.search(r'(?:src|href)="(/assets/[^"?]+\.js)"', html)
            assert asset, "No se encontraron assets de hidratación"
            with urllib.request.urlopen(base + asset.group(1), timeout=30) as response:
                assert response.status == 200
                javascript = response.read().decode()
                assert "localhost:8000" not in javascript, "El bundle conserva la URL de desarrollo"
            user = api("/auth/register", {"email": "smoke@example.com", "password": "Test-install-2026!", "display_name": "Smoke"})
            token = user["access_token"]
            assert api("/github/status", token=token)["connected"] is False
            # Exercise Device Flow through the frontend proxy without contacting GitHub.
            # Real start/poll exchanges and persistence are covered with HTTP doubles above.
            try:
                api("/github/oauth/device/poll", {"authorization_id": "smoke-nonexistent-authorization-id"}, token)
                raise AssertionError("Una autorización inexistente fue aceptada")
            except urllib.error.HTTPError as error:
                assert error.code == 404
            try:
                api("/github/oauth/device/start", {})
                raise AssertionError("Device Flow no exige sesión de KOSMO")
            except urllib.error.HTTPError as error:
                assert error.code == 401
            created = api("/projects", {"name": "Smoke installation", "description": "Prueba sin LLM"}, token)
            project_id = created["id"]
            api(f"/projects/{project_id}/documents/brief", {"content": "# Smoke\nPersistencia verificada", "generated": True}, token, "PUT")
            document = api(f"/projects/{project_id}/documents/brief", token=token)
            assert "Persistencia verificada" in document["content"]
            assert api(f"/projects/{project_id}/specs", token=token) == []
            renewed = api("/auth/refresh", {"refresh_token": user["refresh_token"]})
            # Refresh rotates token_version. Keep using the renewed session,
            # including after a restart clears the backend's token cache.
            token = renewed["access_token"]
            assert api("/auth/me", token=token)["id"] == user["user"]["id"]
            other = api("/auth/register", {"email": "other@example.com", "password": "Test-install-2026!", "display_name": "Other"})
            try:
                api(f"/projects/{project_id}/documents/brief", token=other["access_token"])
                raise AssertionError("Acceso cruzado permitido")
            except urllib.error.HTTPError as error:
                assert error.code == 404
            # Verify the nested user/project workspace through a real runner.
            probe = "/workspaces/smoke-user/smoke-project"
            run(*prefix, "exec", "-T", "backend", "python", "-c", f"from pathlib import Path; p=Path('{probe}'); p.mkdir(parents=True, exist_ok=True); (p/'probe.txt').write_text('shared')")
            help_text = run(*prefix, "exec", "-T", "codegen-daemon", "docker", "run", "--rm", "--mount", f"type=bind,source={probe},target=/workspace", "--entrypoint", "sh", runner_image, "-ec", "test \"$(cat /workspace/probe.txt)\" = shared; python --version; node --version; bun --version; uv --version; echo runner-ok > /workspace/result.txt; opencode run --help 2>&1", capture=True)
            assert all(flag in help_text for flag in ("--format", "--model", "--auto", "--dir", "--print-logs")), f"CLI incompatible: {help_text}"
            run(*prefix, "exec", "-T", "backend", "python", "-c", f"from pathlib import Path; assert Path('{probe}/result.txt').read_text().strip() == 'runner-ok'")
            def installer(action: str):
                if os.name == "nt":
                    return run("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(install / "kosmo.ps1"), "-Action", action)
                return run("bash", str(install / "kosmo.sh"), action)

            installer("status")
            installer("backup")
            backup_dir, = (install / "backups").iterdir()
            assert (backup_dir / "database.dump").stat().st_size > 0
            assert (backup_dir / "workspaces.tar.gz").stat().st_size > 0
            assert (backup_dir / ".env.docker").read_bytes() == env_file.read_bytes()
            run(*prefix, "exec", "-T", "db", "pg_restore", "--list", "/tmp/kosmo-backup.dump", capture=True)
            # Recreate all containers through the real stop script; preserve volumes/config.
            installer("stop")
            installer("start")
            assert api(f"/projects/{project_id}/documents/brief", token=token)["content"] == document["content"]
            run(*prefix, "exec", "-T", "backend", "python", "-c", f"from pathlib import Path; assert Path('{probe}/result.txt').read_text().strip() == 'runner-ok'")
            print("PASS: SSR, assets, API, GitHub Device Flow, register, refresh, CRUD, ownership, runner toolchain, shared workspace, installer backup/stop and persistence")
        except Exception:
            # Do not dump environment or login responses containing secrets.
            run(*prefix, "logs", "--tail", "60", "backend", "frontend", "codegen-init")
            raise
        finally:
            run(*prefix, "down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--github-client-id", required=True)
    args = parser.parse_args()
    smoke(args.version, args.registry, args.github_client_id)
