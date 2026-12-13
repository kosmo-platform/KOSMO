import unittest

from app.modules.quality_gates.context_builder import QualityGatesContext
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

    def test_context_resolves_dependency_uuids_to_module_names(self):
        catalog = [
            {"id": "uuid-cat", "name": "Catálogo de Productos", "description": "SKUs y precios", "dependencies": []},
            {"id": "uuid-cli", "name": "Directorio de Clientes", "description": "Clientes", "dependencies": []},
            {
                "id": "uuid-ord",
                "name": "Órdenes y Ventas",
                "description": "Pedidos",
                "dependencies": ["uuid-cat", "uuid-cli", "uuid-cat"],
            },
        ]
        ctx_req = QualityGatesContext(
            project_id="proj-1",
            doc_key="requirements",
            spec_id="uuid-ord",
            project_name="Tienda",
            specs_catalog=catalog,
            spec_info=catalog[2],
            overview="# Overview",
            requirements="# Requisitos",
        )
        formatted = ctx_req.to_formatted_context(skill_type="analyze")
        self.assertIn("**Dependencias:** Catálogo de Productos, Directorio de Clientes", formatted)
        self.assertIn("(Dependencias: Catálogo de Productos, Directorio de Clientes)", formatted)
        self.assertNotIn("uuid-cat", formatted)
        self.assertNotIn("uuid-cli", formatted)

        ctx_specs = QualityGatesContext(
            project_id="proj-1",
            doc_key="specs",
            project_name="Tienda",
            specs_catalog=catalog,
        )
        specs_doc = ctx_specs.target_doc_content
        self.assertIn("- **Dependencias:** Catálogo de Productos, Directorio de Clientes", specs_doc)
        self.assertNotIn("uuid-cat", specs_doc)

    def test_clarify_on_brief_omits_technical_steering_while_other_phases_keep_it(self):
        ctx_brief = QualityGatesContext(
            project_id="proj-1",
            doc_key="brief",
            project_name="LibrosShare",
            project_description="Plataforma de intercambio de libros",
            discovery="# LibrosShare\n## Resumen Ejecutivo\nIntercambio entre lectores.",
            steering="## Tech Stack\nFastAPI + SQLAlchemy + React + SQLite",
        )
        clarify_brief = ctx_brief.to_formatted_context(skill_type="clarify")
        self.assertIn("## 1. INFORMACIÓN DEL PROYECTO", clarify_brief)
        self.assertIn("LibrosShare", clarify_brief)
        self.assertIn("Intercambio entre lectores.", clarify_brief)
        self.assertNotIn("Principios y Reglas Globales (Constitution)", clarify_brief)
        self.assertNotIn("FastAPI + SQLAlchemy", clarify_brief)

        # Analyze on brief and Clarify on requirements MUST still include Steering
        analyze_brief = ctx_brief.to_formatted_context(skill_type="analyze")
        self.assertIn("Principios y Reglas Globales (Constitution)", analyze_brief)
        self.assertIn("FastAPI + SQLAlchemy", analyze_brief)

        ctx_req = QualityGatesContext(
            project_id="proj-1",
            doc_key="requirements",
            project_name="LibrosShare",
            requirements="### Requisito 1",
            steering="## Tech Stack\nFastAPI + SQLAlchemy + React + SQLite",
        )
        clarify_req = ctx_req.to_formatted_context(skill_type="clarify")
        self.assertIn("Principios y Reglas Globales (Constitution)", clarify_req)
        self.assertIn("FastAPI + SQLAlchemy", clarify_req)

    def test_recalculate_analysis_metrics_treats_only_open_and_acknowledged_as_active(self):
        from app.modules.quality_gates.analyze_service import _recalculate_analysis_metrics

        findings = [
            {"id": "F-1", "severity": "critical", "category": "ambiguity", "status": "open"},
            {"id": "F-2", "severity": "high", "category": "inconsistency", "status": "acknowledged"},
            {"id": "F-3", "severity": "medium", "category": "ambiguity", "status": "resolved"},
            {"id": "F-4", "severity": "low", "category": "inconsistency", "status": "wont_fix"},
        ]
        metrics = _recalculate_analysis_metrics(
            findings,
            {"requirements_count": 5, "tasks_count": 8, "coverage_percentage": 80.0, "unmapped_tasks": 1},
        )
        self.assertEqual(metrics.critical_issues, 1)
        self.assertEqual(metrics.high_issues, 1)
        self.assertEqual(metrics.medium_issues, 0)
        self.assertEqual(metrics.low_issues, 0)
        self.assertEqual(metrics.ambiguities, 1)
        self.assertEqual(metrics.inconsistencies, 1)
        self.assertEqual(metrics.coverage_percentage, 80.0)


if __name__ == "__main__":
    unittest.main()
