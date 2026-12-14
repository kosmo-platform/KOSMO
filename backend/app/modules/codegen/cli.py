"""CLI de pruebas del codegen (solo dev, sin uvicorn ni React).

Uso:
    python -m app.modules.codegen.cli --project <UUID> --spec <UUID> --user <UUID> \
        [--level full] [--retention keep] [--strategy local]

Usa sesión directa de PostgreSQL — solo para desarrollo local. Retention por
defecto keep (sin GitHub). Imprime los eventos coloreados en consola.
"""
from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import decrypt_keys
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for, models_for
from app.core.workspace import project_workspace
from app.db.session import get_sync_session
from app.modules.agents.models import AgentConfig
from app.modules.api_keys.models import ApiKey
from app.modules.codegen.schemas import CodegenTask
from app.modules.projects.models import Document, Spec

COLORS = {
    "status": "\033[96m",
    "text": "\033[0m",
    "tool_call": "\033[95m",
    "file_written": "\033[92m",
    "done": "\033[92m",
    "error": "\033[91m",
    "reset": "\033[0m",
}


def _read_docs(project_id: str, spec_id: str | None) -> tuple[dict, list[dict], str | None, set[str]]:
    project_uuid = uuid.UUID(project_id)
    with get_sync_session() as session:
        specs_db = session.execute(
            select(Spec).where(Spec.project_id == project_uuid).order_by(Spec.position)
        ).scalars().all()
        specs = [
            {
                "id": str(spec_row.id),
                "name": spec_row.name,
                "position": spec_row.position,
                "dependencies": [str(dep.id) for dep in spec_row.dependencies] if spec_row.dependencies else [],
            }
            for spec_row in specs_db
        ]
        spec_name = next((spec_entry["name"] for spec_entry in specs if spec_entry["id"] == spec_id), None) if spec_id else None

        docs_db = session.execute(
            select(Document).where(Document.project_id == project_uuid)
        ).scalars().all()
        docs: dict = {"project": {}, "specs": {}}
        implemented: set[str] = set()
        for row in docs_db:
            content = row.content
            spec_id_str = str(row.spec_id) if row.spec_id else None
            if row.doc_key == "code" and row.generated:
                if spec_id_str:
                    implemented.add(spec_id_str)
                continue
            if not content:
                continue
            if spec_id_str is None:
                docs["project"][row.doc_key] = content
            else:
                docs["specs"].setdefault(spec_id_str, {})[row.doc_key] = content
        return docs, specs, spec_name, implemented


def _read_credentials(user_id: str) -> tuple[dict[str, str], str, str]:
    user_uuid = uuid.UUID(user_id)
    with get_sync_session() as session:
        api_key_record = session.execute(
            select(ApiKey).where(ApiKey.user_id == user_uuid)
        ).scalar_one_or_none()
        keys = decrypt_keys(api_key_record.encrypted_keys if api_key_record else "", user_id=user_id)

        configs_db = session.execute(
            select(AgentConfig).where(
                AgentConfig.user_id == user_uuid,
                AgentConfig.project_id.is_(None),
            )
        ).scalars().all()
        configs = [
            {"slot_key": config_row.slot_key, "provider": config_row.provider, "model": config_row.model}
            for config_row in configs_db
        ]
        slot = next((config_entry for config_entry in configs if config_entry.get("slot_key") == "code"), {}) or {}
        provider = slot.get("provider") or next((provider_name for provider_name in LLM_PROVIDERS if keys.get(provider_name)), "")
        available = models_for(provider)
        model = slot.get("model") or default_model_for(provider)
        if available and model not in available:
            model = default_model_for(provider)
        return keys, provider, model


async def _run(task: CodegenTask, user_id: str) -> None:
    """Usa el mismo flujo que el router: pipeline en background + attach (replay + vivo)."""
    from app.modules.codegen.service import CodegenService

    service = CodegenService()
    service.start_generation(task)
    print(f"[run] {task.run_id}", flush=True)
    async for codegen_event in service.subscribe_generation_events(user_id, task.run_id, after=0):
        color = COLORS.get(codegen_event.kind, COLORS["reset"])
        suffix = ""
        if codegen_event.kind == "tool_call":
            suffix = f" >_ {codegen_event.payload.get('tool')} {str(codegen_event.payload.get('output'))[:120]}"
        elif codegen_event.kind == "file_written":
            suffix = f" ✓ {codegen_event.payload.get('path')}"
        elif codegen_event.kind == "status":
            suffix = f" • {codegen_event.payload.get('phase')} {codegen_event.payload.get('detail') or ''}"
        elif codegen_event.kind == "text":
            suffix = f" {codegen_event.payload.get('text', '')[:200]}"
        elif codegen_event.kind == "done":
            suffix = (
                f" archivos={codegen_event.payload.get('files_count')}"
                f" commit={codegen_event.payload.get('commit_sha')}"
                f" duración_min={codegen_event.payload.get('duration_minutes')}"
            )
        elif codegen_event.kind == "error":
            suffix = f" ({codegen_event.payload.get('code')}) {codegen_event.payload.get('message')}"
        print(f"{color}[{codegen_event.kind}]{COLORS['reset']}{suffix}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Codegen CLI (dev)")
    parser.add_argument("--project", required=True)
    parser.add_argument("--spec", default=None)
    parser.add_argument("--user", required=True)
    parser.add_argument("--level", default="full", choices=["static-pure", "static-lint", "full"])
    parser.add_argument("--retention", default="keep", choices=["keep", "delete"])
    parser.add_argument("--strategy", default="local")
    args = parser.parse_args()

    docs, specs, spec_name, implemented = _read_docs(args.project, args.spec)
    keys, provider, model = _read_credentials(args.user)

    task = CodegenTask(
        user_id=args.user,
        access_token="",
        project_id=args.project,
        project_name=args.project,
        spec_id=args.spec,
        spec_name=spec_name,
        level=args.level,
        retention=args.retention,
        sync_github=False,
        stack=settings.codegen_stack,
        provider=provider,
        model=model,
        api_keys=keys,
        repo_name=None,
        branch="main",
        workspace_dir=project_workspace(args.user, args.project),
        documents=docs,
        specs=specs,
        implemented_spec_ids=implemented,
        timeout_minutes=settings.codegen_timeout_minutes,
    )
    asyncio.run(_run(task, args.user))


if __name__ == "__main__":
    main()
