import unittest
from unittest.mock import MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage

from app.modules.agents.common.execution_context import PhaseExecutionContext
from app.modules.agents.common.phase_graph import (
    RubricCriterion,
    RubricReviewResult,
    execute_phase_creator_reviewer_graph,
)


class TestPhaseGraph(unittest.TestCase):
    def setUp(self):
        self.context = PhaseExecutionContext(
            project_id="test-proj-123",
            user_id="test-user-456",
            access_token="mock-token",
            api_key="mock-key",
            provider="openai",
            model_name="gpt-4o",
            reviewer_provider="openai",
            reviewer_model="gpt-4o-mini",
            reviewer_api_key="mock-key",
            reviewer_rubric="Rúbrica de prueba",
            max_iterations=3,
        )

    @patch("app.modules.agents.common.phase_graph.get_chat_model")
    def test_early_exit_satisfied_on_first_iteration(self, mock_get_model):
        """Si el revisor aprueba en la iteración 1, debe salir inmediatamente (early exit)."""
        creator_mock = MagicMock()
        creator_mock.invoke.return_value = AIMessage(
            content="# Título de prueba\n\nContenido de especificación válido y suficiente con más de cincuenta caracteres."
        )

        reviewer_mock = MagicMock()
        structured_mock = MagicMock()
        structured_mock.invoke.return_value = RubricReviewResult(
            status="satisfied",
            score=95,
            explanation="La especificación cumple con todos los criterios.",
            criteria=[RubricCriterion(name="Estructura general", passed=True)],
            feedback="",
        )
        reviewer_mock.with_structured_output.return_value = structured_mock
        mock_get_model.side_effect = [creator_mock, reviewer_mock]

        eval_events = []
        status_events = []

        context = PhaseExecutionContext(
            project_id=self.context.project_id,
            user_id=self.context.user_id,
            access_token=self.context.access_token,
            api_key=self.context.api_key,
            provider=self.context.provider,
            model_name=self.context.model_name,
            evaluation_listener=lambda ev: eval_events.append(ev),
            status_listener=lambda st: status_events.append(st),
            max_iterations=3,
        )

        res = execute_phase_creator_reviewer_graph(
            context=context,
            stage="discovery",
            base_messages=[HumanMessage(content="Idea de app")],
            creator_prompt="Prompt creador",
            reviewer_rubric="Rúbrica revisor",
        )

        self.assertEqual(res["status"], "satisfied")
        self.assertEqual(len(eval_events), 1)
        self.assertEqual(eval_events[0]["result"], "satisfied")
        self.assertEqual(creator_mock.invoke.call_count, 1)

    @patch("app.modules.agents.common.phase_graph.get_chat_model")
    def test_two_iterations_with_feedback(self, mock_get_model):
        """Si la iteración 1 falla, debe ejecutar la iteración 2 con feedback y salir al aprobar."""
        creator_mock = MagicMock()
        creator_mock.invoke.side_effect = [
            AIMessage(content="Borrador 1 incompleto pero largo suficiente para pasar guardia de cincuenta caracteres"),
            AIMessage(content="Borrador 2 ya corregido con todas las secciones completas y verificadas con longitud suficiente"),
        ]

        reviewer_mock = MagicMock()
        structured_mock = MagicMock()
        structured_mock.invoke.side_effect = [
            RubricReviewResult(
                status="needs_revision",
                score=60,
                explanation="Falta la sección de objetivos",
                criteria=[RubricCriterion(name="Objetivos", passed=False, gap="Falta sección")],
                feedback="Por favor añade la sección de objetivos.",
            ),
            RubricReviewResult(
                status="satisfied",
                score=100,
                explanation="Objetivos incluidos correctamente",
                criteria=[RubricCriterion(name="Objetivos", passed=True)],
                feedback="",
            ),
        ]
        reviewer_mock.with_structured_output.return_value = structured_mock
        mock_get_model.side_effect = [creator_mock, reviewer_mock]

        eval_events = []
        context = PhaseExecutionContext(
            project_id=self.context.project_id,
            user_id=self.context.user_id,
            access_token=self.context.access_token,
            api_key=self.context.api_key,
            provider=self.context.provider,
            model_name=self.context.model_name,
            evaluation_listener=lambda ev: eval_events.append(ev),
            max_iterations=3,
        )

        res = execute_phase_creator_reviewer_graph(
            context=context,
            stage="requirements",
            base_messages=[HumanMessage(content="Requisitos")],
        )

        self.assertEqual(res["status"], "satisfied")
        self.assertEqual(creator_mock.invoke.call_count, 2)
        self.assertEqual(len(eval_events), 2)
        self.assertEqual(eval_events[0]["result"], "needs_revision")
        self.assertEqual(eval_events[1]["result"], "satisfied")

    @patch("app.modules.agents.common.phase_graph.get_chat_model")
    def test_max_iterations_hard_limit(self, mock_get_model):
        """Si el revisor nunca está satisfecho, debe cortar obligatoriamente en max_iterations."""
        creator_mock = MagicMock()
        creator_mock.invoke.return_value = AIMessage(
            content="Borrador repetido con longitud suficiente para el test con más de cincuenta caracteres garantizados."
        )

        reviewer_mock = MagicMock()
        structured_mock = MagicMock()
        structured_mock.invoke.return_value = RubricReviewResult(
            status="needs_revision",
            score=50,
            explanation="Aún no pasa",
            criteria=[RubricCriterion(name="Criterio", passed=False, gap="Falta detalle")],
            feedback="Sigue faltando detalle.",
        )
        reviewer_mock.with_structured_output.return_value = structured_mock
        mock_get_model.side_effect = [creator_mock, reviewer_mock]

        context = PhaseExecutionContext(
            project_id=self.context.project_id,
            user_id=self.context.user_id,
            access_token=self.context.access_token,
            api_key=self.context.api_key,
            provider=self.context.provider,
            model_name=self.context.model_name,
            max_iterations=3,
        )

        res = execute_phase_creator_reviewer_graph(
            context=context,
            stage="overview",
            base_messages=[HumanMessage(content="Overview")],
        )

        self.assertEqual(creator_mock.invoke.call_count, 3)
        self.assertEqual(res["status"], "needs_revision")

    @patch("app.modules.agents.common.phase_graph.get_chat_model")
    def test_draft_truncation_triggers_extender_and_satisfies_reviewer(self, mock_get_model):
        """Si el creador sufre truncamiento por longitud, debe extenderse con draft_extender y auditarse."""
        chunk1 = AIMessage(
            content="# Especificacion Extensa\n\n## Seccion 1: Introduccion\nContenido detallado parte uno que se corta inesperadamente",
            response_metadata={"finish_reason": "length"},
        )
        chunk2 = AIMessage(
            content="y continua armonicamente con la seccion dos completa y verificada con mas de cincuenta caracteres.",
            response_metadata={"finish_reason": "stop"},
        )

        creator_mock = MagicMock()
        creator_mock.invoke.side_effect = [chunk1, chunk2]

        reviewer_mock = MagicMock()
        structured_mock = MagicMock()
        structured_mock.invoke.return_value = RubricReviewResult(
            status="satisfied",
            score=98,
            explanation="Documento extendido y completo sin truncamiento.",
            criteria=[RubricCriterion(name="Completitud", passed=True)],
            feedback="",
        )
        reviewer_mock.with_structured_output.return_value = structured_mock
        mock_get_model.side_effect = [creator_mock, reviewer_mock]

        context = PhaseExecutionContext(
            project_id=self.context.project_id,
            user_id=self.context.user_id,
            access_token=self.context.access_token,
            api_key=self.context.api_key,
            provider="anthropic",
            model_name="claude-3-5-sonnet-20241022",
            max_iterations=3,
        )

        res = execute_phase_creator_reviewer_graph(
            context=context,
            stage="requirements",
            base_messages=[HumanMessage(content="Requisitos grandes")],
        )

        self.assertEqual(res["status"], "satisfied")
        self.assertEqual(creator_mock.invoke.call_count, 2)
        self.assertIn("Seccion 1: Introduccion", res["content"])
        self.assertIn("continua armonicamente", res["content"])

    @patch("app.modules.agents.common.phase_graph.get_chat_model")
    def test_maximum_continuation_attempts_prevents_infinite_loop(self, mock_get_model):
        """Si el modelo continua devolviendo length indefinidamente, debe cortar al alcanzar max_continuations."""
        truncated_chunk = AIMessage(
            content="Contenido parcial recurrente con mas de cincuenta caracteres para pasar la aduana de longitud minima.",
            response_metadata={"finish_reason": "length"},
        )

        creator_mock = MagicMock()
        creator_mock.invoke.return_value = truncated_chunk

        reviewer_mock = MagicMock()
        structured_mock = MagicMock()
        structured_mock.invoke.return_value = RubricReviewResult(
            status="satisfied",
            score=90,
            explanation="Aprobado con advertencias.",
            criteria=[RubricCriterion(name="Criterio", passed=True)],
            feedback="",
        )
        reviewer_mock.with_structured_output.return_value = structured_mock
        mock_get_model.side_effect = [creator_mock, reviewer_mock]

        context = PhaseExecutionContext(
            project_id=self.context.project_id,
            user_id=self.context.user_id,
            access_token=self.context.access_token,
            api_key=self.context.api_key,
            provider="openai",
            model_name="gpt-4o",
            max_iterations=1,
        )

        res = execute_phase_creator_reviewer_graph(
            context=context,
            stage="overview",
            base_messages=[HumanMessage(content="Overview")],
        )

        self.assertEqual(res["status"], "satisfied")
        # 1 invocacion inicial + 4 continuaciones = 5 invocaciones maximas
        self.assertEqual(creator_mock.invoke.call_count, 5)

    @patch("app.modules.agents.common.phase_graph.get_chat_model")
    def test_phase_graph_uses_default_rubric_and_restricts_scope_when_rubric_omitted(self, mock_get_model):
        """Sin rubric explícito, el revisor DEBE recibir DEFAULT_RUBRICS[stage] y no inventar requisitos de otras fases."""
        from app.modules.agents.config_service import DEFAULT_RUBRICS

        for stage in ("discovery", "roadmap", "overview", "requirements", "tasks"):
            creator_mock = MagicMock()
            creator_mock.invoke.return_value = AIMessage(
                content="# Documento Válido\n\nContenido suficiente de prueba para superar la longitud mínima requerida."
            )
            captured_review_msgs = []
            reviewer_mock = MagicMock()
            structured_mock = MagicMock()

            def _capture_review(msgs, _out=captured_review_msgs, **_kwargs):
                _out.append(msgs)
                return RubricReviewResult(
                    status="satisfied",
                    score=95,
                    explanation="Aprobado contra rúbrica oficial.",
                    criteria=[RubricCriterion(name="Rúbrica oficial", passed=True)],
                    feedback="",
                )

            structured_mock.invoke.side_effect = _capture_review
            reviewer_mock.with_structured_output.return_value = structured_mock
            mock_get_model.side_effect = [creator_mock, reviewer_mock]

            context = PhaseExecutionContext(
                project_id=self.context.project_id,
                user_id=self.context.user_id,
                access_token=self.context.access_token,
                api_key=self.context.api_key,
                provider="openai",
                model_name="gpt-4o",
                reviewer_rubric=None,
                max_iterations=2,
            )
            res = execute_phase_creator_reviewer_graph(
                context=context,
                stage=stage,
                base_messages=[HumanMessage(content="Contexto de prueba")],
            )
            self.assertEqual(res["status"], "satisfied")
            review_sys = captured_review_msgs[-1][0].content
            self.assertIn(DEFAULT_RUBRICS[stage].strip(), review_sys)
            self.assertNotIn("mejores prácticas de ingeniería de software", review_sys)
            self.assertIn("PROHIBIDO exigir secciones adicionales", review_sys)

    def test_discovery_prompts_rubric_and_canonical_rules_aligned(self):
        from pathlib import Path

        from app.modules.agents.prompts.discovery_prompts import build_discovery_prompt_messages
        from app.modules.agents.prompts.templates import DISCOVERY_RUBRIC
        from app.modules.quality_gates.utils import CANONICAL_PHASE_RULES

        router_src = (
            Path(__file__).resolve().parent.parent / "app" / "modules" / "agents" / "router.py"
        ).read_text(encoding="utf-8")
        self.assertIn("rev_rubric = DEFAULT_RUBRICS.get(stage_key)", router_src)

        msgs = build_discovery_prompt_messages({"name": "LibrosShare", "description": "Intercambio de libros"})
        human = msgs[-1].content
        self.assertNotIn("10 secciones", human)
        self.assertIn("sin preámbulos ni secciones adicionales", human)
        self.assertNotIn("Métricas de Éxito", DISCOVERY_RUBRIC)
        self.assertIn("nivel estratégico de Discovery Brief", DISCOVERY_RUBRIC)
        self.assertIn("### Supuestos y Dependencias", CANONICAL_PHASE_RULES["brief"]["structure"])


if __name__ == "__main__":
    unittest.main()
