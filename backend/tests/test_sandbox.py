import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


_MODULE_PATH = Path(__file__).resolve().parents[1] / "app/modules/code_agents/sandbox.py"
_SPEC = importlib.util.spec_from_file_location("generator_sandbox", _MODULE_PATH)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)
LocalSandbox = _MODULE.LocalSandbox


class LocalSandboxPathTests(unittest.TestCase):
    def test_accepts_a_frontend_page_under_virtual_app_root(self):
        with tempfile.TemporaryDirectory() as directory:
            sandbox = LocalSandbox(target_dir=directory, clean_app=False)
            sandbox.write_file(
                "/app/frontend/src/pages/ForgotPasswordPage.tsx", "export default function Page() {}"
            )
            self.assertEqual(
                sandbox.read_file("/app/frontend/src/pages/ForgotPasswordPage.tsx"),
                "export default function Page() {}",
            )

    def test_accepts_a_new_nested_frontend_component(self):
        with tempfile.TemporaryDirectory() as directory:
            sandbox = LocalSandbox(target_dir=directory, clean_app=False)
            path = "/app/frontend/src/components/configuracion/HorarioSemanalForm.tsx"
            sandbox.write_file(path, "export default function HorarioSemanalForm() { return null }")
            self.assertIn("HorarioSemanalForm", sandbox.read_file(path) or "")

    def test_rejects_path_traversal_and_non_app_roots(self):
        with tempfile.TemporaryDirectory() as directory:
            sandbox = LocalSandbox(target_dir=directory, clean_app=False)
            with self.assertRaisesRegex(ValueError, "escapes /app"):
                sandbox.write_file("/app/../../outside.txt", "no")
            with self.assertRaisesRegex(ValueError, "escapes /app"):
                sandbox.write_file("C:/outside.txt", "no")

    def test_reading_a_directory_does_not_abort_the_sandbox(self):
        with tempfile.TemporaryDirectory() as directory:
            sandbox = LocalSandbox(target_dir=directory, clean_app=False)
            sandbox.write_file("/app/frontend/src/services/api.ts", "export {}")
            self.assertIsNone(sandbox.read_file("/app/frontend/src/services"))
            self.assertEqual(sandbox.list_files("/app/frontend/src/services"), ["api.ts"])


if __name__ == "__main__":
    unittest.main()
