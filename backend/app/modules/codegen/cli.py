"""CLI de pruebas del codegen (solo dev, sin uvicorn ni React).

Uso:
    python -m app.modules.codegen.cli --project <UUID> --spec <UUID> --user <UUID> \
        [--level full] [--retention keep] [--strategy local]

Usa el admin client de Supabase (bypass RLS) — NUNCA en producción. Retention por
defecto keep (sin GitHub). Imprime los eventos coloreados en consola.
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from app.core.config import settings
from app.core.crypto import decrypt_keys
from app.core.provider_catalog import LLM_PROVIDERS, default_model_for, models_for
from app.db.supabase import get_supabase_admin_client
from app.modules.codegen.schemas import CodegenTask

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
    admin = get_supabase_admin_client()
    specs = (
        admin.table("specs").select("id,name,position,dependencies")
        .eq("project_id", project_id).order("position").execute()
    ).data or []
    spec_name = next((s.get("name") for s in specs if s.get("id") == spec_id), None) if spec_id else None
    rows = (
        admin.table("documents").select("doc_key,spec_id,content,generated")
        .eq("project_id", project_id).execute()
    ).data or []
    docs: dict = {"project": {}, "specs": {}}
    implemented: set[str] = set()
    for row in rows:
        content = row.get("content")
        if row.get("doc_key") == "code" and row.get("generated"):
            if row.get("spec_id"):
                implemented.add(row["spec_id"])
            continue
        if not content:
            continue
        if row.get("spec_id") is None:
            docs["project"][row["doc_key"]] = content
        else:
            docs["specs"].setdefault(row["spec_id"], {})[row["doc_key"]] = content
    return docs, specs, spec_name, implemented


def _read_credentials(user_id: str) -> tuple[dict[str, str], str, str]:
    admin = get_supabase_admin_client()
    row = (
        admin.table("api_keys").select("encrypted_keys").eq("user_id", user_id)
        .maybe_single().execute()
    )
    row_data = row.data if row else None
    keys = decrypt_keys((row_data or {}).get("encrypted_keys", ""))
    configs = (
        admin.table("agent_configs").select("slot_key,provider,model")
        .eq("user_id", user_id).execute()
    ).data or []
    slot = next((c for c in configs if c.get("slot_key") == "code"), {}) or {}
    provider = slot.get("provider") or next((p for p in LLM_PROVIDERS if keys.get(p)), "")
    model = slot.get("model") or default_model_for(provider)
    if model not in models_for(provider):
        model = ""
    return keys, provider, model


async def _run(task: CodegenTask, user_id: str) -> None:
    """Usa el mismo flujo que el router: pipeline en background + attach (replay + vivo)."""
    from app.modules.codegen.service import CodegenService

    service = CodegenService()
    service.start(task)
    print(f"[run] {task.run_id}", flush=True)
    async for ev in service.attach(user_id, task.run_id, after=0):
        color = COLORS.get(ev.kind, COLORS["reset"])
        suffix = ""
        if ev.kind == "tool_call":
            suffix = f" >_ {ev.payload.get('tool')} {str(ev.payload.get('output'))[:120]}"
        elif ev.kind == "file_written":
            suffix = f" ✓ {ev.payload.get('path')}"
        elif ev.kind == "status":
            suffix = f" • {ev.payload.get('phase')} {ev.payload.get('detail') or ''}"
        elif ev.kind == "text":
            suffix = f" {ev.payload.get('text', '')[:200]}"
        elif ev.kind == "done":
            suffix = (
                f" archivos={ev.payload.get('files_count')}"
                f" commit={ev.payload.get('commit_sha')}"
                f" duración_min={ev.payload.get('duration_minutes')}"
            )
        elif ev.kind == "error":
            suffix = f" ({ev.payload.get('code')}) {ev.payload.get('message')}"
        print(f"{color}[{ev.kind}]{COLORS['reset']}{suffix}", flush=True)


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
        prompt="",
        provider=provider,
        model=model,
        api_keys=keys,
        repo_name=None,
        branch="main",
        workspace_dir=Path(settings.generated_code_root) / args.user / args.project,
        documents=docs,
        specs=specs,
        implemented_spec_ids=implemented,
        timeout_minutes=settings.codegen_timeout_minutes,
    )
    asyncio.run(_run(task, args.user))


if __name__ == "__main__":
    main()
