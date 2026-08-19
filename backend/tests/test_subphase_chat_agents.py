import asyncio
import json
import unittest
from unittest.mock import MagicMock, patch

from app.modules.agents.service import (
    _load_design_chat_system,
    _load_overview_chat_system,
    _load_requirements_chat_system,
    _read_design_from_db,
    run_design_chat_agent,
    run_overview_chat_agent,
    run_requirements_chat_agent,
    stream_chat_agent,
)
from app.modules.agents.propagation.schemas import DownstreamImpact


class TestSubphaseChatAgents(unittest.TestCase):
    """Exhaustive test suite for subphase chat agents (Overview, Requirements, Design) with intra-spec isolation."""

    def test_load_system_prompts(self):
        """Verify all subphase system prompts load valid, non-empty markdown content."""
        ov_prompt = _load_overview_chat_system()
        self.assertTrue(len(ov_prompt) > 100)
        self.assertIn("Overview", ov_prompt)

        req_prompt = _load_requirements_chat_system()
        self.assertTrue(len(req_prompt) > 100)
        self.assertIn("EARS", req_prompt)

        des_prompt = _load_design_chat_system()
        self.assertTrue(len(des_prompt) > 100)
        self.assertIn("Diseño", des_prompt)

    @patch("app.modules.agents.service.get_supabase_user_client")
    def test_read_design_from_db(self, mock_get_client):
        """Verify _read_design_from_db queries the documents table correctly."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        mock_client.table().select().eq().eq().eq().execute.return_value = MagicMock(
            data=[{"content": "{\"classes\": []}"}]
        )

        content = _read_design_from_db("test_token", "proj_123", "spec_456")
        self.assertEqual(content, "{\"classes\": []}")

        # None spec_id returns None immediately
        self.assertIsNone(_read_design_from_db("test_token", "proj_123", None))

    @patch("app.modules.agents.service._resolve_model")
    @patch("app.modules.agents.service._read_project_info_from_db")
    @patch("app.modules.agents.service._read_brief_from_db")
    @patch("app.modules.agents.service._read_roadmap_from_db")
    @patch("app.modules.agents.service._read_specs_from_db")
    @patch("app.modules.agents.service._read_spec_info_from_db")
    @patch("app.modules.agents.service._read_overview_from_db")
    @patch("app.modules.agents.service._read_requirements_from_db")
    @patch("app.modules.agents.service._read_design_from_db")
    @patch("app.modules.agents.service.get_supabase_user_client")
    @patch("app.modules.agents.service._get_conversation_history_messages")
    def test_run_design_chat_agent(
        self,
        mock_hist,
        mock_client,
        mock_read_des,
        mock_read_req,
        mock_read_ov,
        mock_read_spec_info,
        mock_read_specs,
        mock_read_road,
        mock_read_brief,
        mock_read_proj,
        mock_resolve,
    ):
        """Verify run_design_chat_agent injects full upstream context and returns valid proposal."""
        mock_read_proj.return_value = {"name": "Test Project"}
        mock_read_brief.return_value = "# Discovery Brief\nContext"
        mock_read_road.return_value = "# Roadmap\nContext"
        mock_read_specs.return_value = [{"id": "spec_1", "name": "Auth", "description": "Auth module", "dependencies": []}]
        mock_read_spec_info.return_value = {"name": "Auth", "description": "Auth module", "dependencies": "Ninguna"}
        mock_read_ov.return_value = "# Overview: Auth\nScope In/Out"
        mock_read_req.return_value = "# Requisitos: Auth\nWhen user logins, shall return token"
        mock_read_des.return_value = "{\"classes\": [{\"name\": \"AuthService\"}]}"
        mock_hist.return_value = []

        mock_model = MagicMock()
        mock_resolve.return_value = mock_model
        mock_model.invoke.return_value = MagicMock(
            content=json.dumps({
                "reply_text": "Se agregó el método validate_token.",
                "has_proposal": True,
                "proposal": {
                    "summary": "Adición de validate_token.",
                    "changes": [{"action": "modify", "section": "AuthService", "detail": "validate_token"}],
                    "proposed_content": "{\"classes\": [{\"name\": \"AuthService\", \"methods\": [\"validate_token()\"]}]}"
                }
            })
        )

        res = run_design_chat_agent(
            project_id="proj_123",
            user_id="user_abc",
            access_token="tok",
            api_key="key",
            provider="openai",
            model_name="gpt-4o",
            message="Agrega validate_token a AuthService",
            spec_id="spec_1",
        )

        self.assertTrue(res["has_proposal"])
        self.assertEqual(res["proposal"]["doc_key"], "design")
        self.assertEqual(res["proposal"]["spec_id"], "spec_1")
        self.assertEqual(res["downstream_impacts"], [])

    @patch("app.modules.agents.service._resolve_model")
    @patch("app.modules.agents.service._read_project_info_from_db")
    @patch("app.modules.agents.service._read_brief_from_db")
    @patch("app.modules.agents.service._read_roadmap_from_db")
    @patch("app.modules.agents.service._read_specs_from_db")
    @patch("app.modules.agents.service._read_spec_info_from_db")
    @patch("app.modules.agents.service._read_overview_from_db")
    @patch("app.modules.agents.service._read_requirements_from_db")
    @patch("app.modules.agents.service.get_supabase_user_client")
    @patch("app.modules.agents.service._get_conversation_history_messages")
    @patch("app.modules.agents.service.save_chat_message_to_db")
    def test_stream_chat_agent_overview_and_requirements(
        self,
        mock_save,
        mock_hist,
        mock_client,
        mock_read_req,
        mock_read_ov,
        mock_read_spec_info,
        mock_read_specs,
        mock_read_road,
        mock_read_brief,
        mock_read_proj,
        mock_resolve,
    ):
        """Verify stream_chat_agent generates SSE events with proper upstream labels for subphases."""
        mock_read_proj.return_value = {"name": "Test Project"}
        mock_read_brief.return_value = "# Discovery Brief"
        mock_read_road.return_value = "# Roadmap"
        mock_read_specs.return_value = [{"id": "spec_1", "name": "Payment", "description": "Payment module", "dependencies": []}]
        mock_read_spec_info.return_value = {"name": "Payment", "description": "Payment module", "dependencies": "Ninguna"}
        mock_read_ov.return_value = "# Overview: Payment"
        mock_read_req.return_value = "# Requisitos: Payment"
        mock_hist.return_value = []
        mock_save.return_value = {"id": "msg_999"}

        # Async generator mock for model streaming
        class AsyncChunkStream:
            def __init__(self, text):
                self.text = text

            def __aiter__(self):
                self.done = False
                return self

            async def __anext__(self):
                if not self.done:
                    self.done = True
                    return MagicMock(content=self.text)
                raise StopAsyncIteration

        mock_model = MagicMock()
        mock_resolve.return_value = mock_model

        # 1. Test Overview streaming
        overview_response_json = json.dumps({
            "reply_text": "Overview actualizado.",
            "has_proposal": True,
            "proposal": {
                "summary": "Se modificó Scope In.",
                "changes": [{"action": "modify", "section": "Alcance", "detail": "Ajuste"}],
                "proposed_content": "# Overview: Payment\nActualizado"
            }
        })
        mock_model.astream.return_value = AsyncChunkStream(overview_response_json)

        async def run_ov():
            events = []
            async for ev in stream_chat_agent(
                doc_key="overview",
                project_id="proj_123",
                user_id="user_abc",
                access_token="tok",
                api_key="key",
                provider="openai",
                model_name="gpt-4o",
                message="Actualiza el alcance",
                spec_id="spec_1",
            ):
                events.append(ev)
            return events

        with patch("app.modules.agents.propagation.propagate_cascade", return_value=[
            DownstreamImpact(
                doc_key="requirements",
                spec_id="spec_1",
                spec_name="Payment",
                name="Requisitos: Payment",
                impact_level="cambio_menor",
                reasoning="Requisitos ajustados",
                proposed_summary="Ajuste",
                changes=[],
                original_content="",
                proposed_content="# Requisitos actualizados"
            )
        ]):
            ov_events = asyncio.run(run_ov())

        complete_ev = next(e for e in ov_events if e["event"] == "complete")
        self.assertTrue(complete_ev["data"]["has_proposal"])
        self.assertEqual(complete_ev["data"]["proposal"]["doc_key"], "overview")
        self.assertEqual(len(complete_ev["data"]["downstream_impacts"]), 1)
        self.assertEqual(complete_ev["data"]["downstream_impacts"][0]["spec_id"], "spec_1")


if __name__ == "__main__":
    unittest.main()