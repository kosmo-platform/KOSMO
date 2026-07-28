import importlib.util
import sys
import unittest
from pathlib import Path


_MODULE_PATH = Path(__file__).resolve().parents[1] / "app/modules/code_agents/design_contract.py"
_SPEC = importlib.util.spec_from_file_location("design_contract", _MODULE_PATH)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)
DesignContractError = _MODULE.DesignContractError
build_design_contract = _MODULE.build_design_contract


VALID_DOCUMENTS = {
    "design_routes": """| Ruta | Usuario y objetivo | Componentes | Datos / acciones | Estados |
| --- | --- | --- | --- | --- |
| /login | Iniciar sesión | LoginForm | POST /auth/login | loading, empty, error, success |""",
    "design_api": """| ID | Método | Ruta completa | Auth | Request | Response | Errores |
| --- | --- | --- | --- | --- | --- |
| login | POST | /api/auth/login | Pública | LoginRequest { email: str, password: str } | LoginResponse { token: str } | 401 INVALID_CREDENTIALS |

Notas: usar python-jose y passlib[bcrypt].""",
    "design_files": """| Ruta | Acción | Responsabilidad | Componente ID |
| --- | --- | --- | --- |
| backend/auth/routes.py | crear | API | api |""",
    "design": '{"classes": [], "relationships": []}',
}


class DesignContractTests(unittest.TestCase):
    def test_requires_all_four_design_artifacts(self):
        documents = dict(VALID_DOCUMENTS)
        documents.pop("design")
        with self.assertRaisesRegex(DesignContractError, "design"):
            build_design_contract(documents)

    def test_builds_handoff_without_legacy_design_json(self):
        contract = build_design_contract(VALID_DOCUMENTS)
        handoff = contract.handoff("auth")
        self.assertEqual(handoff["endpoints"][0]["path"], "/auth/login")
        self.assertEqual(handoff["endpoints"][0]["request"]["name"], "LoginRequest")
        self.assertEqual(handoff["prefix"], "/auth")
        self.assertEqual(
            contract.dependencies,
            ["bcrypt==4.0.1", "passlib[bcrypt]==1.7.4", "python-jose[cryptography]"],
        )

    def test_auth_dependencies_pin_a_compatible_bcrypt_pair(self):
        contract = build_design_contract(VALID_DOCUMENTS)
        self.assertIn("passlib[bcrypt]==1.7.4", contract.dependencies)
        self.assertIn("bcrypt==4.0.1", contract.dependencies)

    def test_rejects_routes_without_all_required_states(self):
        documents = dict(VALID_DOCUMENTS)
        documents["design_routes"] = documents["design_routes"].replace(
            "loading, empty, error, success", "loading, success"
        )
        with self.assertRaisesRegex(DesignContractError, "loading, empty, error or success"):
            build_design_contract(documents)


if __name__ == "__main__":
    unittest.main()
