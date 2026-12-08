import base64
import hashlib
import importlib.util
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docker"))
from package_install import FILES, package_install

spec = importlib.util.spec_from_file_location("configure", ROOT / "install/configure.py")
configure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configure)


REGISTRY = "ghcr.io/project-owner"
CLIENT_ID = "Ov23ExamplePublicClient"


class InstallerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        with zipfile.ZipFile(self.package("device-test", self.directory)) as bundle:
            bundle.extractall(self.directory)
        self.install = self.directory / "kosmo"

    def package(self, version, output):
        return package_install(version, output, registry=REGISTRY, github_client_id=CLIENT_ID)

    def test_distributed_github_connection_only_contains_the_public_client_id(self):
        config = configure.config_values(configure.generate_config(self.install))
        self.assertEqual(config["GITHUB_CLIENT_ID"], CLIENT_ID)
        self.assertEqual(config["KOSMO_REGISTRY"], REGISTRY)
        self.assertEqual(config["CODEGEN_SYNC_GITHUB"], "true")
        for filename in (".env.example", "compose.yaml"):
            data = (self.install / filename).read_text(encoding="utf-8")
            for legacy in (
                "GITHUB_CLIENT_SECRET", "GITHUB_REDIRECT_URI", "AUTH_PROVIDER",
                "DB_PROVIDER", "VITE_AUTH_PROVIDER", "VITE_SUPABASE",
            ):
                self.assertNotIn(legacy, data)
        compose = (self.install / "compose.yaml").read_text(encoding="utf-8")
        self.assertEqual(compose.count("${KOSMO_REGISTRY:?Falta KOSMO_REGISTRY}"), 4)
        self.assertIn("GITHUB_CLIENT_ID: ${GITHUB_CLIENT_ID:-}", compose)

    def test_generated_secrets_are_unique_and_valid(self):
        a = dict(line.split("=", 1) for line in configure.generate_config(self.install).splitlines() if line and not line.startswith("#"))
        b = dict(line.split("=", 1) for line in configure.generate_config(self.install).splitlines() if line and not line.startswith("#"))
        for key in ("POSTGRES_PASSWORD", "JWT_SECRET_KEY", "ENCRYPTION_KEY"):
            self.assertNotEqual(a[key], b[key])
        self.assertRegex(a["KOSMO_PROJECT"], r"^kosmo-[0-9a-f]{12}$")
        self.assertNotEqual(a["KOSMO_PROJECT"], b["KOSMO_PROJECT"])
        self.assertEqual(len(a["JWT_SECRET_KEY"]), 64)
        self.assertEqual(len(base64.urlsafe_b64decode(a["ENCRYPTION_KEY"])), 32)

    def test_archive_has_only_distributable_files_and_correct_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = self.package("v2.3.4", Path(tmp))
            with zipfile.ZipFile(archive) as bundle:
                expected = {f"kosmo/{file}" for file in FILES} | {"kosmo/VERSION", "kosmo/postgres/init-auth.sql"}
                self.assertEqual(set(bundle.namelist()), expected)
                self.assertEqual(bundle.read("kosmo/VERSION"), b"v2.3.4\n")
                self.assertNotIn(b"\r", bundle.read("kosmo/kosmo.sh"))
                self.assertEqual(bundle.read("kosmo/postgres/init-auth.sql"), (ROOT / "docker/postgres/init-auth.sql").read_bytes().replace(b"\r\n", b"\n"))
            self.assertIn(hashlib.sha256(archive.read_bytes()).hexdigest(), archive.with_suffix(".zip.sha256").read_text())

    def test_copied_template_is_rejected_before_docker_pull(self):
        template = (ROOT / "install/.env.example").read_text(encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "marcadores sin generar"):
            configure.validate_config(template)

    def test_existing_generated_config_is_valid_without_rotating_secrets(self):
        config = configure.generate_config(self.install)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "configure.py").write_bytes((ROOT / "install/configure.py").read_bytes())
            path = directory / ".env.docker"
            path.write_text(config, encoding="utf-8")
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(directory / "configure.py"), "--validate"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), before)
            self.assertNotIn("JWT_SECRET_KEY=", result.stdout + result.stderr)

    def test_version_file_cannot_contain_a_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "VERSION").write_text("__VERSION__\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "VERSION"):
                configure.generate_config(directory)

    def test_packaging_is_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = self.package("sha-test", Path(tmp)).read_bytes()
            second = self.package("sha-test", Path(tmp)).read_bytes()
            self.assertEqual(first, second)

    def test_packaging_rejects_invalid_registry_or_missing_client_id(self):
        for registry, client_id in (
            ("https://ghcr.io/project-owner", CLIENT_ID),
            (REGISTRY, ""),
            (REGISTRY, "invalid\nKOSMO_PROJECT=unexpected"),
        ):
            with self.subTest(registry=registry, client_id=client_id), self.assertRaises(ValueError):
                package_install("v2.3.4", self.directory, registry=registry, github_client_id=client_id)

    def test_version_cannot_escape_output_directory(self):
        for value in ("../../personal", "v1.0.0; echo unsafe", "", "invalid tag", "__VERSION__"):
            with self.assertRaises(ValueError):
                self.package(value, self.directory)


if __name__ == "__main__":
    unittest.main()
