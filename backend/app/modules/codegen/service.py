"""CodegenService — orquestador (Façade) del módulo de generación de código.

Responsabilidades (en orden):
  1. build_task: credenciales (ApiKeysService), slot "code" (AgentConfigService) con
     fallback del catálogo único, artefactos (documents/specs) y contexto del proyecto.
  2. preflight: lock → binario opencode → keys LLM → slot code → GitHub (si aplica).
  3. run: cola + semáforo global + lock por proyecto → provision → (clone restore si
     retention=delete) → ejecución → collect → commit/push (backend) → doc_key="code"
     → cleanup(retain_files según retention).
"""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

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
    status_event,
)
from app.modules.codegen.schemas import CodegenArtifacts, CodegenRequest, CodegenTask
from app.modules.codegen.strategies import strategy_for
from app.modules.github.service import GitHubService

PROJECT_DOC_KEYS = ("brief", "roadmap", "steering")
SPEC_DOC_KEYS = (
    "overview", "requirements", "design", "design_files", "tasks",
    "design_doc", "design_research", "design_review",
)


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
        if not project_row.data:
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
            level=payload.level,
            retention=payload.retention,
            sync_github=payload.sync_github,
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
                raise CodegenError("github_not_linked", "Conecta tu GitHub PAT en Ajustes → API Keys")
            if not task.repo_name:
                raise CodegenError("github_repo_missing", "Vincula un repositorio en Configuración → Repository")

    # ── Run ──────────────────────────────────────────────────────────────

    async def start_run(self, task: CodegenTask) -> AsyncIterator[CodegenEvent]:
        self._runs[task.run_id] = task
        engine = OpenCodeEngine()
        strategy = strategy_for(settings.codegen_strategy)
        handle = None
        push_ok = False
        commit_info: dict[str, Any] = {}
        try:
            yield status_event("queued")
            lock = self._project_locks.setdefault(task.project_id, asyncio.Lock())
            async with lock, self._semaphore:
                self._preflight(task)
                yield status_event("preparing", "preparando workspace")
                handle = strategy.provision(task)

                if task.requires_github:
                    was_cloned = GitHubService().prepare_workspace_repo(
                        task.access_token, task.user_id, task.repo_name, task.branch, str(task.workspace_dir)
                    )
                    if was_cloned:
                        yield status_event("cloning", "restaurando código desde GitHub")

                async for ev in strategy.execute(handle, engine, task):
                    yield ev
                if task.cancel_requested:
                    yield error_event("cancelled", "Generación cancelada")
                    return

                artifacts = strategy.collect(handle)

                if task.requires_github:
                    yield status_event("pushing", "subiendo commit a GitHub")
                    message = self._commit_message(task)
                    commit_info = GitHubService().commit_and_push_workspace(
                        task.access_token, task.user_id, task.repo_name, task.branch,
                        str(task.workspace_dir), message,
                    )
                    push_ok = True

                self._persist_code_doc(task, artifacts, commit_info)
                yield done_event(
                    "ok",
                    files_count=len(artifacts.files),
                    summary="",
                    commit_sha=commit_info.get("commit_sha"),
                    repo_url=f"https://github.com/{task.repo_name}" if task.repo_name else None,
                )
        except CodegenError as exc:
            yield error_event(exc.code, exc.message)
        except FileNotFoundError as exc:
            yield error_event("opencode_not_found", str(exc))
        except Exception as exc:  # defensivo: nunca romper el stream sin evento
            tb = traceback.format_exc()
            logging.getLogger("codegen").error("Error interno en run %s: %s\n%s", task.run_id, exc, tb)
            yield error_event("internal", f"{type(exc).__name__}: {exc}", detail=tb[-2000:])
        finally:
            retain = True
            if handle is not None:
                if task.retention == "delete" and push_ok:
                    retain = False
                strategy.cleanup(handle, retain_files=retain)
            self._runs.pop(task.run_id, None)

    def cancel(self, run_id: str) -> None:
        task = self._runs.get(run_id)
        if task is None:
            return
        task.cancel_requested = True
        if task.process is not None:
            from app.modules.codegen.engine import kill_process_tree
            kill_process_tree(task.process)

    # ── Persistencia ─────────────────────────────────────────────────────

    @staticmethod
    def _commit_message(task: CodegenTask) -> str:
        name = task.spec_name or "scaffold"
        prefix = "chore" if not task.spec_id else "feat"
        return f"{prefix}({name}): generación de código — spec {task.spec_id}"

    @staticmethod
    def _persist_code_doc(task: CodegenTask, artifacts: CodegenArtifacts, commit_info: dict[str, Any]) -> None:
        client = get_supabase_user_client(task.access_token)
        content = json.dumps(
            {
                "status": "completed",
                "spec_id": task.spec_id,
                "run_id": task.run_id,
                "commit_sha": commit_info.get("commit_sha"),
                "repo_url": f"https://github.com/{task.repo_name}" if task.repo_name else None,
                "files_count": len(artifacts.files),
                "summary": artifacts.summary,
                "generated_at": datetime.now(UTC).isoformat(),
            },
            ensure_ascii=False,
        )
        row = {
            "project_id": task.project_id,
            "doc_key": "code",
            "content": content,
            "generated": True,
        }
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
