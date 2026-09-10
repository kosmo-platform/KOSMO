"""CodegenService — orquestador (Façade) del módulo de generación de código.

Responsabilidades (en orden):
  1. build_task: credenciales (ApiKeysService), slot "code" (AgentConfigService) con
      fallback del catálogo único, artefactos (documents/specs) y contexto del proyecto.
  2. preflight: lock → binario opencode → keys LLM → slot code → GitHub (si aplica).
  3. pipeline (background task): cola + semáforo global + lock por proyecto →
     provision → (clone restore si retention=delete) → ejecución → collect →
     commit/push (backend) → doc_key="code" → cleanup(retain_files según retention).

Broadcast/reconexión (estándar SSE):
  - `start()` registra el run y lanza `_pipeline()` como tarea de background: la
    desconexión del cliente NUNCA cancela la generación. El streaming (inicial y
    reconexiones) lee de `attach()`, que hace replay del `event_log` (últimos 500,
    con `seq` monótono) y luego transmite en vivo vía colas de suscriptores.
  - El resultado final SIEMPRE se persiste en BD (doc_key="code") con su `status`
    (completed|error|timeout|cancelled|internal) y `duration_minutes`.
  - Gracia post-fin: el run permanece consultable 10 min tras terminar.
  - `reap_orphans()` (al arrancar la app) mata procesos opencode huérfanos de
    reinicios previos del backend vía los archivos `.run.pid` del workspace.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import time
import traceback
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from fastapi import HTTPException

from app.core.config import settings
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for, models_for
from app.db.supabase import get_supabase_user_client
from app.modules.agents.config_service import AgentConfigService
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser
from app.modules.codegen.engine import OpenCodeEngine, resolve_binary
from app.modules.codegen.events import (
    CodegenEvent,
    done_event,
    error_event,
    event,
    status_event,
)
from app.modules.codegen.schemas import CodegenArtifacts, CodegenRequest, CodegenTask
from app.modules.codegen.strategies import strategy_for
from app.modules.codegen.templates import write_deploy_files
from app.modules.github.service import GitHubService

PROJECT_DOC_KEYS = ("brief", "roadmap", "steering")
SPEC_DOC_KEYS = (
    "overview", "requirements", "design", "design_files", "tasks",
    "design_doc", "design_research", "design_review",
)

EVENT_LOG_MAX = 500
SUBSCRIBER_QUEUE_MAX = 100
FINISH_GRACE_SECONDS = 600  # gracia post-fin: el run sigue consultable 10 min

logger = logging.getLogger("codegen")


class CodegenError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class CodegenService:
    _semaphore = asyncio.Semaphore(settings.codegen_max_concurrent)
    _project_locks: ClassVar[dict[str, asyncio.Lock]] = {}
    _runs: ClassVar[dict[str, CodegenTask]] = {}
    _bg_tasks: ClassVar[set[asyncio.Task[Any]]] = set()

    # ── Construcción del task ────────────────────────────────────────────

    def build_task(self, current_user: CurrentUser, project_id: str, payload: CodegenRequest) -> CodegenTask:
        token = current_user.access_token
        user_id = current_user.id
        client = get_supabase_user_client(token)

        project_row = (
            client.table("projects")
            .select("name,github_repo_name,github_branch")
            .eq("id", project_id)
            .maybe_single()
            .execute()
        )
        if not project_row or not getattr(project_row, "data", None):
            raise CodegenError("project_not_found", "Proyecto no encontrado", 404)
        project_name = project_row.data.get("name", "Proyecto")

        specs = (
            client.table("specs")
            .select("id,name,position,dependencies")
            .eq("project_id", project_id)
            .order("position")
            .execute()
        ).data or []

        spec_name = None
        if payload.spec_id:
            spec_name = next((s.get("name") for s in specs if s.get("id") == payload.spec_id), None)

        docs_rows = (
            client.table("documents")
            .select("doc_key,spec_id,content,generated")
            .eq("project_id", project_id)
            .execute()
        ).data or []

        documents: dict[str, Any] = {"project": {}, "specs": {}}
        implemented_spec_ids: set[str] = set()
        for row in docs_rows:
            doc_key = row.get("doc_key")
            content = row.get("content")
            if doc_key == "code" and row.get("generated"):
                if row.get("spec_id"):
                    implemented_spec_ids.add(row["spec_id"])
                continue
            if not content:
                continue
            if row.get("spec_id") is None:
                if doc_key in PROJECT_DOC_KEYS:
                    documents["project"][doc_key] = content
            else:
                documents["specs"].setdefault(row["spec_id"], {})[doc_key] = content

        api_keys = ApiKeysService().get_keys(token, user_id)
        provider, model = self._resolve_slot(token, user_id, project_id, api_keys)

        task = CodegenTask(
            user_id=user_id,
            access_token=token,
            project_id=project_id,
            project_name=project_name,
            spec_id=payload.spec_id,
            spec_name=spec_name,
            level=payload.level or settings.codegen_level,
            retention=payload.retention or settings.codegen_retention,
            sync_github=payload.sync_github if payload.sync_github is not None else settings.codegen_sync_github,
            stack=settings.codegen_stack,
            prompt="",
            provider=provider,
            model=model,
            api_keys=api_keys,
            repo_name=project_row.data.get("github_repo_name"),
            branch=project_row.data.get("github_branch") or "main",
            workspace_dir=Path(settings.generated_code_root) / user_id / project_id,
            documents=documents,
            specs=specs,
            timeout_minutes=settings.codegen_timeout_minutes,
            implemented_spec_ids=implemented_spec_ids,
            started_at=datetime.now(UTC).isoformat(),
        )
        return task

    @staticmethod
    def _resolve_slot(access_token: str, user_id: str, project_id: str, api_keys: dict[str, str]) -> tuple[str, str]:
        configs = AgentConfigService().get_or_default(access_token, user_id, project_id)
        slot = configs.get("code") or {}
        provider = (slot.get("provider") or "").strip()
        model = (slot.get("model") or "").strip()

        if not provider or not api_keys.get(provider):
            provider = next((p for p in LLM_PROVIDERS if api_keys.get(p)), "")
            model = ""

        if not provider:
            return "", ""

        model = model or default_model_for(provider)
        if model and model not in models_for(provider):
            model = ""  # modelo inválido para opencode → se omite --model (default del proveedor)
        return provider, model

    # ── Preflight ────────────────────────────────────────────────────────

    def _preflight(self, task: CodegenTask) -> None:
        if resolve_binary() is None:
            raise CodegenError("opencode_not_found", "opencode no está instalado ni configurado (opencode_binary)")

        llm_keys = {p: k for p, k in task.api_keys.items() if p in LLM_PROVIDERS and k}
        if not llm_keys:
            raise CodegenError("llm_key_missing", "Configura una API key de un proveedor LLM en Ajustes → API Keys")

        if not task.provider:
            raise CodegenError("agent_code_not_configured", "Configura el agente de código en Ajustes → Coding Agents")

        if task.requires_github:
            if not task.api_keys.get("github"):
                raise CodegenError("github_not_linked", "Conecta tu cuenta de GitHub con OAuth en Ajustes → Integraciones")
            if not task.repo_name:
                raise CodegenError("github_repo_missing", "Vincula un repositorio en Configuración → Repositorio")

    # ── Publicación / broadcast ──────────────────────────────────────────

    def _publish(self, task: CodegenTask, ev: CodegenEvent) -> CodegenEvent:
        task.seq_counter += 1
        ev.seq = task.seq_counter
        task.event_log.append({"kind": ev.kind, "payload": dict(ev.payload), "seq": ev.seq})
        if len(task.event_log) > EVENT_LOG_MAX:
            task.event_log.pop(0)

        for queue in list(task.subscribers):
            try:
                queue.put_nowait(ev)
            except asyncio.QueueFull:
                task.subscribers.discard(queue)  # consumidor lento: se reconecta con after=seq
        return ev

    def _finish(self, task: CodegenTask, status: str, extra: dict[str, Any] | None = None) -> None:
        task.finished = True
        task.final_info = {"status": status, **(extra or {})}
        for queue in list(task.subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(None)
        task.subscribers.clear()

    # ── Run ──────────────────────────────────────────────────────────────

    def register(self, task: CodegenTask) -> None:
        """Registra el run ANTES de emitir el primer frame: cierra la carrera del attach."""
        self._runs[task.run_id] = task

    @classmethod
    def active_run(cls, project_id: str) -> CodegenTask | None:
        """Run de codegen activo del proyecto (o None). Fuente única para guards/locks."""
        for t in cls._runs.values():
            if t.project_id == project_id and not t.finished:
                return t
        return None

    @staticmethod
    def _guard_violation(task: CodegenTask) -> tuple[str, str] | None:
        """(code, message) si el run viola orden de specs o hay otro run activo en el proyecto."""
        from app.modules.codegen.lock import CodegenLock, LockedError

        other = CodegenService.active_run(task.project_id)
        busy = other is not None and other.run_id != task.run_id
        try:
            CodegenLock(task.access_token, task.project_id).assert_codegen_allowed(task.spec_id, busy)
            return None
        except LockedError as exc:
            return exc.code, exc.message

    @classmethod
    def _schedule_eviction(cls, task: CodegenTask) -> None:
        """Gracia post-fin: el run sigue consultable FINISH_GRACE_SECONDS para reconexiones."""
        loop = asyncio.get_running_loop()
        loop.call_later(FINISH_GRACE_SECONDS, lambda: cls._runs.pop(task.run_id, None))

    def start(self, task: CodegenTask) -> None:
        """Lanza el pipeline en background: la desconexión del cliente nunca lo cancela.

        El streaming (inicial y reconexiones) lee de `attach()`, que hace replay del
        `event_log` y luego transmite en vivo — el pipeline no conoce al consumidor.
        """
        self.register(task)
        bg = asyncio.create_task(self._pipeline(task))
        self._bg_tasks.add(bg)
        bg.add_done_callback(self._bg_tasks.discard)

    async def _pipeline(self, task: CodegenTask) -> None:
        """Flujo completo del run. Corre como tarea de background (nunca cancelada por SSE)."""
        started_monotonic = time.monotonic()
        engine = OpenCodeEngine()
        strategy = strategy_for(settings.codegen_strategy)
        handle = None
        push_ok = False
        commit_info: dict[str, Any] = {}
        artifacts = CodegenArtifacts()
        outcome = "internal"

        # Guarda de integridad: rechazo inmediato (proyecto ocupado / orden de specs).
        # Se emite como evento SSE tipado — el frontend muestra el mensaje/CTA.
        guard = self._guard_violation(task)
        if guard is not None:
            self._publish(task, error_event(guard[0], guard[1]))
            self._finish(task, "error", {})
            self._schedule_eviction(task)
            return

        # Fila "running" en BD: permite distinguir "en curso" de "nunca existió" tras un reinicio.
        self._safe_persist(task, artifacts, {}, status="running", generated=False)

        try:
            self._publish(task, status_event("queued"))
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                self._preflight(task)
                self._publish(task, status_event("preparing", "preparando workspace"))
                handle = strategy.provision(task)

                if task.requires_github:
                    try:
                        was_cloned = GitHubService().prepare_workspace_repo(
                            task.access_token, task.user_id, task.repo_name, task.branch, str(task.workspace_dir)
                        )
                    except HTTPException as exc:
                        raise CodegenError("github_push_failed", f"GitHub: {exc.detail}") from exc
                    if was_cloned:
                        self._publish(task, status_event("cloning", "restaurando código desde GitHub"))

                terminal_error: dict[str, Any] | None = None
                async for ev in strategy.execute(handle, engine, task):
                    self._publish(task, ev)
                    if (
                        ev.kind == "error"
                        and ev.payload.get("code") not in ("cancelled",)
                        and not task.cancel_requested
                    ):
                        terminal_error = {"code": ev.payload.get("code"), "message": ev.payload.get("message", "")}
                if task.cancel_requested:
                    outcome = "cancelled"
                    self._safe_persist(
                        task, artifacts, {}, status="cancelled", generated=False, error="Generación cancelada"
                    )
                    self._publish(task, error_event("cancelled", "Generación cancelada"))
                    return
                if terminal_error:
                    outcome = terminal_error["code"] or "error"
                    self._safe_persist(
                        task, artifacts, {}, status=outcome, generated=False, error=terminal_error["message"]
                    )
                    return

                artifacts = strategy.collect(handle)

                # Deploy config canónico (se re-escribe por si el agente lo tocó) +
                # hard gates deterministas: contrato de despliegue + toolchain.
                write_deploy_files(task.workspace_dir, task)
                await self._verify_artifact_contract(task)

                if task.requires_github:
                    self._publish(task, status_event("pushing", "subiendo commit a GitHub"))
                    message = self._commit_message(task)
                    try:
                        commit_info = GitHubService().commit_and_push_workspace(
                            task.access_token, task.user_id, task.repo_name, task.branch,
                            str(task.workspace_dir), message,
                        )
                    except HTTPException as exc:
                        # El código SÍ existe y se conserva (push_ok=False → nunca se borra).
                        outcome = "push_failed"
                        self._safe_persist(
                            task, artifacts, {}, status="push_failed", generated=True,
                            error=f"GitHub: {exc.detail}",
                        )
                        self._publish(task, error_event("github_push_failed", f"GitHub: {exc.detail}"))
                        return
                    push_ok = True

                outcome = "completed"
                duration_minutes = round((time.monotonic() - started_monotonic) / 60, 2)
                self._safe_persist(
                    task, artifacts, commit_info, status="completed", generated=True,
                    duration_minutes=duration_minutes,
                )
                self._publish(
                    task,
                    done_event(
                        "ok",
                        files_count=len(artifacts.files),
                        summary="",
                        commit_sha=commit_info.get("commit_sha"),
                        repo_url=f"https://github.com/{task.repo_name}" if task.repo_name else None,
                        duration_minutes=duration_minutes,
                    ),
                )
        except CodegenError as exc:
            outcome = exc.code if exc.code in ("timeout", "deploy_check_failed", "verification_failed") else "error"
            self._safe_persist(task, artifacts, {}, status=outcome, generated=False, error=exc.message)
            self._publish(task, error_event(exc.code, exc.message))
        except FileNotFoundError as exc:
            outcome = "error"
            self._safe_persist(task, artifacts, {}, status="error", generated=False, error=str(exc))
            self._publish(task, error_event("opencode_not_found", str(exc)))
        except Exception as exc:  # defensivo: nunca romper el pipeline sin evento
            outcome = "internal"
            tb = traceback.format_exc()
            logger.error("Error interno en run %s: %s\n%s", task.run_id, exc, tb)
            self._safe_persist(task, artifacts, {}, status="internal", generated=False, error=str(exc))
            self._publish(task, error_event("internal", f"{type(exc).__name__}: {exc}", detail=tb[-2000:]))
        finally:
            retain = True
            if handle is not None:
                if task.retention == "delete" and push_ok:
                    retain = False
                strategy.cleanup(handle, retain_files=retain)
            duration_minutes = round((time.monotonic() - started_monotonic) / 60, 2)
            self._finish(task, outcome, {
                "files_count": len(artifacts.files),
                "commit_sha": commit_info.get("commit_sha"),
                "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
                "duration_minutes": duration_minutes,
            })
            # Gracia post-fin: el run sigue consultable 10 min para reconexiones.
            self._schedule_eviction(task)

    def cancel(self, run_id: str) -> None:
        task = self._runs.get(run_id)
        if task is None or task.finished:
            return
        task.cancel_requested = True
        if task.process is not None:
            from app.modules.codegen.engine import kill_process_tree
            kill_process_tree(task.process)

    # ── Verificación determinista post-agente ─────────────────────────────

    VERIFY_CHECK_TIMEOUT_SECONDS = 600  # 10 min por check: nunca se cuelga el pipeline

    @staticmethod
    def _workspace_python(workspace: Path) -> list[str]:
        """Python del venv del workspace (multiplataforma) o el del sistema."""
        for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
            candidate = workspace / "src" / "backend" / rel
            if candidate.exists():
                return [str(candidate)]
        return [sys.executable or "python"]

    @staticmethod
    def _run_check(workspace: Path, cwd_rel: str, cmd: list[str], check_name: str) -> tuple[bool, str]:
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        # Aislar de variables de entorno del host que contaminan subprocesos Python de diferente versión
        env.pop("PYTHONHOME", None)
        env.pop("PYTHONPATH", None)
        env.pop("VIRTUAL_ENV", None)
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(workspace / cwd_rel),
                capture_output=True,
                text=True,
                env=env,
                timeout=CodegenService.VERIFY_CHECK_TIMEOUT_SECONDS,
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            mins = CodegenService.VERIFY_CHECK_TIMEOUT_SECONDS // 60
            return False, f"{check_name}: TIMEOUT (> {mins} min)"
        except Exception as exc:  # binario ausente, etc.
            return False, f"{check_name}: {type(exc).__name__}: {exc}"
        if proc.returncode != 0:
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-800:]
            return False, f"{check_name} falló (exit={proc.returncode}):\n{tail}"
        return True, ""

    @staticmethod
    def _backend_py_files(workspace: Path) -> list[Path]:
        pkg = workspace / "src" / "backend" / "backend"
        if not pkg.exists():
            return []
        return [p for p in pkg.rglob("*.py") if "tests" not in p.parts]

    @classmethod
    def _deploy_contract_fatal(cls, workspace: Path) -> list[str]:
        """Violaciones ESTRUCTURALES (la app no desplegaría): bloquean el push."""
        violations: list[str] = []
        backend_root = workspace / "src" / "backend"
        frontend = workspace / "src" / "frontend"

        if not (backend_root / "backend" / "__init__.py").exists():
            violations.append(
                "Falta src/backend/backend/__init__.py (el paquete Python DEBE llamarse 'backend')"
            )
        main_file = backend_root / "backend" / "main.py"
        if main_file.exists():
            if "/health" not in main_file.read_text(encoding="utf-8", errors="replace"):
                violations.append("main.py no expone GET /health (health check de Render)")
        else:
            violations.append("No existe src/backend/backend/main.py")

        api_dir = frontend / "src" / "api"
        if api_dir.exists():
            found = any(
                "import.meta.env.VITE_API_URL" in f.read_text(encoding="utf-8", errors="replace")
                for f in api_dir.glob("*.ts*")
            )
            if not found:
                violations.append(
                    "El api client no usa el snippet import.meta.env.VITE_API_URL ?? '/api'"
                )
        else:
            violations.append("No existe src/frontend/src/api/ (cliente API)")
        return violations

    @classmethod
    def _deploy_contract_warnings(cls, workspace: Path) -> list[str]:
        """Advertencias de CONFIGURACIÓN (no bloquean): se avisan y el push continúa."""
        warnings: list[str] = []
        py_files = cls._backend_py_files(workspace)
        if py_files:
            all_text = "\n".join(p.read_text(encoding="utf-8", errors="replace").lower() for p in py_files)
            # Tolerante: pydantic-settings (backend_cors_origins), os.environ o getenv,
            # cualquier caso del nombre — render.yaml expone BACKEND_CORS_ORIGINS.
            if "cors_origins" not in all_text:
                warnings.append(
                    "CORS no proviene de variable de entorno (usa settings/os.environ: BACKEND_CORS_ORIGINS)"
                )
            if "database_url" not in all_text:
                warnings.append(
                    "La BD no lee DATABASE_URL del entorno (sin ella Render usará SQLite efímero)"
                )
        else:
            warnings.append("No hay paquete Python que revisar (src/backend/backend/)")
        return warnings

    @classmethod
    def _verification_checks(cls, workspace: Path, level: str) -> list[tuple[str, str, list[str]]]:
        """Toolchain determinista que el pipeline ejecuta (no confía en el agente)."""
        py = cls._workspace_python(workspace)
        checks: list[tuple[str, str, list[str]]] = [
            ("ruff backend", "src/backend", [*py, "-m", "ruff", "check", "."]),
            ("import app", "src/backend", [*py, "-c", "from backend.main import app"]),
        ]
        if (workspace / "src" / "backend" / "tests").exists():
            checks.append(
                ("pytest backend", "src/backend", [*py, "-m", "pytest", "-q", "-p", "no:cacheprovider"])
            )
        checks += [
            ("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"]),
            ("eslint frontend", "src/frontend", ["bunx", "eslint", "."]),
        ]
        if level == "full":
            checks.append(("build frontend", "src/frontend", ["bun", "run", "build"]))
        return checks

    async def _verify_artifact_contract(self, task: CodegenTask) -> None:
        """Hard gates post-agente: solo lo ESTRUCTURAL bloquea el push.

        - Fatales (sin push, `deploy_check_failed`): paquete `backend`, `main.py` con
          `/health`, y api client con el snippet VITE_API_URL — sin ellos la app no
          despliega o el frontend rompe en producción.
        - Advertencias (NO bloquean): CORS/env y DATABASE_URL/env — se avisan en la
          terminal del widget y el push continúa (configurable en el futuro).
        """
        ws = task.workspace_dir
        fatal = self._deploy_contract_fatal(ws)
        if fatal:
            raise CodegenError(
                "deploy_check_failed",
                "Contrato de despliegue violado: " + " | ".join(fatal[:6]),
            )

        for warning in self._deploy_contract_warnings(ws):
            self._publish(
                task, event("text", text=f"▲ Advertencia de despliegue: {warning}")
            )

        loop = asyncio.get_running_loop()
        for name, cwd_rel, cmd in self._verification_checks(ws, task.level):
            self._publish(task, status_event("verifying", name))
            ok, msg = await loop.run_in_executor(None, self._run_check, ws, cwd_rel, cmd, name)
            if not ok:
                raise CodegenError("verification_failed", msg[-1200:])

    # ── Reconexión (estándar SSE) ────────────────────────────────────────

    async def attach(self, user_id: str, run_id: str, after: int = 0) -> AsyncIterator[CodegenEvent]:
        """Replay de eventos faltantes (seq > after) + transmisión en vivo."""
        task = self._runs.get(run_id)
        if task is None or task.user_id != user_id:
            raise CodegenError("run_not_found", "La generación no existe o ya expiró", 404)

        # Replay desde el log (el evento final también está en el log).
        for entry in task.event_log:
            if entry["seq"] > after:
                yield CodegenEvent(kind=entry["kind"], payload=entry["payload"], seq=entry["seq"])

        if task.finished:
            return

        queue: asyncio.Queue[CodegenEvent | None] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_MAX)
        task.subscribers.add(queue)
        try:
            while True:
                ev = await queue.get()
                if ev is None:
                    break
                if ev.seq is not None and ev.seq <= after:
                    continue
                yield ev
        finally:
            task.subscribers.discard(queue)

    def get_run_status(self, user_id: str, run_id: str) -> dict[str, Any] | None:
        task = self._runs.get(run_id)
        if task is None or task.user_id != user_id:
            return None
        fin = task.final_info
        return {
            "run_id": task.run_id,
            "active": not task.finished,
            "status": "running" if not task.finished else fin.get("status", "unknown"),
            "project_id": task.project_id,
            "project_name": getattr(task, "project_name", ""),
            "spec_id": task.spec_id,
            "spec_name": task.spec_name,
            "started_at": task.started_at,
            "files_count": fin.get("files_count"),
            "commit_sha": fin.get("commit_sha"),
            "repo_url": fin.get("repo_url"),
            "duration_minutes": fin.get("duration_minutes"),
        }

    def list_runs(self, user_id: str, project_id: str | None = None) -> list[dict[str, Any]]:
        runs = []
        for task in self._runs.values():
            if task.user_id != user_id:
                continue
            if project_id and task.project_id != project_id:
                continue
            runs.append(self.get_run_status(user_id, task.run_id) or {})
        return runs

    # ── Huérfanos ────────────────────────────────────────────────────────

    @staticmethod
    def reap_orphans() -> None:
        """Mata procesos huérfanos de reinicios previos del backend.

        1. opencode vía `{GENERATED_CODE_ROOT}/{user_id}/{project_id}/.run.pid` (árbol completo).
        2. Smoke servers huérfanos: procesos python/uvicorn lanzados por el agente dentro de
           un workspace (su CommandLine contiene GENERATED_CODE_ROOT) que no están en ningún
           árbol de run — p.ej. un `uvicorn backend.main:app` en background que sobrevivió.
        """
        import psutil

        root = Path(settings.generated_code_root)
        if not root.exists():
            return

        for pid_file in root.glob("*/*/.run.pid"):
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                pid_file.unlink(missing_ok=True)
                continue
            try:
                proc = psutil.Process(pid)
            except psutil.NoSuchProcess:
                pid_file.unlink(missing_ok=True)
                continue
            try:
                children = proc.children(recursive=True)
                for child in reversed(children):
                    child.kill()
                proc.kill()
                logger.warning("Reaper: matado huérfano %s (pid=%s)", pid_file.parent, pid)
            except Exception:
                logger.warning("Reaper: no se pudo matar pid=%s", pid, exc_info=True)
            pid_file.unlink(missing_ok=True)

        # Smoke servers huérfanos (python/uvicorn con el workspace en su CommandLine).
        root_lower = str(root).lower()
        for proc in psutil.process_iter(attrs=["pid", "name", "cmdline"]):
            try:
                name = (proc.info.get("name") or "").lower()
                cmd = " ".join(proc.info.get("cmdline") or [])
            except Exception:
                continue
            if not cmd or root_lower not in cmd.lower():
                continue
            if not (name.startswith("python") or name.startswith("uvicorn")):
                continue
            try:
                children = proc.children(recursive=True)
                for child in reversed(children):
                    child.kill()
                proc.kill()
                logger.warning("Reaper: matado smoke server huérfano (pid=%s)", proc.info.get("pid"))
            except Exception:
                logger.warning("Reaper: no se pudo matar smoke pid=%s", proc.info.get("pid"), exc_info=True)

    # ── Persistencia ─────────────────────────────────────────────────────

    @staticmethod
    def _commit_message(task: CodegenTask) -> str:
        """Mensaje del commit desde la plantilla del sistema (CODEGEN_COMMIT_MESSAGE_TEMPLATE)."""
        name = task.spec_name or "scaffold"
        try:
            return settings.codegen_commit_message_template.format(spec_name=name, spec_id=task.spec_id or "")
        except (KeyError, ValueError):
            prefix = "chore" if not task.spec_id else "feat"
            return f"{prefix}({name}): generación de código — spec {task.spec_id}"

    @staticmethod
    def _safe_persist(
        task: CodegenTask,
        artifacts: CodegenArtifacts,
        commit_info: dict[str, Any],
        status: str,
        generated: bool,
        error: str | None = None,
        duration_minutes: float | None = None,
    ) -> None:
        """La persistencia nunca debe tumbar la generación: fallo → warning y seguir."""
        try:
            CodegenService._persist_code_doc(
                task, artifacts, commit_info, status=status, generated=generated,
                error=error, duration_minutes=duration_minutes,
            )
        except Exception:
            logger.warning("No se pudo persistir doc_key=code del run %s", task.run_id, exc_info=True)

    @staticmethod
    def _persist_code_doc(
        task: CodegenTask,
        artifacts: CodegenArtifacts,
        commit_info: dict[str, Any],
        status: str,
        generated: bool,
        error: str | None = None,
        duration_minutes: float | None = None,
    ) -> None:
        content = json.dumps(
            {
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
            },
            ensure_ascii=False,
        )
        row = {
            "project_id": task.project_id,
            "doc_key": "code",
            "content": content,
            "generated": generated,
        }
        try:
            client = get_supabase_user_client(task.access_token)
            if task.spec_id:
                row["spec_id"] = task.spec_id
                client.table("documents").upsert(row, on_conflict="project_id,spec_id,doc_key").execute()
                return
            existing = (
                client.table("documents")
                .select("id")
                .eq("project_id", task.project_id)
                .eq("doc_key", "code")
                .is_("spec_id", "null")
                .execute()
            ).data
            if existing:
                client.table("documents").update(row).eq("id", existing[0]["id"]).execute()
            else:
                client.table("documents").insert(row).execute()
            return
        except Exception as exc:
            logger.warning(
                "Fallo al persistir doc_key=code via PostgREST user client (%s). Intentando respaldo vía BD directa...",
                exc,
            )
            if settings.database_url:
                try:
                    import psycopg
                    with psycopg.connect(settings.database_url) as conn, conn.cursor() as cur:
                        if task.spec_id:
                            cur.execute(
                                """
                                INSERT INTO documents (project_id, spec_id, doc_key, content, generated, updated_at)
                                VALUES (%s, %s, %s, %s, %s, NOW())
                                ON CONFLICT (project_id, spec_id, doc_key)
                                DO UPDATE SET content = EXCLUDED.content, generated = EXCLUDED.generated, updated_at = NOW()
                                """,
                                (task.project_id, task.spec_id, "code", content, generated),
                            )
                        else:
                            cur.execute(
                                """
                                UPDATE documents SET content = %s, generated = %s, updated_at = NOW()
                                WHERE project_id = %s AND doc_key = 'code' AND spec_id IS NULL
                                """,
                                (content, generated, task.project_id),
                            )
                        conn.commit()
                    logger.info("Persistencia de respaldo directa a BD exitosa para run %s", task.run_id)
                    return
                except Exception as db_exc:
                    logger.error("Fallo tambien persistencia de respaldo directa a BD: %s", db_exc)
            raise
