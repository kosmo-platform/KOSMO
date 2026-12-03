"""Unit tests for the full cascading parallel downstream propagation system (Overview -> Requirements -> Design)."""

import asyncio
import unittest
import uuid
from unittest.mock import MagicMock, patch

from app.modules.agents.propagation.downstream_analyzer import analyze_downstream_impact
from app.modules.agents.propagation.downstream_fetcher import fetch_downstream_generated_artifacts
from app.modules.agents.propagation.parallel_propagation import (
    propagate_cascade_sync,
)
from app.modules.agents.propagation.schemas import DownstreamImpact


class TestCascadePropagation(unittest.TestCase):

    @patch("app.modules.agents.propagation.downstream_fetcher.get_sync_session")
    def test_fetch_specs_downstream(self, mock_get_sync_session):
        """Test that source_doc_key='specs' fetches generated overviews for all specs."""
        spec_1 = "00000000-0000-0000-0000-000000000001"
        spec_2 = "00000000-0000-0000-0000-000000000002"
        mock_session = MagicMock()
        mock_get_sync_session.return_value.__enter__.return_value = mock_session

        mock_project = MagicMock()
        mock_project.name = "Test Proj"
        mock_session.get.return_value = mock_project

        mock_spec_1 = MagicMock(id=uuid.UUID(spec_1), description="Desc 1", dependencies=[])
        mock_spec_1.name = "Módulo Auth"
        mock_spec_2 = MagicMock(id=uuid.UUID(spec_2), description="Desc 2", dependencies=[mock_spec_1])
        mock_spec_2.name = "Módulo Pagos"

        def mock_execute(stmt):
            res = MagicMock()
            res.all.return_value = [
                ("overview", spec_1, "# Overview Modulo 1"),
                ("overview", spec_2, "# Overview Modulo 2"),
            ]
            res.scalars.return_value.all.return_value = [mock_spec_1, mock_spec_2]
            return res

        mock_session.execute.side_effect = mock_execute

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="00000000-0000-0000-0000-000000000099",
            source_doc_key="specs",
        )

        self.assertEqual(len(artifacts), 2)
        self.assertEqual(artifacts[0]["doc_key"], "overview")
        self.assertEqual(artifacts[0]["spec_id"], spec_1)
        self.assertEqual(artifacts[0]["spec_name"], "Módulo Auth")
        self.assertEqual(artifacts[1]["doc_key"], "overview")
        self.assertEqual(artifacts[1]["spec_id"], spec_2)

    @patch("app.modules.agents.propagation.downstream_fetcher.get_sync_session")
    def test_fetch_overview_downstream(self, mock_get_sync_session):
        """Test that source_doc_key='overview' fetches requirements for the specified spec_id."""
        spec_1 = "00000000-0000-0000-0000-000000000001"
        mock_session = MagicMock()
        mock_get_sync_session.return_value.__enter__.return_value = mock_session

        mock_project = MagicMock()
        mock_project.name = "Test Proj"
        mock_session.get.return_value = mock_project

        mock_spec_1 = MagicMock(id=uuid.UUID(spec_1), description="Desc 1", dependencies=[])
        mock_spec_1.name = "Módulo Auth"

        def mock_execute(stmt):
            res = MagicMock()
            res.all.return_value = [
                ("requirements", spec_1, "# Requisitos Modulo 1"),
            ]
            res.scalars.return_value.all.return_value = [mock_spec_1]
            return res

        mock_session.execute.side_effect = mock_execute

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="00000000-0000-0000-0000-000000000099",
            source_doc_key="overview",
            source_spec_id=spec_1,
        )

        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0]["doc_key"], "requirements")
        self.assertEqual(artifacts[0]["spec_id"], spec_1)
        self.assertEqual(artifacts[0]["name"], "Requerimientos: Módulo Auth")

    @patch("app.modules.agents.propagation.downstream_fetcher.get_sync_session")
    def test_fetch_requirements_downstream(self, mock_get_sync_session):
        """Test that source_doc_key='requirements' fetches downstream dependent specs in the DAG."""
        spec_1 = "00000000-0000-0000-0000-000000000001"
        spec_2 = "00000000-0000-0000-0000-000000000002"
        mock_session = MagicMock()
        mock_get_sync_session.return_value.__enter__.return_value = mock_session

        mock_project = MagicMock()
        mock_project.name = "Test Proj"
        mock_session.get.return_value = mock_project

        mock_spec_1 = MagicMock(id=uuid.UUID(spec_1), description="Desc 1", dependencies=[])
        mock_spec_1.name = "Módulo Auth"

        mock_dep = MagicMock(id=uuid.UUID(spec_1))
        mock_spec_2 = MagicMock(id=uuid.UUID(spec_2), description="Desc 2", dependencies=[mock_dep])
        mock_spec_2.name = "Módulo Pagos"

        def mock_execute(stmt):
            res = MagicMock()
            res.all.return_value = [
                ("requirements", spec_2, "# Requisitos: Módulo Pagos"),
            ]
            res.scalars.return_value.all.return_value = [mock_spec_1, mock_spec_2]
            return res

        mock_session.execute.side_effect = mock_execute

        artifacts = fetch_downstream_generated_artifacts(
            access_token="fake_token",
            project_id="00000000-0000-0000-0000-000000000099",
            source_doc_key="requirements",
            source_spec_id=spec_1,
        )

        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0]["doc_key"], "requirements")
        self.assertEqual(artifacts[0]["spec_id"], spec_2)
        self.assertEqual(artifacts[0]["name"], "Requisitos: Módulo Pagos")
        self.assertEqual(artifacts[0]["content"], "# Requisitos: Módulo Pagos")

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

        async def _mock_astream(_messages, **kwargs):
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
        self.assertEqual(len(events) > 0, True)
        complete_event = next(e for e in events if e["event"] == "complete")
        self.assertTrue(complete_event["data"]["has_proposal"])
        self.assertEqual(len(complete_event["data"]["downstream_impacts"]), 1)
        self.assertEqual(complete_event["data"]["downstream_impacts"][0]["doc_key"], "roadmap")

    @patch("app.modules.agents.propagation.parallel_propagation.fetch_downstream_generated_artifacts")
    def test_no_change_proposal_skips_cascade_and_unchanged_specs_cuts_off_subphases(self, mock_fetch):
        from app.modules.agents.propagation.parallel_propagation import propagate_cascade
        from app.modules.agents.propagation.schemas import DownstreamImpact

        # 1. Identical source content immediately returns [] without fetching
        impacts = asyncio.run(
            propagate_cascade(
                model=MagicMock(),
                access_token="tok",
                project_id="00000000-0000-0000-0000-000000000099",
                source_doc_key="brief",
                source_spec_id=None,
                source_original_content="# Brief\nIgual",
                source_proposed_content="  # Brief\nIgual  ",
                change_summary="Nada",
            )
        )
        self.assertEqual(impacts, [])
        mock_fetch.assert_not_called()

        # 2. When specs impact is sin_cambio, subphase overview cascade is NOT invoked
        mock_fetch.return_value = [
            {
                "doc_key": "specs",
                "spec_id": None,
                "spec_name": None,
                "name": "Especificaciones de Módulos",
                "content": "### 1. Auth\n- **Descripción:** Auth\n- **Dependencias:** Ninguna",
            }
        ]
        with patch(
            "app.modules.agents.propagation.parallel_propagation.analyze_downstream_impact",
            return_value=DownstreamImpact(
                doc_key="specs",
                spec_id=None,
                spec_name=None,
                name="Especificaciones de Módulos",
                impact_level="sin_cambio",
                reasoning="No impacta specs",
                proposed_summary="Sin cambios",
                changes=[],
                original_content="### 1. Auth\n- **Descripción:** Auth\n- **Dependencias:** Ninguna",
                proposed_content="### 1. Auth\n- **Descripción:** Auth\n- **Dependencias:** Ninguna",
            ),
        ) as mock_analyze:
            impacts = asyncio.run(
                propagate_cascade(
                    model=MagicMock(),
                    access_token="tok",
                    project_id="00000000-0000-0000-0000-000000000099",
                    source_doc_key="roadmap",
                    source_spec_id=None,
                    source_original_content="# Roadmap\nA",
                    source_proposed_content="# Roadmap\nB",
                    change_summary="Cambio roadmap menor",
                )
            )
        self.assertEqual(len(impacts), 1)
        mock_analyze.assert_called_once()
        mock_fetch.assert_called_once()

    def test_analyze_downstream_impact_ignores_thinking_blocks(self):
        from langchain_core.messages import AIMessage

        from app.modules.agents.propagation.downstream_analyzer import analyze_downstream_impact

        fake_model = MagicMock()
        fake_model.invoke.return_value = AIMessage(
            content=[
                {"type": "thinking", "thinking": '{"impact_level": "cambio_mayor"}'},
                {
                    "type": "text",
                    "text": '{"impact_level": "sin_cambio", "reasoning": "Ok", "proposed_summary": "Sin cambios", "changes": [], "proposed_content": ""}',
                },
            ]
        )
        res = analyze_downstream_impact(
            model=fake_model,
            source_original_content="# A",
            source_proposed_content="# B",
            proposed_change_summary="Ajuste",
            downstream_artifact={
                "doc_key": "roadmap",
                "spec_id": None,
                "spec_name": None,
                "name": "Roadmap",
                "content": "# Roadmap",
            },
            source_doc_key="discovery",
        )
        self.assertEqual(res.impact_level, "sin_cambio")


if __name__ == "__main__":
    unittest.main()
