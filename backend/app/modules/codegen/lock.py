"""Guard central de integridad durante la generación de código.

Reglas (solo mientras hay un run ACTIVO de codegen en el proyecto; sin lock permanente):
  - BLOQUEADAS: escrituras de docs globales del proyecto (brief/roadmap/steering/...),
    la tabla de specs (sync/creación), los docs de la spec en curso y de sus upstreams,
    y los docs de specs YA implementadas (su código existe y asume docs estables).
  - PERMITIDAS: crear y editar docs de specs NO implementadas que no sean la spec en
    curso ni sus upstreams (el run ya snapshoteó su workspace al iniciar: no le afecta).

También define el orden de generación: solo se puede generar la PRIMERA spec no
implementada por `position` (y el scaffold solo si no hay specs implementadas).

Este módulo es lógica pura + lecturas de BD; NO importa CodegenService (el estado de
runs activos lo pasa el caller) para evitar ciclos de importación.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.session import get_sync_session
from app.db.supabase import get_supabase_user_client
from app.modules.projects.models import Document, Spec

logger = logging.getLogger(__name__)


class LockedError(Exception):
    """Error tipado de integridad: code es estable; message es legible para el usuario."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class CodegenLock:
    def __init__(self, access_token: str, project_id: str) -> None:
        self.access_token = access_token
        self.project_id = project_id
        self._specs: list[dict[str, Any]] | None = None
        self._implemented: set[str] | None = None

    # ── Lecturas (perezosas, cache en instancia) ──────────────────────────

    def specs(self) -> list[dict[str, Any]]:
        if self._specs is None:
            try:
                p_uuid = uuid.UUID(self.project_id)
                with get_sync_session() as session:
                    stmt = select(Spec).where(Spec.project_id == p_uuid).order_by(Spec.position)
                    spec_rows = list(session.execute(stmt).scalars().all())
                    self._specs = [
                        {
                            "id": str(s.id),
                            "name": s.name,
                            "position": s.position,
                            "dependencies": [str(d.id) for d in (s.dependencies or [])],
                        }
                        for s in spec_rows
                    ]
            except (SQLAlchemyError, ValueError) as exc:
                logger.warning("CodegenLock.specs: ORM fetch failed, falling back to PostgREST: %s", exc)
                client = get_supabase_user_client(self.access_token)
                self._specs = (
                    client.table("specs")
                    .select("id,name,position,dependencies")
                    .eq("project_id", self.project_id)
                    .order("position")
                    .execute()
                ).data or []
        return self._specs

    def implemented(self) -> set[str]:
        if self._implemented is None:
            try:
                p_uuid = uuid.UUID(self.project_id)
                with get_sync_session() as session:
                    stmt = select(Document.spec_id).where(
                        Document.project_id == p_uuid,
                        Document.doc_key == "code",
                        Document.generated.is_(True),
                    )
                    rows = session.execute(stmt).scalars().all()
                    self._implemented = {str(r) for r in rows if r}
            except (SQLAlchemyError, ValueError) as exc:
                logger.warning("CodegenLock.implemented: ORM fetch failed, falling back to PostgREST: %s", exc)
                client = get_supabase_user_client(self.access_token)
                rows = (
                    client.table("documents")
                    .select("spec_id")
                    .eq("project_id", self.project_id)
                    .eq("doc_key", "code")
                    .eq("generated", True)
                    .execute()
                ).data or []
                self._implemented = {r["spec_id"] for r in rows if r.get("spec_id")}
        return self._implemented

    def upstreams_of(self, spec_id: str) -> set[str]:
        deps = next((s.get("dependencies") or [] for s in self.specs() if s.get("id") == spec_id), [])
        return {d for d in deps if isinstance(d, str)}

    def first_pending_spec(self) -> dict[str, Any] | None:
        implemented = self.implemented()
        return next((s for s in self.specs() if s.get("id") not in implemented), None)

    # ── Orden estricto spec-por-spec ──────────────────────────────────────

    def assert_phase_order(self, spec_id: str | None) -> None:
        """Con CODEGEN_STRICT_SPEC_ORDER=true (default), las fases de una spec solo pueden
        generarse/editarse cuando TODAS las specs anteriores (por position) están terminadas
        (doc_key=code generado). Trabajo spec-por-spec: primero la 1, luego la 2, etc."""
        if not settings.codegen_strict_spec_order or not spec_id:
            return
        implemented = self.implemented()
        specs = self.specs()
        idx = next((i for i, s in enumerate(specs) if s.get("id") == spec_id), None)
        if idx is None:
            return
        for s in specs[:idx]:
            if s.get("id") not in implemented:
                raise LockedError(
                    "spec_out_of_order",
                    f"Termina primero todas las fases de la spec '{s.get('name', 'pendiente')}' "
                    "(las specs se trabajan en orden).",
                )

    # ── Guarda de acceso completo al proyecto (blocking mode) ───────────

    def assert_project_accessible(self, active_run: Any) -> None:
        """Si CODEGEN_LOCK_MODE=blocking y hay un run de codegen activo en el proyecto,
        bloquea cualquier lectura o escritura de sus documentos y specs."""
        if settings.codegen_lock_mode == "blocking" and active_run is not None:
            raise LockedError(
                "project_blocked_generating",
                "El proyecto se encuentra generando código. El acceso está bloqueado hasta que finalice la generación.",
            )

    # ── Guardas de escritura de docs/specs (runs activos) ─────────────────

    def assert_doc_writable(self, doc_key: str, spec_id: str | None, active_run: Any) -> None:
        """active_run: task del run activo del proyecto (o None). Sin run activo → libre."""
        if settings.codegen_lock_mode == "free" or active_run is None:
            return
        if settings.codegen_lock_mode == "blocking":
            raise LockedError(
                "project_blocked_generating",
                "El proyecto se encuentra generando código. No se pueden modificar documentos hasta que finalice.",
            )
        if spec_id is None:
            raise LockedError(
                "project_locked_generating",
                "El proyecto tiene una generación de código en curso: los documentos globales están en solo lectura.",
            )
        if spec_id in self.implemented():
            raise LockedError(
                "spec_locked_generating",
                "Esta spec ya tiene código generado: no se puede modificar mientras hay una generación en curso.",
            )
        running = getattr(active_run, "spec_id", None)
        if running:
            if spec_id == running:
                raise LockedError(
                    "spec_locked_generating",
                    "La spec en curso de generación está en solo lectura hasta que termine.",
                )
            if spec_id in self.upstreams_of(running):
                raise LockedError(
                    "spec_locked_generating",
                    "Esta spec es dependencia de la que se está generando: está en solo lectura.",
                )
        # Spec no implementada, no en curso y no upstream → permitido (crear/editar).

    def assert_specs_table_writable(self, active_run: Any) -> None:
        """La tabla/lista de specs (sync, creación) se congela durante el run."""
        if settings.codegen_lock_mode == "free":
            return
        if active_run is not None:
            raise LockedError(
                "project_locked_generating",
                "No se puede modificar la lista de specs mientras hay una generación de código en curso.",
            )

    # ── Guarda de inicio de codegen (orden + busy) ────────────────────────

    def assert_codegen_allowed(self, spec_id: str | None, active_other_run: bool) -> None:
        """Exclusión mutua por proyecto + (si CODEGEN_STRICT_SPEC_ORDER) orden estricto."""
        if active_other_run:
            raise LockedError(
                "project_busy",
                "Ya hay una generación de código en curso en este proyecto. Espera a que termine.",
            )
        if not settings.codegen_strict_spec_order:
            return
        implemented = self.implemented()
        if spec_id is None:
            if implemented:
                raise LockedError(
                    "spec_out_of_order",
                    "Ya hay specs generadas: genera la siguiente spec en lugar del scaffold.",
                )
            return
        pending = self.first_pending_spec()
        if pending is None:
            raise LockedError(
                "spec_out_of_order",
                "Todas las specs de este proyecto ya fueron generadas.",
            )
        if spec_id != pending.get("id"):
            raise LockedError(
                "spec_out_of_order",
                f"Genera primero la spec '{pending.get('name', 'pendiente')}' (las specs se generan en orden).",
            )
