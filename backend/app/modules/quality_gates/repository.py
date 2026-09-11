"""
Repository for the quality_gates module (QualityGateRepository).
Manages checklists, analysis reports and clarification sessions.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.quality_gates.models import AnalysisReport, Checklist, ClarifySession


class QualityGateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── Checklists ────────────────────────────────────────────────────────────
    async def create_checklist(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        items: list[dict[str, Any]],
        spec_id: uuid.UUID | None = None,
        focus: str = "general",
    ) -> Checklist:
        chk = Checklist(
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            focus=focus,
            items=items,
        )
        self.session.add(chk)
        await self.session.flush()
        return chk

    async def get_latest_checklist(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        spec_id: uuid.UUID | None = None,
    ) -> Checklist | None:
        stmt = (
            select(Checklist)
            .where(Checklist.project_id == project_id, Checklist.doc_key == doc_key)
        )
        if spec_id:
            stmt = stmt.where(Checklist.spec_id == spec_id)
        else:
            stmt = stmt.where(Checklist.spec_id.is_(None))

        stmt = stmt.order_by(desc(Checklist.created_at)).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    # ── Analysis Reports ──────────────────────────────────────────────────────
    async def create_analysis_report(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        findings: list[dict[str, Any]],
        metrics: dict[str, Any],
        coverage_map: list[dict[str, Any]],
        spec_id: uuid.UUID | None = None,
    ) -> AnalysisReport:
        report = AnalysisReport(
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            findings=findings,
            metrics=metrics,
            coverage_map=coverage_map,
        )
        self.session.add(report)
        await self.session.flush()
        return report

    async def get_latest_analysis_report(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        spec_id: uuid.UUID | None = None,
    ) -> AnalysisReport | None:
        stmt = (
            select(AnalysisReport)
            .where(AnalysisReport.project_id == project_id, AnalysisReport.doc_key == doc_key)
        )
        if spec_id:
            stmt = stmt.where(AnalysisReport.spec_id == spec_id)
        else:
            stmt = stmt.where(AnalysisReport.spec_id.is_(None))

        stmt = stmt.order_by(desc(AnalysisReport.created_at)).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    # ── Clarification Sessions ────────────────────────────────────────────────
    async def get_active_clarify_session(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        spec_id: uuid.UUID | None = None,
    ) -> ClarifySession | None:
        stmt = select(ClarifySession).where(
            ClarifySession.project_id == project_id,
            ClarifySession.doc_key == doc_key,
            ClarifySession.status == "active",
        )
        if spec_id:
            stmt = stmt.where(ClarifySession.spec_id == spec_id)
        else:
            stmt = stmt.where(ClarifySession.spec_id.is_(None))

        stmt = stmt.order_by(desc(ClarifySession.updated_at)).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_clarify_session(
        self,
        project_id: uuid.UUID,
        doc_key: str,
        spec_id: uuid.UUID | None = None,
        max_questions: int = 5,
        coverage_map: dict[str, Any] | None = None,
    ) -> ClarifySession:
        # Cancel any previous active sessions if any existed
        existing_active = await self.get_active_clarify_session(project_id, doc_key, spec_id)
        if existing_active:
            existing_active.status = "cancelled"
            existing_active.updated_at = datetime.now(UTC)

        session = ClarifySession(
            project_id=project_id,
            spec_id=spec_id,
            doc_key=doc_key,
            status="active",
            questions_asked=0,
            max_questions=max_questions,
            coverage_map=coverage_map or {},
            history=[],
            current_question=None,
        )
        self.session.add(session)
        await self.session.flush()
        return session

    async def update_clarify_session(
        self,
        session_id: uuid.UUID,
        **fields: Any,
    ) -> ClarifySession | None:
        stmt = select(ClarifySession).where(ClarifySession.id == session_id)
        res = await self.session.execute(stmt)
        sess = res.scalar_one_or_none()
        if not sess:
            return None

        for k, v in fields.items():
            if hasattr(sess, k):
                setattr(sess, k, v)

        sess.updated_at = datetime.now(UTC)
        await self.session.flush()
        return sess
