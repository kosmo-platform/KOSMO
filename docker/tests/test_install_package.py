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


class InstallerTests(unittest.TestCase):
    def test_distributed_github_connection_only_contains_the_public_client_id(self):
        config = configure.config_values(configure.generate_config(ROOT / "install"))
        self.assertEqual(config["GITHUB_CLIENT_ID"], "Ov23liVKBmHHgKKF9vld")
        for legacy in ("GITHUB_CLIENT_SECRET", "GITHUB_REDIRECT_URI", "AUTH_PROVIDER", "DB_PROVIDER"):
            self.assertNotIn(legacy, config)
        self.assertEqual(config["CODEGEN_SYNC_GITHUB"], "true")
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(package_install("device-test", Path(tmp))) as bundle:
                for filename in ["kosmo/.env.example", "kosmo/compose.yaml"]:
                    data = bundle.read(filename)
                    self.assertIn(b"Ov23liVKBmHHgKKF9vld", data)
                    for legacy in (
                        b"GITHUB_CLIENT_SECRET",
                        b"GITHUB_REDIRECT_URI",
                        b"AUTH_PROVIDER",
                        b"DB_PROVIDER",
                        b"VITE_AUTH_PROVIDER",
                        b"VITE_SUPABASE",
                    ):
                        self.assertNotIn(legacy, data)

    def test_generated_secrets_are_unique_and_valid(self):
        a = dict(line.split("=", 1) for line in configure.generate_config(ROOT / "install").splitlines() if line and not line.startswith("#"))
        b = dict(line.split("=", 1) for line in configure.generate_config(ROOT / "install").splitlines() if line and not line.startswith("#"))
        for key in ("POSTGRES_PASSWORD", "JWT_SECRET_KEY", "ENCRYPTION_KEY"):
            self.assertNotEqual(a[key], b[key])
        self.assertRegex(a["KOSMO_PROJECT"], r"^kosmo-[0-9a-f]{12}$")
        self.assertNotEqual(a["KOSMO_PROJECT"], b["KOSMO_PROJECT"])
        self.assertEqual(len(a["JWT_SECRET_KEY"]), 64)
        self.assertEqual(len(base64.urlsafe_b64decode(a["ENCRYPTION_KEY"])), 32)

    def test_archive_has_only_distributable_files_and_correct_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = package_install("v2.3.4", Path(tmp))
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
        config = configure.generate_config(ROOT / "install")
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
            first = package_install("sha-test", Path(tmp)).read_bytes()
            second = package_install("sha-test", Path(tmp)).read_bytes()
            self.assertEqual(first, second)

    def test_version_cannot_escape_output_directory(self):
        for value in ("../../personal", "v1.0.0; echo unsafe", "", "invalid tag", "__VERSION__"):
            with self.assertRaises(ValueError):
                package_install(value, ROOT / "dist-install")


if __name__ == "__main__":
    unittest.main()
