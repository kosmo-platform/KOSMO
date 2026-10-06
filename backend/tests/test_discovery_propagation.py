"""Unit tests for Discovery -> Roadmap & Specs downstream propagation system."""

import unittest
from unittest.mock import MagicMock, patch

from app.modules.agents.propagation.downstream_analyzer import analyze_downstream_impact
from app.modules.agents.propagation.downstream_fetcher import fetch_downstream_generated_artifacts
from app.modules.agents.propagation.schemas import DownstreamImpact
from app.modules.projects.router import update_document
from app.modules.projects.schemas import DocumentUpdateRequest


class TestDiscoveryPropagation(unittest.TestCase):

    def test_downstream_impact_schema(self):
        impact = DownstreamImpact(
            doc_key="roadmap",
            spec_id=None,
            name="Roadmap Maestro",
            impact_level="cambio_menor",
            reasoning="Actualización de dependencias del módulo 2.",
            proposed_summary="Se actualizó la dependencia del Módulo 2.",
            changes=[{"action": "modify", "section": "Módulo 2", "detail": "Ajuste de interacciones"}],
            original_content="# Roadmap Maestro\n\n### 1. Modulo 1",
            proposed_content="# Roadmap Maestro\n\n### 1. Modulo 1\n### 2. Modulo 2",
        )
        self.assertEqual(impact.doc_key, "roadmap")
        self.assertEqual(impact.impact_level, "cambio_menor")
        self.assertEqual(len(impact.changes), 1)

    @patch("app.modules.agents.propagation.downstream_fetcher.get_sync_session")
    def test_fetch_downstream_generated_artifacts_success(self, mock_get_sync_session):
        mock_session = MagicMock()
        mock_get_sync_session.return_value.__enter__.return_value = mock_session

        mock_project = MagicMock()
        mock_project.name = "Test Proj"
        mock_session.get.return_value = mock_project

        mock_exec = MagicMock()
        mock_exec.all.return_value = [
            ("roadmap", None, "# Roadmap Maestro Content"),
            ("specs", None, "# Specs Content"),
        ]
        mock_exec.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = mock_exec

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="00000000-0000-0000-0000-000000000001",
            source_doc_key="brief",
        )

        self.assertEqual(len(artifacts), 2)
        self.assertEqual(artifacts[0]["doc_key"], "roadmap")
        self.assertEqual(artifacts[0]["name"], "Roadmap Maestro")
        self.assertEqual(artifacts[1]["doc_key"], "specs")
        self.assertEqual(artifacts[1]["name"], "Especificaciones de Módulos")

    def test_analyze_downstream_impact_no_change(self):
        mock_model = MagicMock()
        mock_model.invoke.return_value.content = """{
            "impact_level": "sin_cambio",
            "reasoning": "El cambio es cosmético y no afecta al roadmap.",
            "proposed_summary": "Sin cambios necesarios.",
            "changes": [],
            "proposed_content": "# Roadmap Original Content"
        }"""

        downstream_art = {
            "doc_key": "roadmap",
            "spec_id": None,
            "name": "Roadmap Maestro",
            "content": "# Roadmap Original Content",
        }

        result = analyze_downstream_impact(
            model=mock_model,
            source_original_content="Brief Original",
            source_proposed_content="Brief Propuesto (cosmético)",
            proposed_change_summary="Corrección ortográfica en Resumen Ejecutivo",
            downstream_artifact=downstream_art,
        )

        self.assertEqual(result.impact_level, "sin_cambio")
        self.assertEqual(result.original_content, "# Roadmap Original Content")
        self.assertEqual(result.proposed_content, "# Roadmap Original Content")
        self.assertEqual(len(result.changes), 0)

    def test_analyze_downstream_impact_major_change(self):
        mock_model = MagicMock()
        mock_model.invoke.return_value.content = """{
            "impact_level": "cambio_mayor",
            "reasoning": "Se agrega un nuevo módulo de Análisis Financiero.",
            "proposed_summary": "Se incorporó el Módulo 3.",
            "changes": [{"action": "add", "section": "Módulo 3", "detail": "Análisis Financiero"}],
            "proposed_content": "# Roadmap Maestro\\n\\n### 3. Módulo 3: Análisis Financiero"
        }"""

        downstream_art = {
            "doc_key": "roadmap",
            "spec_id": None,
            "name": "Roadmap Maestro",
            "content": "# Roadmap Original Content",
        }

        result = analyze_downstream_impact(
            model=mock_model,
            source_original_content="Brief Original",
            source_proposed_content="Brief con nuevo módulo financiero",
            proposed_change_summary="Agregar módulo de cálculo financiero",
            downstream_artifact=downstream_art,
        )

        self.assertEqual(result.impact_level, "cambio_mayor")
        self.assertEqual(result.proposed_summary, "Se incorporó el Módulo 3.")
        self.assertIn("Módulo 3", result.proposed_content)
        self.assertEqual(len(result.changes), 1)

    @patch("app.modules.projects.router.get_sync_session")
    @patch("app.modules.projects.router._assert_doc_writable")
    @patch("app.modules.projects.router._assert_project_accessible")
    def test_update_document_existing_row(self, mock_acc, mock_writ, mock_sync_session):
        mock_session = MagicMock()
        mock_sync_session.return_value.__enter__.return_value = mock_session

        mock_doc = MagicMock()
        mock_session.execute.return_value.scalar_one_or_none.return_value = mock_doc

        user_mock = MagicMock()
        user_mock.access_token = "fake_jwt"

        res = update_document(
            project_id="00000000-0000-0000-0000-000000000001",
            doc_key="roadmap",
            payload=DocumentUpdateRequest(content="# Updated Roadmap Content", spec_id=None),
            request=None,
            project=MagicMock(id="00000000-0000-0000-0000-000000000001"),
            current_user=user_mock,
        )

        self.assertEqual(res, {"status": "success"})
        self.assertEqual(mock_doc.content, "# Updated Roadmap Content")
        self.assertTrue(mock_doc.generated)


if __name__ == "__main__":
    unittest.main()
