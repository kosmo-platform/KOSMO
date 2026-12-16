"""Dynamic analysis and integration verification for all refactored agents modules."""
from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessageChunk

from app.modules.agents.chat.chat_helpers import (
    _load_design_chat_system,
    _load_discovery_chat_system,
    _load_overview_chat_system,
    _load_requirements_chat_system,
    _load_roadmap_chat_system,
    _load_specs_chat_system,
)
from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.llm_errors import normalize_llm_error
from app.modules.agents.prompts.roadmap_prompts import build_roadmap_prompt_messages
from app.modules.agents.runners import design_runner
from app.modules.agents.runners.design_runner import run_design_agent
from app.modules.agents.runners.discovery_runner import run_discovery_agent
from app.modules.agents.runners.roadmap_runner import run_roadmap_agent
from app.modules.agents.runners.specs_runner import run_specs_agent


class TestAgentsDynamicAnalysis(unittest.TestCase):
    """Dynamic execution of all agent runners, chat agents, and streaming pipelines."""

    def test_kit_system_prompts_loaded_from_disk(self):
        """Verify that all prompt loader functions correctly read markdown files from kit folders."""
        loaders = [
            ("discovery", _load_discovery_chat_system),
            ("roadmap", _load_roadmap_chat_system),
            ("specs", _load_specs_chat_system),
            ("overview", _load_overview_chat_system),
            ("requirements", _load_requirements_chat_system),
            ("design", _load_design_chat_system),
        ]
        for name, loader in loaders:
            content = loader()
            self.assertIsInstance(content, str, f"{name} should return string")
            self.assertGreater(len(content.strip()), 50, f"{name} prompt should not be empty")

    @patch("app.modules.agents.runners.discovery_runner.get_chat_model")
    @patch("app.modules.agents.runners.discovery_runner.read_project_info")
    @patch("app.modules.agents.runners.discovery_runner.save_phase_document")
    def test_run_discovery_agent_dynamic(self, mock_save, mock_info, mock_model_fact):
        """Verify run_discovery_agent executes, evaluates, and returns valid payload."""
        mock_info.return_value = MagicMock(name="Pet Care Clinic", description="Veterinaria")
        mock_model = MagicMock()
        mock_model.invoke.return_value = MagicMock(
            content="# Brief del Producto\n\n## Visión General\nClínica veterinaria.\n\n## Objetivos\nAtención médica."
        )
        mock_model_fact.return_value = mock_model

        events = []
        result = run_discovery_agent(
            PhaseExecutionContext(
                project_id="00000000-0000-0000-0000-000000000001",
                user_id="user_test",
                access_token="tok_test",
                api_key="sk-test",
                provider="openai",
                model_name="gpt-4o",
                evaluation_listener=lambda ev: events.append(ev),
                status_listener=lambda ev: events.append(ev),
            )
        )

        self.assertIn("content", result)
        self.assertIn("evaluations", result)
        self.assertTrue(len(events) > 0)
        self.assertIn("Clínica veterinaria", result["content"])

    @patch("app.modules.agents.runners.specs_runner.get_chat_model")
    @patch("app.modules.agents.runners.specs_runner.read_roadmap_document")
    @patch("app.modules.agents.runners.specs_runner.sync_specs_to_db")
    @patch("app.modules.agents.runners.specs_runner.read_specs_list")
    def test_run_specs_agent_returns_both_specs_and_content(
        self, mock_read_specs, mock_sync, mock_road, mock_model_fact
    ):
        """CRITICAL: Verify specs_runner returns both 'specs' and 'content' keys for router & modal parity."""
        mock_road.return_value = "# Roadmap"

        specs_json = json.dumps([
            {"name": "Gestión de Citas", "description": "Reserva de citas", "dependencies": []},
            {"name": "Historial Clínico", "description": "Fichas de mascotas", "dependencies": ["Gestión de Citas"]},
        ])
        mock_model = MagicMock()
        mock_model.invoke.return_value = MagicMock(content=f"```json\n{specs_json}\n```")
        mock_model_fact.return_value = mock_model

        mock_specs = [
            {"id": "spec_1", "name": "Gestión de Citas", "dependencies": []},
            {"id": "spec_2", "name": "Historial Clínico", "dependencies": ["Gestión de Citas"]},
        ]
        mock_sync.return_value = mock_specs
        mock_read_specs.return_value = mock_specs

        result = run_specs_agent(
            PhaseExecutionContext(
                project_id="00000000-0000-0000-0000-000000000001",
                user_id="user_test",
                access_token="tok_test",
                api_key="sk-test",
                provider="openai",
                model_name="gpt-4o",
            )
        )

        self.assertIn("specs", result, "Router SSE requires 'specs' key")
        self.assertIn("content", result, "Backward compatibility requires 'content' key")
        self.assertEqual(len(result["specs"]), 2)
        self.assertEqual(result["specs"][0]["name"], "Gestión de Citas")

    @patch.object(design_runner, "_resolve_model")
    @patch.object(design_runner, "fetch_accumulated_project_context")
    @patch.object(design_runner, "_read_spec_info_from_db")
    @patch.object(design_runner, "_read_document")
    @patch.object(design_runner, "save_design_artifacts")
    def test_run_design_agent_dynamic_file_extraction(
        self, mock_save, mock_read_doc, mock_spec, mock_accum, mock_model_fact
    ):
        """Verify run_design_agent generates and extracts design_files and design_doc."""
        mock_accum.return_value = "# Accumulated context"
        mock_spec.return_value = {"name": "Citas", "description": "Modulo Citas", "dependencies": []}
        mock_read_doc.side_effect = lambda pid, key, sid: {
            "overview": "# Overview",
            "requirements": "# Requisitos EARS",
            "steering": None,
        }.get(key, "")

        tree = "src/\n├── backend/\n│   └── main.py [Nuevo]\n└── frontend/"
        diagram = json.dumps({
            "classes": [{"name": "Cita", "attributes": ["+ id: UUID"], "methods": ["crear()"]}],
            "relationships": [],
        })
        design_llm_output = (
            f"## 1. Árbol de Directorios del Proyecto\n```text\n{tree}\n```\n\n"
            f"## 2. Diagrama de Clases (Apollon)\n```json\n{diagram}\n```"
        )
        mock_model = MagicMock()

        async def astream(*args, **kwargs):
            yield AIMessageChunk(content=design_llm_output)

        mock_model.astream.side_effect = astream
        mock_model_fact.return_value = mock_model

        result = run_design_agent(
            PhaseExecutionContext(
                project_id="00000000-0000-0000-0000-000000000001",
                user_id="user_test",
                access_token="tok_test",
                api_key="sk-test",
                provider="openai",
                model_name="gpt-4o",
                spec_id="00000000-0000-0000-0000-000000000002",
            )
        )

        self.assertIn("content", result)
        self.assertIn("design_files", result)
        self.assertIn("src/", result["design_files"])
        self.assertIn("classes", result["content"])
        mock_save.assert_called_once()

    def test_llm_error_normalization_multi_provider(self):
        """Verify error normalization cleanly transforms 429 quota exhaustion without ugly JSON."""
        # OpenAI 429 quota exhaustion
        openai_raw = (
            "Error code: 429 - {'error': {'message': 'You have no credits remaining. "
            "Add credits to continue using the API at https://platform.openai.com/settings/organization/billing/.', "
            "'type': 'insufficient_quota', 'param': None, 'code': 'credit_balance_exhausted'}}"
        )
        norm_openai = normalize_llm_error(openai_raw, provider="openai")
        self.assertEqual(norm_openai["code"], "insufficient_balance")
        self.assertIn("Saldo", norm_openai["title_es"])
        self.assertIn("https://platform.openai.com", norm_openai["billing_url"])

        # DeepSeek 429 quota exhaustion
        deepseek_raw = (
            'Error code: 429 - {"error": {"message": "Insufficient Balance", "type": "deepseek_error", "code": "insufficient_balance"}}'
        )
        norm_ds = normalize_llm_error(deepseek_raw, provider="deepseek")
        self.assertEqual(norm_ds["code"], "insufficient_balance")
        self.assertIn("https://platform.deepseek.com", norm_ds["billing_url"])

        # Anthropic 401 invalid key
        anthropic_raw = "Error code: 401 - invalid x-api-key provided"
        norm_anthropic = normalize_llm_error(anthropic_raw, provider="anthropic")
        self.assertEqual(norm_anthropic["code"], "invalid_key")
        self.assertIn("inválida", norm_anthropic["title_es"])
        # Should not leak billing_url for non-balance errors
        self.assertIsNone(norm_anthropic["billing_url"])

        # Unknown / technical error should never display billing_url
        technical_err = AttributeError("'str' object has no attribute 'get'")
        norm_unknown = normalize_llm_error(technical_err, provider="anthropic")
        self.assertEqual(norm_unknown["code"], "unknown_error")
        self.assertIsNone(norm_unknown["billing_url"], "billing_url must be None for non-balance errors")

    def test_build_roadmap_prompt_messages_defensive(self):
        """Verify build_roadmap_prompt_messages works with 2 args (str) and 3 args (dict/object)."""
        # 1. Called with brief_content as string (2 args)
        msgs_str = build_roadmap_prompt_messages("# Brief de Veterinaria\nDetalles del proyecto...", None)
        self.assertEqual(len(msgs_str), 2)
        self.assertIn("Veterinaria", msgs_str[1].content)

        # 2. Called with project_info as dict (3 args)
        msgs_dict = build_roadmap_prompt_messages({"name": "Clínica Vet"}, "Brief content...", None)
        self.assertEqual(len(msgs_dict), 2)
        self.assertIn("Clínica Vet", msgs_dict[1].content)

    @patch("app.modules.agents.runners.roadmap_runner.get_chat_model")
    @patch("app.modules.agents.runners.roadmap_runner.read_project_info")
    @patch("app.modules.agents.runners.roadmap_runner.read_brief_document")
    @patch("app.modules.agents.runners.roadmap_runner.save_phase_document")
    def test_run_roadmap_agent_dynamic(self, mock_save, mock_brief, mock_info, mock_model_fact):
        """Verify run_roadmap_agent executes successfully end-to-end without argument mismatch."""
        mock_info.return_value = MagicMock(name="Pet Care Clinic", description="Veterinaria")
        mock_brief.return_value = "# Brief del Producto\n\n## Visión General\nClínica veterinaria."
        mock_model = MagicMock()
        mock_model.invoke.return_value = MagicMock(
            content="# Roadmap: Pet Care Clinic\n\n## 1. Visión\nMonolito modular.\n\n## 2. Módulos (Specs)\n### 1. Citas\n\n## 3. Matriz de Dependencias\n| Módulo | Dependencias |\n| --- | --- |\n| Citas | Ninguna |"
        )
        mock_model_fact.return_value = mock_model

        events = []
        result = run_roadmap_agent(
            PhaseExecutionContext(
                project_id="00000000-0000-0000-0000-000000000001",
                user_id="user_test",
                access_token="tok_test",
                api_key="sk-ant-test",
                provider="anthropic",
                model_name="claude-haiku-4-5",
                status_listener=lambda msg: events.append(msg),
            )
        )

        self.assertIn("content", result)
        self.assertIn("evaluations", result)
        self.assertTrue(len(events) > 0)
        self.assertIn("Roadmap: Pet Care Clinic", result["content"])
        mock_save.assert_called_once()

