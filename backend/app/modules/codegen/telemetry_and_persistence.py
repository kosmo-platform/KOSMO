"""Telemetría de tokens OpenCode, persistencia de artefactos `code`/trazabilidad y limpieza de huérfanos."""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from app.core.config import settings
from app.core.crypto import redact_secrets
from app.core.workspace import project_workspace
from app.db.session import get_sync_session
from app.modules.codegen import static_gates
from app.modules.codegen.models import CodegenSpecSnapshot
from app.modules.codegen.regeneration_changes import spec_document_hash
from app.modules.codegen.schemas import CodegenArtifacts, CodegenError, CodegenTask
from app.modules.codegen.strategies._container_runtime import RuntimeEnvironment
from app.modules.codegen.technical_requirements import (
    DOC_KEY as TECHNICAL_REQUIREMENTS_DOC_KEY,
)
from app.modules.projects.models import Document, Project

logger = logging.getLogger("codegen")


def resolve_step_usage_cost(task: CodegenTask, payload: dict[str, Any]) -> dict[str, float]:
    """Calcula el costo USD de un único `step_finish` (caché + tier por turno + fallback)."""
    step_input_tokens = max(0, int(payload.get("input_tokens") or 0))
    step_output_tokens = max(0, int(payload.get("output_tokens") or 0))
    step_reason = max(0, int(payload.get("reasoning_tokens") or 0))
    step_cache_read = max(0, int(payload.get("cached_input_tokens") or 0))
    step_cache_write = max(0, int(payload.get("cache_creation_tokens") or 0))
    step_reported = max(0.0, float(payload.get("cost") or 0.0))

    total_step_input_tokens = step_input_tokens + step_cache_read + step_cache_write
    if total_step_input_tokens > 0 or step_output_tokens > 0 or step_reason > 0:
        try:
            from app.modules.agents.token_tracking_service import calculate_token_cost

            costs = calculate_token_cost(
                task.provider or "unknown",
                task.model or "unknown",
                total_step_input_tokens,
                step_output_tokens,
                cached_input_tokens=step_cache_read,
                cache_creation_tokens=step_cache_write,
                reasoning_tokens=step_reason,
                allow_miss_refresh=False,
                round_result=False,
            )
            if costs.get("total_cost", 0.0) > 0.0:
                return costs
        except Exception:
            pass

    if step_reported > 0.0:
        input_token_weight = max(1, total_step_input_tokens)
        out_weight = 4 * (step_output_tokens + step_reason)
        if total_step_input_tokens == 0 and out_weight > 0:
            input_cost_usd = 0.0
            output_cost_usd = step_reported
        else:
            input_cost_share = input_token_weight / (input_token_weight + out_weight)
            input_cost_usd = step_reported * input_cost_share
            output_cost_usd = step_reported - input_cost_usd
        return {
            "input_cost": input_cost_usd,
            "output_cost": output_cost_usd,
            "total_cost": input_cost_usd + output_cost_usd,
        }
    return {"input_cost": 0.0, "output_cost": 0.0, "total_cost": 0.0}


def accumulate_usage(task: CodegenTask, payload: dict[str, Any]) -> None:
    """Acumula tokens y costos paso a paso sobre `task`."""
    step_input_tokens = max(0, int(payload.get("input_tokens") or 0))
    step_out = max(0, int(payload.get("output_tokens") or 0))
    step_reason = max(0, int(payload.get("reasoning_tokens") or 0))
    step_cache_read = max(0, int(payload.get("cached_input_tokens") or 0))
    step_cache_write = max(0, int(payload.get("cache_creation_tokens") or 0))
    step_reported = max(0.0, float(payload.get("cost") or 0.0))

    task.input_tokens += step_input_tokens
    task.output_tokens += step_out
    task.reasoning_tokens += step_reason
    task.cached_input_tokens += step_cache_read
    task.cache_creation_tokens += step_cache_write
    task.reported_cost += step_reported

    step_costs = resolve_step_usage_cost(task, payload)
    task.accumulated_input_cost += step_costs["input_cost"]
    task.accumulated_output_cost += step_costs["output_cost"]
    task.accumulated_total_cost += step_costs["total_cost"]
    task._cost_accumulated = True


