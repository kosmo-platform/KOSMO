"""Unit tests for Discovery -> Roadmap & Specs downstream propagation system."""

import unittest
from unittest.mock import MagicMock, patch
from app.modules.agents.propagation.downstream_analyzer import analyze_downstream_impact
from app.modules.agents.propagation.downstream_fetcher import fetch_downstream_generated_artifacts
from app.modules.agents.propagation.schemas import DownstreamImpact
from app.modules.projects.schemas import DocumentUpdateRequest
from app.modules.projects.router import update_document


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

    @patch("app.modules.agents.propagation.downstream_fetcher._get_db")
    def test_fetch_downstream_generated_artifacts_success(self, mock_get_db):
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        # Mock documents query
        mock_docs_res = MagicMock()
        mock_docs_res.data = [
            {"doc_key": "roadmap", "spec_id": None, "content": "# Roadmap Maestro Content"},
            {"doc_key": "specs", "spec_id": None, "content": "# Specs Content"},
        ]

        # Mock specs query
        mock_specs_res = MagicMock()
        mock_specs_res.data = []

        def mock_table(name):
            tbl = MagicMock()
            if name == "documents":
                tbl.select.return_value.eq.return_value.execute.return_value = mock_docs_res
            elif name == "specs":
                tbl.select.return_value.eq.return_value.execute.return_value = mock_specs_res
            return tbl

        mock_db.table.side_effect = mock_table

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="p123",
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

    @patch("app.modules.projects.router.get_supabase_user_client")
    def test_update_document_existing_row(self, mock_get_client):
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        mock_existing = MagicMock()
        mock_existing.data = [{"id": "doc_uuid_123", "generated": True}]
        mock_client.table.return_value.select.return_value.eq.return_value.eq.return_value.is_.return_value.order.return_value.order.return_value.execute.return_value = mock_existing

        user_mock = MagicMock()
        user_mock.access_token = "fake_jwt"

        res = update_document(
            project_id="proj_1",
            doc_key="roadmap",
            payload=DocumentUpdateRequest(content="# Updated Roadmap Content", spec_id=None),
            current_user=user_mock,
        )

        self.assertEqual(res, {"status": "success"})
        self.assertTrue(mock_client.table.return_value.update.called)
        args, kwargs = mock_client.table.return_value.update.call_args
        self.assertEqual(args[0]["content"], "# Updated Roadmap Content")
        self.assertTrue(args[0]["generated"])


if __name__ == "__main__":
    unittest.main()
