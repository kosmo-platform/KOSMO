import unittest
from app.modules.quality_gates.utils import parse_quality_gates_json
from app.modules.quality_gates.schemas import ClarifyOption, ClarifyQuestion


class TestClarifyParsing(unittest.TestCase):
    def test_nested_question(self):
        content = """
        ```json
        {
          "is_finished": false,
          "question": {
            "question_id": "CLAR-001",
            "category": "Security",
            "question": "¿Qué roles pueden acceder?",
            "why_it_matters": "Define la política de autorización",
            "options": [{"id": "A", "label": "Admin", "description": "Solo admin"}]
          }
        }
        ```
        """
        parsed = parse_quality_gates_json(content)
        self.assertIsNotNone(parsed)
        q_dict = parsed.get("question")
        self.assertIsInstance(q_dict, dict)
        self.assertEqual(q_dict["question_id"], "CLAR-001")

    def test_root_question(self):
        content = """
        {
          "is_finished": false,
          "question_id": "CLAR-002",
          "category": "Domain & Data Model",
          "question": "¿Cómo debe manejarse el soft-delete?",
          "why_it_matters": "Afecta la integridad referencial",
          "options": [{"id": "A", "label": "Campo is_active", "description": "Lógico"}]
        }
        """
        parsed = parse_quality_gates_json(content)
        self.assertIsNotNone(parsed)
        q_dict = None
        if isinstance(parsed.get("question"), dict):
            q_dict = parsed.get("question")
        elif "question_id" in parsed:
            q_dict = parsed
        self.assertIsNotNone(q_dict)
        self.assertEqual(q_dict["question_id"], "CLAR-002")

    def test_array_question(self):
        content = """
        {
          "is_finished": false,
          "questions": [
            {
              "question_id": "CLAR-003",
              "category": "Performance",
              "question": "¿Límite de paginación?",
              "options": []
            }
          ]
        }
        """
        parsed = parse_quality_gates_json(content)
        self.assertIsNotNone(parsed)
        q_dict = parsed["questions"][0]
        self.assertIsNotNone(q_dict)
        self.assertEqual(q_dict["question_id"], "CLAR-003")


if __name__ == "__main__":
    unittest.main()