def record_codegen_usage(task: CodegenTask) -> None:
    """Registra una única vez el consumo total de OpenCode en `token_usage_logs`."""
    if task.usage_recorded:
        return
    task.usage_recorded = True
    if task.publish_only:
        return
    output_tokens = task.output_tokens + task.reasoning_tokens
    total_input_tokens = task.input_tokens + task.cached_input_tokens + task.cache_creation_tokens
    if not any((total_input_tokens, output_tokens)) and task.reported_cost <= 0.0:
        return
    try:
        from app.modules.agents.token_tracking_service import record_token_usage

        if task._cost_accumulated:
            precalculated = {
                "input_cost": round(task.accumulated_input_cost, 6),
                "output_cost": round(task.accumulated_output_cost, 6),
                "total_cost": round(task.accumulated_total_cost, 6),
            }
        else:
            precalculated = resolve_step_usage_cost(
                task,
                {
                    "input_tokens": task.input_tokens,
                    "output_tokens": task.output_tokens,
                    "reasoning_tokens": task.reasoning_tokens,
                    "cached_input_tokens": task.cached_input_tokens,
                    "cache_creation_tokens": task.cache_creation_tokens,
                    "cost": task.reported_cost,
                },
            )
        record_token_usage(
            project_id=task.project_id,
            user_id=task.user_id,
            feature="code_generation",
            stage="Código",
            agent_role="OpenCode",
            provider=task.provider or "unknown",
            model=task.model or "unknown",
            input_tokens=total_input_tokens,
            output_tokens=output_tokens,
            cached_input_tokens=task.cached_input_tokens,
            cache_creation_tokens=task.cache_creation_tokens,
            precalculated_costs=precalculated,
        )
    except Exception:
        logger.exception("No se pudo registrar el consumo de OpenCode para el run %s", task.run_id)


