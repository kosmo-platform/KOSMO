"""Unit tests for the full cascading parallel downstream propagation system (Overview -> Requirements -> Design)."""

import asyncio
import unittest
from unittest.mock import MagicMock, patch

from app.modules.agents.propagation.downstream_analyzer import analyze_downstream_impact
from app.modules.agents.propagation.downstream_fetcher import fetch_downstream_generated_artifacts
from app.modules.agents.propagation.parallel_propagation import propagate_cascade, propagate_cascade_sync
from app.modules.agents.propagation.schemas import DownstreamImpact


class TestCascadePropagation(unittest.TestCase):

    @patch("app.modules.agents.propagation.downstream_fetcher._get_db")
    def test_fetch_specs_downstream(self, mock_get_db):
        """Test that source_doc_key='specs' fetches generated overviews for all specs."""
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        mock_docs = MagicMock()
        mock_docs.data = [
            {"doc_key": "overview", "spec_id": "spec-1", "content": "# Overview Modulo 1"},
            {"doc_key": "overview", "spec_id": "spec-2", "content": "# Overview Modulo 2"},
        ]

        mock_specs = MagicMock()
        mock_specs.data = [
            {"id": "spec-1", "name": "Módulo Auth", "description": "Desc 1", "dependencies": []},
            {"id": "spec-2", "name": "Módulo Pagos", "description": "Desc 2", "dependencies": ["spec-1"]},
        ]

        def mock_table(name):
            tbl = MagicMock()
            if name == "documents":
                tbl.select.return_value.eq.return_value.execute.return_value = mock_docs
            elif name == "specs":
                tbl.select.return_value.eq.return_value.order.return_value.execute.return_value = mock_specs
            elif name == "projects":
                tbl.select.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"name": "Test Proj"}])
            return tbl

        mock_db.table.side_effect = mock_table

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="p123",
            source_doc_key="specs",
        )

        self.assertEqual(len(artifacts), 2)
        self.assertEqual(artifacts[0]["doc_key"], "overview")
        self.assertEqual(artifacts[0]["spec_id"], "spec-1")
        self.assertEqual(artifacts[0]["spec_name"], "Módulo Auth")
        self.assertEqual(artifacts[1]["doc_key"], "overview")
        self.assertEqual(artifacts[1]["spec_id"], "spec-2")

    @patch("app.modules.agents.propagation.downstream_fetcher._get_db")
    def test_fetch_overview_downstream(self, mock_get_db):
        """Test that source_doc_key='overview' fetches requirements for the specified spec_id."""
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        mock_docs = MagicMock()
        mock_docs.data = [
            {"doc_key": "requirements", "spec_id": "spec-1", "content": "# Requisitos Modulo 1"},
        ]

        mock_specs = MagicMock()
        mock_specs.data = [
            {"id": "spec-1", "name": "Módulo Auth", "description": "Desc 1", "dependencies": []},
        ]

        def mock_table(name):
            tbl = MagicMock()
            if name == "documents":
                tbl.select.return_value.eq.return_value.or_.return_value.execute.return_value = mock_docs
            elif name == "specs":
                tbl.select.return_value.eq.return_value.order.return_value.execute.return_value = mock_specs
            elif name == "projects":
                tbl.select.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"name": "Test Proj"}])
            return tbl

        mock_db.table.side_effect = mock_table

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="p123",
            source_doc_key="overview",
            source_spec_id="spec-1",
        )

        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0]["doc_key"], "requirements")
        self.assertEqual(artifacts[0]["spec_id"], "spec-1")
        self.assertEqual(artifacts[0]["name"], "Requerimientos: Módulo Auth")

    @patch("app.modules.agents.propagation.downstream_fetcher._get_db")
    def test_fetch_requirements_downstream(self, mock_get_db):
        """Test that source_doc_key='requirements' fetches design for the specified spec_id."""
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        mock_docs = MagicMock()
        mock_docs.data = [
            {"doc_key": "design", "spec_id": "spec-1", "content": "class AuthService:\n    pass"},
        ]

        mock_specs = MagicMock()
        mock_specs.data = [
            {"id": "spec-1", "name": "Módulo Auth", "description": "Desc 1", "dependencies": []},
        ]

        def mock_table(name):
            tbl = MagicMock()
            if name == "documents":
                tbl.select.return_value.eq.return_value.or_.return_value.execute.return_value = mock_docs
            elif name == "specs":
                tbl.select.return_value.eq.return_value.order.return_value.execute.return_value = mock_specs
            elif name == "projects":
                tbl.select.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"name": "Test Proj"}])
            return tbl

        mock_db.table.side_effect = mock_table

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="p123",
            source_doc_key="requirements",
            source_spec_id="spec-1",
        )

        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0]["doc_key"], "design")
        self.assertEqual(artifacts[0]["spec_id"], "spec-1")
        self.assertEqual(artifacts[0]["name"], "Diseño: Módulo Auth")

    def test_analyze_downstream_impact_overview(self):
        """Test analyzing Specs -> Overview impact."""
        mock_model = MagicMock()
        mock_model.invoke.return_value.content = """{
            "impact_level": "cambio_menor",
            "reasoning": "Se actualizó la descripción del alcance de autenticación.",
            "proposed_summary": "Se actualizó el alcance en el Overview.",
            "changes": [{"action": "modify", "section": "Alcance (Scope)", "detail": "Soporte MFA"}],
            "proposed_content": "# Overview: Módulo Auth\\n\\n## 1. Problema y Objetivo\\nNuevo objetivo"
        }"""

        downstream_art = {
            "doc_key": "overview",
            "spec_id": "spec-1",
            "spec_name": "Módulo Auth",
            "name": "Overview: Módulo Auth",
            "content": "# Overview: Módulo Auth\n\n## 1. Problema y Objetivo\nObjetivo viejo",
        }

        result = analyze_downstream_impact(
            model=mock_model,
            source_original_content="Specs Original",
            source_proposed_content="Specs Propuestas",
            proposed_change_summary="Actualizar MFA en Auth",
            downstream_artifact=downstream_art,
            source_doc_key="specs",
        )

        self.assertEqual(result.impact_level, "cambio_menor")
        self.assertEqual(result.spec_id, "spec-1")
        self.assertEqual(result.spec_name, "Módulo Auth")
        self.assertEqual(len(result.changes), 1)
        self.assertIn("MFA", result.changes[0]["detail"])

    @patch("app.modules.agents.propagation.parallel_propagation.fetch_downstream_generated_artifacts")
    @patch("app.modules.agents.propagation.parallel_propagation.analyze_downstream_impact")
    def test_cascade_smart_cutoff(self, mock_analyze, mock_fetch):
        """Test that if Overview evaluates to 'sin_cambio', Requirements and Design are NOT evaluated."""
        # 1. Mock fetch artifacts for specs
        mock_fetch.side_effect = [
            # First call: fetch overviews for specs
            [
                {
                    "doc_key": "overview",
                    "spec_id": "spec-1",
                    "spec_name": "Módulo Auth",
                    "name": "Overview: Módulo Auth",
                    "content": "# Overview 1",
                },
                {
                    "doc_key": "overview",
                    "spec_id": "spec-2",
                    "spec_name": "Módulo Pagos",
                    "name": "Overview: Módulo Pagos",
                    "content": "# Overview 2",
                },
            ],
            # Second call: fetch requirements for spec-1 (which changed)
            [
                {
                    "doc_key": "requirements",
                    "spec_id": "spec-1",
                    "spec_name": "Módulo Auth",
                    "name": "Requerimientos: Módulo Auth",
                    "content": "# Reqs 1",
                }
            ],
            # Third call: fetch design for spec-1 (since reqs changed)
            [
                {
                    "doc_key": "design",
                    "spec_id": "spec-1",
                    "spec_name": "Módulo Auth",
                    "name": "Diseño: Módulo Auth",
                    "content": "class AuthService:\n    pass",
                }
            ],
        ]

        # 2. Mock analyze impact:
        # - spec-1 overview: cambio_menor
        # - spec-2 overview: sin_cambio (SHOULD BE CUT OFF)
        # - spec-1 reqs: cambio_menor
        # - spec-1 design: cambio_menor
        mock_analyze.side_effect = [
            DownstreamImpact(
                doc_key="overview",
                spec_id="spec-1",
                spec_name="Módulo Auth",
                name="Overview: Módulo Auth",
                impact_level="cambio_menor",
                reasoning="Cambio en auth",
                proposed_summary="Actualizado overview auth",
                changes=[{"action": "modify", "section": "Alcance", "detail": "Detalle"}],
                original_content="# Overview 1",
                proposed_content="# Overview 1 Updated",
            ),
            DownstreamImpact(
                doc_key="overview",
                spec_id="spec-2",
                spec_name="Módulo Pagos",
                name="Overview: Módulo Pagos",
                impact_level="sin_cambio",
                reasoning="Sin cambios",
                proposed_summary="Sin cambios necesarios.",
                changes=[],
                original_content="# Overview 2",
                proposed_content="# Overview 2",
            ),
            DownstreamImpact(
                doc_key="requirements",
                spec_id="spec-1",
                spec_name="Módulo Auth",
                name="Requerimientos: Módulo Auth",
                impact_level="cambio_menor",
                reasoning="Requisitos actualizados",
                proposed_summary="Actualizados reqs auth",
                changes=[{"action": "modify", "section": "Req 1", "detail": "Detalle"}],
                original_content="# Reqs 1",
                proposed_content="# Reqs 1 Updated",
            ),
            DownstreamImpact(
                doc_key="design",
                spec_id="spec-1",
                spec_name="Módulo Auth",
                name="Diseño: Módulo Auth",
                impact_level="cambio_menor",
                reasoning="Diseño actualizado",
                proposed_summary="Actualizado diseño auth",
                changes=[{"action": "modify", "section": "AuthService", "detail": "Nuevo método"}],
                original_content="class AuthService:\n    pass",
                proposed_content="class AuthService:\n    def login(): pass",
            ),
        ]

        progress_logs = []

        impacts = propagate_cascade_sync(
            model=MagicMock(),
            access_token="fake_token",
            project_id="p123",
            source_doc_key="specs",
            source_spec_id=None,
            source_original_content="# Specs Original",
            source_proposed_content="# Specs Propuestas",
            change_summary="Actualizar módulo auth",
            on_progress=lambda msg: progress_logs.append(msg),
        )

        # Verify impacts returned:
        # spec-1 overview, spec-2 overview, spec-1 requirements, spec-1 design = 4 total
        self.assertEqual(len(impacts), 4)

        # Confirm spec-2 requirements/design was NOT fetched or analyzed
        spec_2_impacts = [i for i in impacts if i.spec_id == "spec-2"]
        self.assertEqual(len(spec_2_impacts), 1)
        self.assertEqual(spec_2_impacts[0].doc_key, "overview")
        self.assertEqual(spec_2_impacts[0].impact_level, "sin_cambio")

        # Confirm spec-1 went all the way to design
        spec_1_keys = [i.doc_key for i in impacts if i.spec_id == "spec-1"]
        self.assertEqual(spec_1_keys, ["overview", "requirements", "design"])

        # Confirm progress logs were emitted
        self.assertTrue(len(progress_logs) > 0)

    @patch("app.modules.agents.service._resolve_model")
    @patch("app.modules.agents.service._read_project_info_from_db")
    @patch("app.modules.agents.service._read_brief_from_db")
    @patch("app.modules.agents.service._read_roadmap_from_db")
    @patch("app.modules.agents.service._get_conversation_history_messages")
    @patch("app.modules.agents.service.save_chat_message_to_db")
    @patch("app.modules.agents.propagation.propagate_cascade")
    def test_stream_chat_agent_propagation_async(
        self,
        mock_propagate,
        mock_save_db,
        mock_history,
        mock_roadmap,
        mock_brief,
        mock_proj_info,
        mock_resolve,
    ):
        """Test stream_chat_agent runs asynchronously and executes propagate_cascade without errors."""
        from app.modules.agents.service import stream_chat_agent

        mock_proj_info.return_value = {"name": "Test Project"}
        mock_brief.return_value = "# Discovery Brief Content"
        mock_roadmap.return_value = "# Roadmap Content"
        mock_history.return_value = []
        mock_save_db.return_value = {"id": "msg_uuid_123"}

        mock_model = MagicMock()

        async def _mock_astream(_messages):
            yield MagicMock(content='{"reply_text": "Propuesta lista.", "has_proposal": true, ')
            yield MagicMock(content='"proposal": {"summary": "Ajuste en brief", "proposed_content": "# Nuevo Brief", "changes": []}}')

        mock_model.astream = _mock_astream
        mock_resolve.return_value = mock_model

        mock_propagate.return_value = [
            DownstreamImpact(
                doc_key="roadmap",
                name="Roadmap Maestro",
                impact_level="cambio_menor",
                reasoning="Ajuste menor",
                proposed_summary="Roadmap actualizado",
                changes=[],
                original_content="# Roadmap",
                proposed_content="# Roadmap actualizado",
            )
        ]

        async def _run_stream():
            events = []
            async for ev in stream_chat_agent(
                doc_key="brief",
                project_id="p123",
                user_id="u123",
                access_token="fake_token",
                api_key="fake_key",
                provider="gemini",
                model_name="gemini-2.5-flash",
                message="Quiero cambiar el alcance",
                current_content="# Discovery Brief Content",
            ):
                events.append(ev)
            return events

        events = asyncio.run(_run_stream())
        self.assertTrue(len(events) > 0)
        complete_event = next(e for e in events if e["event"] == "complete")
        self.assertTrue(complete_event["data"]["has_proposal"])
        self.assertEqual(len(complete_event["data"]["downstream_impacts"]), 1)
        self.assertEqual(complete_event["data"]["downstream_impacts"][0]["doc_key"], "roadmap")


if __name__ == "__main__":
    unittest.main()
