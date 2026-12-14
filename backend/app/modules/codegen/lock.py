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

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.session import get_sync_session
from app.modules.codegen.models import CodegenSpecSnapshot
from app.modules.codegen.regeneration_changes import spec_document_hash
from app.modules.codegen.schemas import (
    PendingChangedSpecRef,
    ProjectCodegenEligibilityResponse,
    SpecCodegenEligibility,
)
from app.modules.projects.models import Document, Spec

logger = logging.getLogger(__name__)


class LockedError(Exception):
    """Error tipado de integridad: code es estable; message es legible para el usuario."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def locked_error_to_http_exception(exc: LockedError) -> HTTPException:
    """Mapea ``LockedError`` al código HTTP canónico (423 bloqueo total, 409 conflicto)."""
    status_code = 423 if exc.code == "project_blocked_generating" else 409
    return HTTPException(status_code=status_code, detail=exc.message)


class CodegenLock:
    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        self._specs: list[dict[str, Any]] | None = None
        self._implemented: set[str] | None = None
        self._spec_documents: dict[str, dict[str, str]] | None = None
        self._compiled_snapshots: dict[str, dict[str, str]] | None = None

    # ── Lecturas (perezosas, cache en instancia) ──────────────────────────

    def specs(self) -> list[dict[str, Any]]:
        if self._specs is None:
            try:
                project_uuid = uuid.UUID(self.project_id)
                with get_sync_session() as session:
                    stmt = select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
                    spec_rows = list(session.execute(stmt).scalars().all())
                    self._specs = [
                        {
                            "id": str(spec_row.id),
                            "name": spec_row.name,
                            "position": spec_row.position,
                            "dependencies": [str(dep.id) for dep in (spec_row.dependencies or [])],
                        }
                        for spec_row in spec_rows
                    ]
            except (SQLAlchemyError, ValueError, RuntimeError) as exc:
                logger.warning("CodegenLock.specs: ORM fetch failed: %s", exc)
                self._specs = []
        return self._specs

    def implemented(self) -> set[str]:
        if self._implemented is None:
            try:
                project_uuid = uuid.UUID(self.project_id)
                with get_sync_session() as session:
                    stmt = select(Document.spec_id).where(
                        Document.project_id == project_uuid,
                        Document.doc_key == "code",
                        Document.generated.is_(True),
                    )
                    rows = session.execute(stmt).scalars().all()
                    self._implemented = {str(spec_id_row) for spec_id_row in rows if spec_id_row}
            except (SQLAlchemyError, ValueError, RuntimeError) as exc:
                logger.warning("CodegenLock.implemented: ORM fetch failed: %s", exc)
                self._implemented = set()
        return self._implemented

    def upstreams_of(self, spec_id: str) -> set[str]:
        deps = next((spec_entry.get("dependencies") or [] for spec_entry in self.specs() if spec_entry.get("id") == spec_id), [])
        return {dep_id for dep_id in deps if isinstance(dep_id, str)}

    def first_pending_spec(self) -> dict[str, Any] | None:
        implemented = self.implemented()
        return next((spec_entry for spec_entry in self.specs() if spec_entry.get("id") not in implemented), None)

    def spec_documents_map(self) -> dict[str, dict[str, str]]:
        """Mapa `{spec_id: {'overview': str, 'requirements': str}}` de docs vigentes en BD."""
        if self._spec_documents is None:
            result: dict[str, dict[str, str]] = {}
            try:
                project_uuid = uuid.UUID(self.project_id)
                with get_sync_session() as session:
                    stmt = select(Document.spec_id, Document.doc_key, Document.content).where(
                        Document.project_id == project_uuid,
                        Document.spec_id.is_not(None),
                        Document.doc_key.in_(("overview", "requirements")),
                    )
                    for row_spec_id, doc_key, content in session.execute(stmt).all():
                        if row_spec_id is None:
                            continue
                        bucket = result.setdefault(str(row_spec_id), {})
                        bucket[str(doc_key)] = str(content or "")
            except (SQLAlchemyError, ValueError, RuntimeError) as exc:
                logger.warning("CodegenLock.spec_documents_map: ORM fetch failed: %s", exc)
                result = {}
            self._spec_documents = result
        return self._spec_documents

    def compiled_snapshots_map(self) -> dict[str, dict[str, str]]:
        """Mapa `{spec_id: {...}}` de snapshots de última compilación exitosa."""
        if self._compiled_snapshots is None:
            result: dict[str, dict[str, str]] = {}
            try:
                project_uuid = uuid.UUID(self.project_id)
                with get_sync_session() as session:
                    stmt = select(CodegenSpecSnapshot).where(
                        CodegenSpecSnapshot.project_id == project_uuid
                    )
                    for snap in session.execute(stmt).scalars().all():
                        result[str(snap.spec_id)] = {
                            "overview_hash": str(snap.overview_hash or ""),
                            "overview_text": str(snap.overview_text or ""),
                            "requirements_hash": str(snap.requirements_hash or ""),
                            "requirements_text": str(snap.requirements_text or ""),
                            "technical_requirements_json": str(snap.technical_requirements_json or ""),
                            "tasks_markdown": str(snap.tasks_markdown or ""),
                            "commit_sha": str(snap.commit_sha or ""),
                        }
            except (SQLAlchemyError, ValueError, RuntimeError) as exc:
                logger.warning("CodegenLock.compiled_snapshots_map: ORM fetch failed: %s", exc)
                result = {}
            self._compiled_snapshots = result
        return self._compiled_snapshots

    def evaluate_eligibility(self, active_run: Any = None) -> ProjectCodegenEligibilityResponse:
        """Fuente única de verdad de elegibilidad de generación/regeneración por spec."""
        specs = self.specs()
        implemented = self.implemented()
        docs_by_spec = self.spec_documents_map()
        snapshots_by_spec = self.compiled_snapshots_map()

        frontier_idx: int | None = None
        frontier_spec: dict[str, Any] | None = None
        for idx, spec_entry in enumerate(specs):
            if spec_entry.get("id") in implemented:
                frontier_idx = idx
                frontier_spec = spec_entry

        first_pending = next(
            (spec_entry for spec_entry in specs if spec_entry.get("id") not in implemented),
            None,
        )
        first_pending_id = str(first_pending["id"]) if first_pending and first_pending.get("id") else None
        frontier_id = str(frontier_spec["id"]) if frontier_spec and frontier_spec.get("id") else None
        frontier_name = str(frontier_spec.get("name") or "") if frontier_spec else None

        own_changes_by_spec: dict[str, bool] = {}
        has_snapshot_by_spec: dict[str, bool] = {}
        for spec_entry in specs:
            sid = str(spec_entry.get("id") or "")
            if not sid:
                continue
            snap = snapshots_by_spec.get(sid)
            if snap is None or sid not in implemented:
                own_changes_by_spec[sid] = False
                has_snapshot_by_spec[sid] = snap is not None
                continue
            has_snapshot_by_spec[sid] = True
            curr_docs = docs_by_spec.get(sid, {})
            curr_ov_hash = spec_document_hash(curr_docs.get("overview", ""))
            curr_req_hash = spec_document_hash(curr_docs.get("requirements", ""))
            own_changes_by_spec[sid] = (
                curr_ov_hash != snap["overview_hash"]
                or curr_req_hash != snap["requirements_hash"]
            )

        pending_changed_refs: list[PendingChangedSpecRef] = []
        if frontier_idx is not None:
            for spec_entry in specs[: frontier_idx + 1]:
                sid = str(spec_entry.get("id") or "")
                if sid in implemented and own_changes_by_spec.get(sid, False):
                    pending_changed_refs.append(
                        PendingChangedSpecRef(
                            id=sid,
                            name=str(spec_entry.get("name") or sid),
                        )
                    )
        has_pending_frontier_changes = bool(pending_changed_refs)
        running_spec_id = getattr(active_run, "spec_id", None) if active_run is not None else None
        project_locked = active_run is not None and settings.codegen_lock_mode != "free"

        spec_map: dict[str, SpecCodegenEligibility] = {}
        for spec_entry in specs:
            sid = str(spec_entry.get("id") or "")
            sname = str(spec_entry.get("name") or sid)
            is_impl = sid in implemented
            has_own_changes = own_changes_by_spec.get(sid, False)
            has_snap = has_snapshot_by_spec.get(sid, False)

            if is_impl:
                role = "active_frontier" if sid == frontier_id else "implemented_superseded"
            elif sid == first_pending_id:
                role = "next_pending"
            else:
                role = "locked_future"

            can_generate = False
            can_regenerate = False
            blocked_reason: str | None = None
            blocked_message: str | None = None
            spec_pending_changed: list[PendingChangedSpecRef] = []

            if active_run is not None:
                blocked_reason = "project_busy"
                blocked_message = "Ya hay una generación de código en curso en este proyecto. Espera a que termine."
            elif role == "implemented_superseded":
                blocked_reason = "spec_superseded_by_frontier"
                blocked_message = (
                    f"La regeneración de código ahora pertenece a '{frontier_name or 'la spec frontera'}'. "
                    "Los cambios pendientes aquí se aplicarán al regenerar esa spec."
                )
            elif role == "active_frontier":
                if has_pending_frontier_changes:
                    can_regenerate = True
                    spec_pending_changed = list(pending_changed_refs)
                else:
                    blocked_reason = "no_spec_changes"
                    blocked_message = (
                        "El código está al día con Overview y Requisitos. "
                        "Edita alguno de estos documentos para habilitar la regeneración."
                    )
            elif role == "next_pending":
                if settings.codegen_strict_spec_order and has_pending_frontier_changes:
                    changed_names = ", ".join(item.name for item in pending_changed_refs)
                    blocked_reason = "pending_frontier_regeneration"
                    blocked_message = (
                        f"Hay cambios pendientes sin aplicar en '{changed_names}'. "
                        f"Regenera primero '{frontier_name or 'la spec actual'}' antes de generar '{sname}'."
                    )
                else:
                    can_generate = True
            else:
                if settings.codegen_strict_spec_order:
                    pending_name = str(first_pending.get("name") or "pendiente") if first_pending else "pendiente"
                    blocked_reason = "spec_out_of_order"
                    blocked_message = (
                        f"Genera primero la spec '{pending_name}' (las specs se generan en orden)."
                    )
                else:
                    can_generate = True

            spec_map[sid] = SpecCodegenEligibility(
                spec_id=sid,
                spec_name=sname,
                role=role,  # type: ignore[arg-type]
                is_implemented=is_impl,
                can_generate=can_generate,
                can_regenerate=can_regenerate,
                has_own_doc_changes=has_own_changes,
                has_compiled_snapshot=has_snap,
                pending_changed_specs=spec_pending_changed,
                blocked_reason=blocked_reason,
                blocked_message=blocked_message,
                frontier_spec_id=frontier_id,
                frontier_spec_name=frontier_name,
            )

        return ProjectCodegenEligibilityResponse(
            project_id=self.project_id,
            strict_spec_order=settings.codegen_strict_spec_order,
            lock_mode=settings.codegen_lock_mode,  # type: ignore[arg-type]
            project_locked=project_locked,
            running_spec_id=str(running_spec_id) if running_spec_id else None,
            active_frontier_spec_id=frontier_id,
            active_frontier_spec_name=frontier_name,
            first_pending_spec_id=first_pending_id,
            has_pending_frontier_changes=has_pending_frontier_changes,
            pending_changed_spec_ids=[item.id for item in pending_changed_refs],
            specs=spec_map,
        )

    # ── Orden estricto spec-por-spec ──────────────────────────────────────

    def assert_phase_order(self, spec_id: str | None) -> None:
        """Con CODEGEN_STRICT_SPEC_ORDER=true (default), las fases de una spec solo pueden
        generarse/editarse cuando TODAS las specs anteriores (por position) están terminadas
        (doc_key=code generado). Trabajo spec-por-spec: primero la 1, luego la 2, etc."""
        if not settings.codegen_strict_spec_order or not spec_id:
            return
        implemented = self.implemented()
        specs = self.specs()
        target_index = next((spec_idx for spec_idx, spec_entry in enumerate(specs) if spec_entry.get("id") == spec_id), None)
        if target_index is None:
            return
        for spec_entry in specs[:target_index]:
            if spec_entry.get("id") not in implemented:
                raise LockedError(
                    "spec_out_of_order",
                    f"Termina primero todas las fases de la spec '{spec_entry.get('name', 'pendiente')}' "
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

    def assert_doc_writable(self, spec_id: str | None, active_run: Any) -> None:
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

    def assert_codegen_allowed(
        self,
        spec_id: str | None,
        active_other_run: bool,
        mode: str = "auto",
    ) -> bool:
        """Exclusión mutua por proyecto + reglas SSOT de generación/regeneración.

        Devuelve True si la operación corresponde a regeneración sobre la spec frontera,
        False si corresponde a generación por primera vez.
        """
        if active_other_run:
            raise LockedError(
                "project_busy",
                "Ya hay una generación de código en curso en este proyecto. Espera a que termine.",
            )
        implemented = self.implemented()
        if spec_id is None:
            if mode == "regenerate":
                raise LockedError(
                    "spec_not_implemented",
                    "El scaffold base no admite regeneración incremental por cambios.",
                )
            if settings.codegen_strict_spec_order and implemented:
                raise LockedError(
                    "spec_out_of_order",
                    "Ya hay specs generadas: genera la siguiente spec en lugar del scaffold.",
                )
            return False

        eligibility = self.evaluate_eligibility(active_run=None)
        spec_state = eligibility.specs.get(spec_id)
        if spec_state is None:
            if spec_id in implemented:
                if mode == "generate":
                    raise LockedError(
                        "spec_already_implemented",
                        "Esta spec ya tiene código generado; usa regenerar para aplicar cambios.",
                    )
                return True
            if mode == "regenerate":
                raise LockedError(
                    "spec_not_implemented",
                    "Genera primero el código de esta spec antes de regenerar.",
                )
            if settings.codegen_strict_spec_order:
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
            return False

        if spec_state.is_implemented:
            if mode == "generate":
                raise LockedError(
                    "spec_already_implemented",
                    "Esta spec ya tiene código generado; usa regenerar para aplicar cambios.",
                )
            if not spec_state.can_regenerate:
                raise LockedError(
                    spec_state.blocked_reason or "spec_out_of_order",
                    spec_state.blocked_message
                    or "No es posible regenerar el código de esta especificación en su estado actual.",
                )
            return True

        if mode == "regenerate":
            raise LockedError(
                "spec_not_implemented",
                "Genera primero el código de esta spec antes de regenerar.",
            )
        if not spec_state.can_generate:
            raise LockedError(
                spec_state.blocked_reason or "spec_out_of_order",
                spec_state.blocked_message
                or "No es posible generar el código de esta especificación en su estado actual.",
            )
        return False
