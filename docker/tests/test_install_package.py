import base64
import hashlib
import importlib.util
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
    def test_generated_secrets_are_unique_and_valid(self):
        a = dict(line.split("=", 1) for line in configure.generate_config(ROOT / "install").splitlines() if line and not line.startswith("#"))
        b = dict(line.split("=", 1) for line in configure.generate_config(ROOT / "install").splitlines() if line and not line.startswith("#"))
        for key in ("POSTGRES_PASSWORD", "JWT_SECRET_KEY", "ENCRYPTION_KEY"):
            self.assertNotEqual(a[key], b[key])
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

    def test_packaging_is_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = package_install("sha-test", Path(tmp)).read_bytes()
            second = package_install("sha-test", Path(tmp)).read_bytes()
            self.assertEqual(first, second)

    def test_version_cannot_escape_output_directory(self):
        for value in ("../../personal", "v1.0.0; echo unsafe", "", "invalid tag"):
            with self.assertRaises(ValueError):
                package_install(value, ROOT / "dist-install")


if __name__ == "__main__":
    unittest.main()
