import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_public_images import PublicImageError, check_image


def manifest(*architectures):
    return {"manifests": [
        {"platform": {"os": "linux", "architecture": arch}}
        for arch in architectures
    ]}


class PublicImageTests(unittest.TestCase):
    def test_public_multiarch_image_uses_only_anonymous_registry_permission(self):
        data = manifest("amd64", "arm64")
        data["manifests"].append({"platform": {"os": "unknown", "architecture": "unknown"}})
        with patch("check_public_images.read_json", side_effect=[{"token": "anonymous-test"}, data]) as request:
            check_image("ghcr.io/example", "backend", "v1.0.0")
        first, second = request.call_args_list
        self.assertEqual(len(first.args), 1)
        self.assertIn("repository%3Aexample%2Fkosmo-backend%3Apull", first.args[0])
        self.assertEqual(second.args[1]["Authorization"], "Bearer anonymous-test")
        self.assertTrue(second.args[0].endswith("/manifests/v1.0.0"))

    def test_private_image_reports_the_package_settings(self):
        error = urllib.error.HTTPError("https://ghcr.io/token", 401, "Unauthorized", {}, None)
        with patch("check_public_images.read_json", side_effect=error):
            with self.assertRaisesRegex(PublicImageError, "kosmo-backend/settings"):
                check_image("ghcr.io/example", "backend", "v1.0.0")

    def test_missing_version_is_distinguished_from_private_package(self):
        error = urllib.error.HTTPError("https://ghcr.io/manifest", 404, "Not Found", {}, None)
        with patch("check_public_images.read_json", side_effect=[{"token": "anonymous-test"}, error]):
            with self.assertRaisesRegex(PublicImageError, "versión publicada no se encuentra"):
                check_image("ghcr.io/example", "frontend", "v1.0.0")

    def test_one_architecture_does_not_pass_delivery(self):
        with patch("check_public_images.read_json", side_effect=[{"token": "anonymous-test"}, manifest("amd64")]):
            with self.assertRaisesRegex(PublicImageError, "faltan las plataformas"):
                check_image("ghcr.io/example", "codegen-runner", "v1.0.0")


if __name__ == "__main__":
    unittest.main()