def persist_traceability(
    task: CodegenTask,
    technical_value: dict[str, Any],
    trace: Any,
) -> None:
    """Actualiza el contrato técnico oculto y `.kosmo/specs/<id>/traceability.json`."""
    if not task.spec_id:
        return
    try:
        from app.modules.agents.tools import _save_document

        contract_with_traceability = dict(technical_value)
        contract_with_traceability["traceability"] = trace.as_dict()
        contract_with_traceability["traceability_valid"] = not trace.issues
        serialized_contract_json = json.dumps(contract_with_traceability, ensure_ascii=False, indent=2)
        spec_docs = task.documents.setdefault("specs", {}).setdefault(task.spec_id, {})
        spec_docs[TECHNICAL_REQUIREMENTS_DOC_KEY] = serialized_contract_json
        _save_document(task.project_id, TECHNICAL_REQUIREMENTS_DOC_KEY, serialized_contract_json, task.spec_id)
        hidden = task.workspace_dir / ".kosmo" / "specs" / task.spec_id / "traceability.json"
        hidden.parent.mkdir(parents=True, exist_ok=True)
        hidden.write_text(json.dumps(trace.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        logger.warning(
            "[CodegenService] No se pudo persistir la trazabilidad de spec %s",
            task.spec_id,
            exc_info=True,
        )


def _upsert_spec_snapshot_in_session(
    session: Any,
    *,
    project_uuid: uuid.UUID,
    spec_uuid: uuid.UUID,
    overview_text: str,
    requirements_text: str,
    technical_requirements_json: str,
    tasks_markdown: str,
    commit_sha: str | None,
) -> None:
    """Guarda o actualiza el snapshot compilado de una spec tras una generación exitosa."""
    existing = session.execute(
        select(CodegenSpecSnapshot).where(
            CodegenSpecSnapshot.project_id == project_uuid,
            CodegenSpecSnapshot.spec_id == spec_uuid,
        )
    ).scalar_one_or_none()
    overview_hash = spec_document_hash(overview_text)
    requirements_hash = spec_document_hash(requirements_text)
    now = datetime.now(UTC)
    if existing is None:
        session.add(
            CodegenSpecSnapshot(
                project_id=project_uuid,
                spec_id=spec_uuid,
                overview_hash=overview_hash,
                overview_text=overview_text,
                requirements_hash=requirements_hash,
                requirements_text=requirements_text,
                technical_requirements_json=technical_requirements_json,
                tasks_markdown=tasks_markdown,
                commit_sha=commit_sha,
                compiled_at=now,
                updated_at=now,
            )
        )
    else:
        existing.overview_hash = overview_hash
        existing.overview_text = overview_text
        existing.requirements_hash = requirements_hash
        existing.requirements_text = requirements_text
        existing.technical_requirements_json = technical_requirements_json
        existing.tasks_markdown = tasks_markdown
        existing.commit_sha = commit_sha
        existing.compiled_at = now
        existing.updated_at = now


def persist_compiled_spec_snapshots(
    task: CodegenTask,
    commit_info: dict[str, Any],
) -> None:
    """Persiste los snapshots de todas las specs cubiertas tras una compilación exitosa."""
    if not task.spec_id:
        return
    try:
        project_uuid = uuid.UUID(str(task.project_id))
    except (ValueError, TypeError, AttributeError):
        return
    target_spec_ids: list[str] = []
    seen: set[str] = set()
    for candidate_id in [*(getattr(task, "regeneration_changed_spec_ids", None) or []), task.spec_id]:
        if candidate_id and candidate_id not in seen:
            seen.add(candidate_id)
            target_spec_ids.append(candidate_id)

    commit_sha = commit_info.get("commit_sha")
    with get_sync_session() as session:
        for sid in target_spec_ids:
            try:
                spec_uuid = uuid.UUID(str(sid))
            except (ValueError, TypeError, AttributeError):
                continue
            spec_docs = (task.documents.get("specs") or {}).get(sid, {}) if isinstance(task.documents, dict) else {}
            overview_text = str(spec_docs.get("overview") or "")
            requirements_text = str(spec_docs.get("requirements") or "")
            tech_req_raw = spec_docs.get(TECHNICAL_REQUIREMENTS_DOC_KEY)
            if isinstance(tech_req_raw, (dict, list)):
                tech_req_json = json.dumps(tech_req_raw, ensure_ascii=False, indent=2)
            else:
                tech_req_json = str(tech_req_raw or "")
            tasks_markdown = str(spec_docs.get("tasks") or "")
            _upsert_spec_snapshot_in_session(
                session,
                project_uuid=project_uuid,
                spec_uuid=spec_uuid,
                overview_text=overview_text,
                requirements_text=requirements_text,
                technical_requirements_json=tech_req_json,
                tasks_markdown=tasks_markdown,
                commit_sha=commit_sha,
            )


def save_code_generation_document(
    task: CodegenTask,
    artifacts: CodegenArtifacts,
    commit_info: dict[str, Any],
    status: str,
    generated: bool,
    error: str | None = None,
    duration_minutes: float | None = None,
    warnings: list[str] | None = None,
) -> None:
    """Guarda o actualiza `doc_key='code'` para el proyecto/spec en base de datos.

    En regeneración fallida o en curso (`generated=False`), preserva intacto el registro previo
    `generated=True` (commit_sha, repo_url, status anterior) y registra el fallo en
    `regeneration_status` / `regeneration_error`.
    """
    payload: dict[str, Any] = {
        "status": status,
        "spec_id": task.spec_id,
        "run_id": task.run_id,
        "commit_sha": commit_info.get("commit_sha"),
        "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
        "files_count": len(artifacts.files),
        "summary": artifacts.summary,
        "error": error,
        "duration_minutes": duration_minutes,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if warnings:
        payload["warnings"] = warnings
    serialized_code_payload = json.dumps(payload, ensure_ascii=False)
    try:
        project_uuid = uuid.UUID(str(task.project_id))
        spec_uuid = uuid.UUID(str(task.spec_id)) if task.spec_id else None

        with get_sync_session() as session:
            existing_code_doc_query = select(Document).where(
                Document.project_id == project_uuid,
                Document.doc_key == "code",
            )
            if spec_uuid:
                existing_code_doc_query = existing_code_doc_query.where(Document.spec_id == spec_uuid)
            else:
                existing_code_doc_query = existing_code_doc_query.where(Document.spec_id.is_(None))

            code_document = session.execute(existing_code_doc_query).scalar_one_or_none()
            if code_document:
                if getattr(task, "is_regeneration", False) and not generated and code_document.generated:
                    preserved_payload: dict[str, Any] = {}
                    with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                        loaded = json.loads(code_document.content or "{}")
                        if isinstance(loaded, dict):
                            preserved_payload = loaded
                    preserved_payload["regeneration_status"] = status
                    preserved_payload["regeneration_error"] = error
                    preserved_payload["regeneration_run_id"] = task.run_id
                    preserved_payload["regeneration_updated_at"] = datetime.now(UTC).isoformat()
                    code_document.content = json.dumps(preserved_payload, ensure_ascii=False)
                    code_document.updated_at = datetime.now(UTC)
                else:
                    code_document.content = serialized_code_payload
                    code_document.generated = generated
                    code_document.updated_at = datetime.now(UTC)
            else:
                code_document = Document(
                    project_id=project_uuid,
                    spec_id=spec_uuid,
                    doc_key="code",
                    content=serialized_code_payload,
                    generated=generated,
                )
                session.add(code_document)
        if generated and status in ("completed", "push_failed"):
            persist_compiled_spec_snapshots(task, commit_info)
        logger.info("Artefacto doc_key=code persistido exitosamente via ORM para run %s", task.run_id)
    except Exception as exc:
        logger.error("Error al persistir doc_key=code via ORM para run %s: %s", task.run_id, exc)
        raise


def persist_generation_state_safely(
    task: CodegenTask,
    artifacts: CodegenArtifacts,
    commit_info: dict[str, Any],
    status: str,
    generated: bool,
    error: str | None = None,
    duration_minutes: float | None = None,
    warnings: list[str] | None = None,
) -> None:
    """La persistencia nunca debe tumbar la generación: fallo → warning y seguir."""
    safe_error = redact_secrets(error, task.api_keys.values()) if error else error
    try:
        save_code_generation_document(
            task,
            artifacts,
            commit_info,
            status=status,
            generated=generated,
            error=safe_error,
            duration_minutes=duration_minutes,
            warnings=warnings,
        )
    except Exception:
        logger.warning("No se pudo persistir doc_key=code del run %s", task.run_id, exc_info=True)


def cleanup_orphaned_generation_processes() -> None:
    """Mata procesos huérfanos de reinicios previos del backend y reconcilia BD/Docker."""
    import psutil

    root = Path(settings.generated_code_root).resolve()
    if root.exists():
        for pid_file in root.glob("*/*/.run.pid"):
            try:
                pid = int(static_gates.read_generated_text(pid_file, max_bytes=128).strip())
            except (OSError, ValueError):
                pid_file.unlink(missing_ok=True)
                continue
            try:
                running_process = psutil.Process(pid)
                cmdline = " ".join(running_process.cmdline()).lower()
                cwd = Path(running_process.cwd()).resolve()
                workspace = pid_file.parent.resolve()
                if "opencode" not in cmdline or (cwd != workspace and workspace not in cwd.parents):
                    pid_file.unlink(missing_ok=True)
                    continue
            except psutil.NoSuchProcess:
                pid_file.unlink(missing_ok=True)
                continue
            except Exception:
                pid_file.unlink(missing_ok=True)
                continue
            try:
                children = running_process.children(recursive=True)
                for child in reversed(children):
                    child.kill()
                running_process.kill()
                logger.warning("Limpieza inicio: terminado proceso huérfano %s (pid=%s)", pid_file.parent, pid)
            except Exception:
                logger.warning("Limpieza inicio: no se pudo terminar pid=%s", pid, exc_info=True)
            pid_file.unlink(missing_ok=True)

        # Smoke servers huérfanos (python/uvicorn con el workspace en CommandLine o CWD).
        root_lower = str(root).lower()
        for running_process in psutil.process_iter(attrs=["pid", "name", "cmdline", "cwd"]):
            try:
                name = (running_process.info.get("name") or "").lower()
                command_line = " ".join(running_process.info.get("cmdline") or [])
                cwd_str = str(running_process.info.get("cwd") or "").lower()
            except Exception:
                continue
            if root_lower not in command_line.lower() and root_lower not in cwd_str:
                continue
            if not (name.startswith("python") or name.startswith("uvicorn")):
                continue
            try:
                children = running_process.children(recursive=True)
                for child in reversed(children):
                    child.kill()
                running_process.kill()
                logger.warning("Limpieza inicio: terminado smoke server huérfano (pid=%s)", running_process.info.get("pid"))
            except Exception:
                logger.warning("Limpieza inicio: no se pudo terminar smoke pid=%s", running_process.info.get("pid"), exc_info=True)

    # Reconciliar filas doc_key="code" atascadas en status="running" o regeneration_status="running" tras un reinicio.
    try:
        with get_sync_session() as session:
            code_docs = session.execute(
                select(Document).where(Document.doc_key == "code")
            ).scalars().all()
            for code_document in code_docs:
                if not code_document.content:
                    continue
                try:
                    code_doc_payload = json.loads(code_document.content)
                except (TypeError, ValueError):
                    continue
                if not isinstance(code_doc_payload, dict):
                    continue
                changed = False
                if not code_document.generated and code_doc_payload.get("status") == "running":
                    code_doc_payload["status"] = "error"
                    code_doc_payload["error"] = "Generación interrumpida por reinicio del servidor."
                    changed = True
                if code_document.generated and code_doc_payload.get("regeneration_status") == "running":
                    code_doc_payload["regeneration_status"] = "error"
                    code_doc_payload["regeneration_error"] = "Regeneración interrumpida por reinicio del servidor."
                    changed = True
                if changed:
                    code_document.content = json.dumps(code_doc_payload, ensure_ascii=False)
                    code_document.updated_at = datetime.now(UTC)
    except Exception:
        logger.debug("Limpieza inicio: no se pudieron reconciliar filas 'running' en BD", exc_info=True)

    try:
        client = RuntimeEnvironment.get_docker_client()
        for container in client.containers.list(all=True, filters={"label": "kosmo_managed=true"}):
            with contextlib.suppress(Exception):
                container.remove(force=True)
                logger.warning("Limpieza inicio: eliminado contenedor huérfano %s", container.id[:12])
        for managed_network in client.networks.list(filters={"label": "kosmo_managed=true"}):
            with contextlib.suppress(Exception):
                managed_network.remove()
                logger.warning("Limpieza inicio: eliminada red huérfana %s", getattr(managed_network, "name", managed_network.id[:12]))
    except Exception:
        logger.debug("Limpieza inicio: Docker no disponible para reconciliar contenedores", exc_info=True)


def find_persisted_spec_id_for_generation(user_id: str, project_id: str, run_id: str) -> str | None:
    """Busca el `spec_id` asociado a un `run_id` persistido en BD si expiró en RAM."""
    try:
        project_uuid = uuid.UUID(str(project_id).strip())
        user_uuid = uuid.UUID(str(user_id).strip())
    except (ValueError, TypeError, AttributeError):
        return None
    with get_sync_session() as session:
        project = session.get(Project, project_uuid)
        if not project or project.owner_id != user_uuid:
            return None
        persisted_code_doc_rows = session.execute(
            select(Document.spec_id, Document.content).where(
                Document.project_id == project_uuid,
                Document.doc_key == "code",
                Document.spec_id.is_not(None),
            )
        ).all()
    for row_spec_uuid, raw_document_json in persisted_code_doc_rows:
        with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
            if str(json.loads(raw_document_json or "{}").get("run_id") or "") == str(run_id):
                return str(row_spec_uuid)
    return None


def reset_project_code(
    user_id: str,
    project_id: str,
    spec_id: str | None = None,
    *,
    get_active_generation: Callable[[str], CodegenTask | None] | None = None,
    _ignore_active_run_id: str | None = None,
) -> dict[str, Any]:
    """Elimina el registro de fases generadas en BD y purga el workspace local."""
    try:
        project_uuid = uuid.UUID(str(project_id).strip())
        user_uuid = uuid.UUID(str(user_id).strip())
        spec_uuid = uuid.UUID(str(spec_id).strip()) if spec_id else None
    except (ValueError, TypeError, AttributeError):
        raise CodegenError("project_not_found", "Proyecto no encontrado", 404) from None
    project_id = str(project_uuid)
    user_id = str(user_uuid)
    active = get_active_generation(project_id) if get_active_generation is not None else None
    if active and active.run_id != _ignore_active_run_id:
        raise CodegenError("project_busy", "Hay una generación de código en curso en este proyecto", 409)
    docs_to_delete = [TECHNICAL_REQUIREMENTS_DOC_KEY, "code"]

    with get_sync_session() as session:
        project = session.get(Project, project_uuid)
        if not project or project.owner_id != user_uuid:
            raise CodegenError("project_not_found", "Proyecto no encontrado", 404)

        delete_docs_stmt = delete(Document).where(
            Document.project_id == project_uuid,
            Document.doc_key.in_(docs_to_delete),
        )
        if spec_uuid:
            delete_docs_stmt = delete_docs_stmt.where(Document.spec_id == spec_uuid)
        session.execute(delete_docs_stmt)
        delete_snapshots_stmt = delete(CodegenSpecSnapshot).where(
            CodegenSpecSnapshot.project_id == project_uuid,
        )
        if spec_uuid:
            delete_snapshots_stmt = delete_snapshots_stmt.where(
                CodegenSpecSnapshot.spec_id == spec_uuid
            )
        session.execute(delete_snapshots_stmt)
        session.commit()
        remaining_code = session.scalars(
            select(Document.id).where(
                Document.project_id == project_uuid,
                Document.doc_key == "code",
                Document.generated.is_(True),
            )
        ).first()

    if spec_uuid is None or remaining_code is None:
        workspace_dir = project_workspace(user_id, project_id)
        if workspace_dir.exists():
            shutil.rmtree(workspace_dir, ignore_errors=True)

    logger.info(
        "Reset de codegen completado para user=%s project=%s spec=%s",
        user_id,
        project_id,
        spec_id,
    )
    return {"status": "ok", "message": f"Estado de generación ({', '.join(docs_to_delete)}) y workspace reiniciados exitosamente"}
