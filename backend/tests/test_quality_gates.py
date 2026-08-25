import unittest
from unittest.mock import MagicMock, patch

from app.modules.quality_gates.schemas import (
    AnalysisFinding,
    AnalysisMetrics,
    AnalysisReportResponse,
    ChecklistItem,
    ChecklistResponse,
    ClarifyOption,
    ClarifyProposedChange,
    ClarifyQuestion,
    ClarifySessionResponse,
)
from app.modules.quality_gates.context_builder import QualityGatesContext


class TestQualityGatesSchemas(unittest.TestCase):
    def test_checklist_schemas(self):
        item = ChecklistItem(
            id="CHK-001",
            dimension="Completeness",
            question="¿Los requisitos definen qué roles pueden realizar la acción?",
            reference="REQ-01",
            scenario_type="primary",
            status="pending",
        )
        self.assertEqual(item.id, "CHK-001")
        self.assertEqual(item.status, "pending")

        resp = ChecklistResponse(
            id="chk-123",
            project_id="proj-123",
            doc_key="requirements",
            items=[item],
            total_items=1,
            satisfied_items=0,
        )
        self.assertEqual(resp.total_items, 1)
        self.assertEqual(resp.satisfied_items, 0)

    def test_clarify_schemas(self):
        opt = ClarifyOption(id="A", label="Opción A", description="Detalle A")
        prop = ClarifyProposedChange(
            doc_key="requirements",
            section="Sección 1",
            original_text="Texto viejo",
            proposed_text="Texto nuevo",
            summary="Añade soporte X",
        )
        q = ClarifyQuestion(
            question_id="CLAR-001",
            question_number=1,
            category="Domain & Data Model",
            question="¿Pregunta 1?",
            why_it_matters="Importa por Y",
            options=[opt],
            recommended_option="A",
            proposed_change=prop,
        )
        sess = ClarifySessionResponse(
            id="sess-123",
            project_id="proj-123",
            doc_key="overview",
            current_question=q,
            history=[],
        )
        self.assertEqual(sess.current_question.question_id, "CLAR-001")
        self.assertEqual(sess.max_questions, 5)

    def test_analyze_schemas(self):
        finding = AnalysisFinding(
            id="COV-001",
            category="coverage",
            severity="high",
            locations=["REQ-01"],
            summary="Sin tarea asociada",
            recommendation="Crear tarea",
        )
        metrics = AnalysisMetrics(
            requirements_count=10,
            tasks_count=12,
            coverage_percentage=90.0,
            high_issues=1,
        )
        rep = AnalysisReportResponse(
            id="rep-123",
            project_id="proj-123",
            doc_key="design",
            findings=[finding],
            metrics=metrics,
        )
        self.assertEqual(len(rep.findings), 1)
        self.assertEqual(rep.metrics.coverage_percentage, 90.0)


class TestQualityGatesContext(unittest.TestCase):
    def test_context_formatting(self):
        ctx = QualityGatesContext(
            project_id="proj-1",
            doc_key="requirements",
            spec_id="spec-1",
            project_name="SkillTrak",
            steering="Frontend: React\nBackend: FastAPI",
            overview="# Overview de Módulo",
            requirements="# Requerimientos de Módulo",
            spec_info={"name": "Gestión de Convenios"},
        )
        formatted = ctx.to_formatted_context(skill_type="checklist")
        self.assertIn("SkillTrak", formatted)
        self.assertIn("Gestión de Convenios", formatted)
        self.assertIn("Requerimientos Funcionales y No Funcionales", formatted)
        self.assertIn("Overview de Módulo", formatted)


if __name__ == "__main__":
    unittest.main()
