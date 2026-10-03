import contextlib
import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "install"))
import release


def index(revision=None):
    return {
        "annotations": {release.REVISION: revision} if revision else {},
        "manifests": [{"platform": {"os": "linux", "architecture": arch}} for arch in ("amd64", "arm64")],
    }


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.bootstrap = "sha-" + "a" * 40
        (self.directory / "VERSION").write_text(self.bootstrap)
        self.config = "\n".join([
            "KOSMO_REGISTRY=ghcr.io/owner", "KOSMO_VERSION=sha-" + "b" * 40,
            "KOSMO_UPDATE_CHANNEL=latest", "KOSMO_PROJECT=kosmo-test",
            "POSTGRES_PASSWORD=test-password", "JWT_SECRET_KEY=test-jwt", "ENCRYPTION_KEY=test-encryption",
        ])
        (self.directory / ".env.docker").write_text(self.config)

    def test_latest_pins_all_services_to_the_same_commit(self):
        revision = "c" * 40
        def lookup(registry, service, version):
            if version == "latest":
                self.assertEqual(service, "backend")
            else:
                self.assertEqual(version, "sha-" + revision)
            return index(revision)
        with patch.object(release, "manifest", side_effect=lookup) as manifest:
            self.assertEqual(release.resolve(self.directory), "sha-" + revision)
            self.assertEqual(manifest.call_count, 4)
        self.assertEqual((self.directory / ".env.docker").read_text(), self.config)

    def test_incomplete_delivery_does_not_change_configuration(self):
        revision = "c" * 40
        def lookup(registry, service, version):
            data = index(revision)
            if service == "codegen-runner":
                data["manifests"].pop()
            return data
        with patch.object(release, "manifest", side_effect=lookup):
            with self.assertRaisesRegex(ValueError, "faltan plataformas"):
                release.resolve(self.directory)
        self.assertEqual((self.directory / ".env.docker").read_text(), self.config)

    def test_mismatched_revision_is_rejected(self):
        def lookup(registry, service, version):
            return index("d" * 40 if service == "frontend" else "c" * 40)
        with patch.object(release, "manifest", side_effect=lookup):
            with self.assertRaisesRegex(ValueError, "misma entrega"):
                release.resolve(self.directory)

    def test_unpublished_channel_does_not_downgrade_to_package_bootstrap(self):
        def lookup(registry, service, version):
            if version == "latest":
                raise urllib.error.HTTPError("https://ghcr.io", 404, "missing", {}, None)
            self.assertEqual(version, "sha-" + "b" * 40)
            return index()
        with patch.object(release, "manifest", side_effect=lookup), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(release.resolve(self.directory), "sha-" + "b" * 40)

    def test_registry_denial_does_not_silently_bootstrap(self):
        failure = urllib.error.HTTPError("https://ghcr.io", 401, "denied", {}, None)
        with patch.object(release, "manifest", side_effect=failure):
            with self.assertRaises(urllib.error.HTTPError):
                release.resolve(self.directory)

    def test_channel_without_revision_is_rejected(self):
        with patch.object(release, "manifest", return_value=index()):
            with self.assertRaisesRegex(ValueError, "entrega completa"):
                release.resolve(self.directory)

    def test_pinned_installation_avoids_registry_and_preserves_version(self):
        (self.directory / ".env.docker").write_text(self.config.replace("latest", "pinned"))
        with patch.object(release, "manifest") as manifest:
            self.assertEqual(release.resolve(self.directory), "sha-" + "b" * 40)
            manifest.assert_not_called()

    def test_explicit_version_is_available_without_changing_channel(self):
        with patch.object(release, "manifest") as manifest:
            self.assertEqual(release.resolve(self.directory, "v1.2.3"), "v1.2.3")
            manifest.assert_not_called()
        self.assertEqual((self.directory / ".env.docker").read_text(), self.config)

    def test_invalid_requested_version_cannot_escape_registry_path(self):
        with patch.object(release, "manifest") as manifest:
            with self.assertRaises(ValueError):
                release.resolve(self.directory, "../../other")
            manifest.assert_not_called()


if __name__ == "__main__":
    unittest.main()
