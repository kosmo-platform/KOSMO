"""Prompts especializados para regeneración incremental agéntica en 2 fases con OpenCode."""
from __future__ import annotations

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.db_profiles import get_db_target, ui_language_policy
from app.modules.codegen.regeneration_plan import (
    NO_CODE_IMPACT_MARKER,
    REGENERATION_CHANGES_RELATIVE_PATH,
    REGENERATION_PLAN_RELATIVE_PATH,
)
from app.modules.codegen.schemas import CodegenTask


def _allowed_module_summary(task: CodegenTask) -> tuple[str, str]:
    changed_entries = list(getattr(task, "regeneration_spec_changes", None) or [])
    changed_slugs = [
        f"`{entry.module_slug}` ({entry.spec_name})"
        for entry in changed_entries
        if getattr(entry, "module_slug", "")
    ]
    frozen_slugs = [
        f"`{ArchitectureContract.for_spec(spec.get('name'), spec.get('id')).module_slug}` ({spec.get('name')})"
        for spec in task.specs
        if spec.get("id") in task.implemented_spec_ids
        and spec.get("id") not in {getattr(entry, "spec_id", "") for entry in changed_entries}
    ]
    changed_text = ", ".join(changed_slugs) if changed_slugs else f"`{ArchitectureContract.for_spec(task.spec_name, task.spec_id).module_slug}`"
    frozen_text = ", ".join(frozen_slugs) if frozen_slugs else "(ninguno)"
    return changed_text, frozen_text


def build_regeneration_analysis_prompt(
    task: CodegenTask,
    *,
    validation_errors: list[str] | None = None,
) -> str:
    """Prompt de Fase 1: analiza diffs contra el código real y escribe `.kosmo/regeneration_plan.md`."""
    lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
    changed_text, frozen_text = _allowed_module_summary(task)
    retry_block = ""
    if validation_errors:
        bullets = "\n".join(f"- {err}" for err in validation_errors)
        retry_block = (
            "\n\nPREVIOUS PLAN VALIDATION ERRORS (FIX IMMEDIATELY):\n"
            f"{bullets}\n"
            f"Overwrite `{REGENERATION_PLAN_RELATIVE_PATH}` now using `write` fixing every item above.\n"
        )

    return (
        "INCREMENTAL REGENERATION — PHASE 1: CODE IMPACT ANALYSIS & PLANNING ONLY.\n\n"
        f"{lang_policy}\n\n"
        f"Active frontier spec: '{task.spec_name}' (`{task.spec_id}`).\n"
        f"Changed spec modules: {changed_text}.\n"
        f"Unchanged implemented modules: {frozen_text}.\n\n"
        "YOUR SOLE MISSION IN PHASE 1:\n"
        f"1. Read `{REGENERATION_CHANGES_RELATIVE_PATH}` and `specs/project/manifest.json` FIRST.\n"
        "2. Inspect ONLY the relevant code on disk under `src/` to map each requested specification change to exact existing files, classes, functions, schemas, routes, React views, and tests.\n"
        "3. CROSS-SPEC IMPACT CHECK (CRITICAL): if an earlier spec (e.g. Spec 1) changed while the frontier is a later spec (e.g. Spec 3), use `grep` across dependent modules in `src/backend/backend/` and `src/frontend/src/views/` to locate imports (`from backend.<slug>`), ForeignKeys, `/api/<slug>` calls, or shared types/contexts affected by the contract change.\n"
        "   - For unchanged modules: NEVER plan rewrites of their business logic; plan ONLY minimal integration/type/import/test adjustments if a changed upstream contract would otherwise break them.\n"
        f"4. Write `{REGENERATION_PLAN_RELATIVE_PATH}` using `write`.\n\n"
        "STRICT CONTEXT HYGIENE RULES (PROTECT YOUR CONTEXT WINDOW):\n"
        "- FORBIDDEN to read `uv.lock`, `bun.lock`, `node_modules/`, `.venv/`, `.kosmo/check.py`, `.kosmo/e2e/runner.mjs`, existing files in `src/backend/migrations/versions/`, or unrelated modules without a prior `grep` match.\n"
        "- Use `grep` BEFORE `read` to locate exact lines instead of reading entire directories blindly.\n"
        "- DO NOT edit files in `src/` or run builds/tests in Phase 1. Only inspect and write `{plan_path}`.\n"
        "- Verify via `glob`/`read` that every file declared with `Acción: modify` or `Acción: delete` ACTUALLY exists on disk.\n"
        "- Do NOT emit a text-only response before writing `{plan_path}`.\n\n"
        "MANDATORY FORMAT OF `{plan_path}`:\n"
        "```markdown\n"
        "# Plan de Regeneración Incremental\n\n"
        "## Análisis de Impacto\n"
        "- **Specs modificadas:** <nombres/IDs de specs con cambios>\n"
        "- **Consumidores cruzados detectados:** <archivos en otros módulos afectados por contratos o \"Ninguno\">\n"
        "- **Requiere cambio de esquema BD:** sí | no (<detalle breve; KOSMO genera la migración Alembic en Fase 4>)\n\n"
        "### REGEN-TASK-01: <título corto y accionable>\n"
        "- **Spec:** <nombre o ID de la spec>\n"
        "- **Requisito:** REQ-01\n"
        "- **Acción:** modify | create | delete | verify\n"
        "- **Archivo:** src/<ruta exacta relativa existente o nueva>\n"
        "- **Descripción:** <símbolos, columnas, endpoints, vistas o tests exactos a modificar>\n"
        "- **Criterio de Aceptación:** <condición observable verificable>\n"
        "```\n\n"
        f"If the specification change was purely wording/clarification with ZERO code or test changes needed, write `## Análisis de Impacto` including `{NO_CODE_IMPACT_MARKER}` and explain why.\n"
        "Keep the plan concise (<= 15 atomic `REGEN-TASK-XX` items covering every ADDED, MODIFIED, and REMOVED requirement)."
        f"{retry_block}"
    ).replace("{plan_path}", REGENERATION_PLAN_RELATIVE_PATH)


def build_regeneration_execution_prompt(
    task: CodegenTask,
    *,
    session_continued: bool = True,
) -> str:
    """Prompt de Fase 2: ejecuta quirúrgicamente `.kosmo/regeneration_plan.md` en `src/`."""
    lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
    changed_text, frozen_text = _allowed_module_summary(task)
    db_target = get_db_target()
    spec_contract_note = (
        f"Read updated technical contracts under `specs/{task.spec_id}/technical_requirements.md` "
        "(and any changed spec directories listed in `.kosmo/regeneration_changes.md`) as well as `.kosmo/e2e/manifest.json` if UI flows changed."
        if task.spec_id
        else ""
    )

    session_guidance = (
        f"You are continuing the SAME analysis session where you already inspected the codebase and wrote `{REGENERATION_PLAN_RELATIVE_PATH}`.\n"
        f"- Do NOT waste turns re-exploring the repository from scratch. Execute `{REGENERATION_PLAN_RELATIVE_PATH}` directly.\n"
        f"- If your session was compacted, re-read `{REGENERATION_PLAN_RELATIVE_PATH}` and `{REGENERATION_CHANGES_RELATIVE_PATH}` before editing.\n"
        if session_continued
        else (
            f"You are starting a fresh execution session. FIRST read `{REGENERATION_PLAN_RELATIVE_PATH}` and `{REGENERATION_CHANGES_RELATIVE_PATH}` from disk before editing.\n"
        )
    )

    return (
        f"INCREMENTAL REGENERATION MODE — PHASE 2: EXECUTION OF `{REGENERATION_PLAN_RELATIVE_PATH}`.\n\n"
        f"{lang_policy}\n\n"
        f"{session_guidance}\n"
        f"Changed spec modules: {changed_text}.\n"
        f"Unchanged implemented modules: {frozen_text}.\n\n"
        "STRICT EXECUTION RULES:\n"
        "1. NO TEXT-ONLY OR PREMATURE EXIT: NEVER emit a final text-only summary or pause between steps before all code edits, tests, and checks are completed on disk (`opencode run` exits immediately on text-only turns). Load the `REGEN-TASK-XX` items into `todowrite` and execute continuously.\n"
        "2. INCREMENTAL EDITING & PRESERVATION:\n"
        "   - Use `edit` on existing files in `src/` instead of rewriting modules from scratch.\n"
        "   - Preserve ALL `UNCHANGED` requirements and existing passing tests.\n"
        "   - For unchanged modules: NEVER rewrite their business logic; apply ONLY the minimal integration/import/type/test fixes documented in `Consumidores cruzados detectados` if an upstream contract changed.\n"
        "3. ALEMBIC & DATABASE RULE:\n"
        f"   - {db_target.build_prompt_model_db_rule}\n"
        "   - NEVER edit or delete already-applied files in `src/backend/migrations/versions/` and NEVER run temporary `alembic` commands in bash; KOSMO generates and validates any needed forward Alembic migration automatically in Phase 4.\n"
        "   - Back uniqueness/singleton rules with DB constraints/indexes + `IntegrityError -> 409`, keep `bcrypt`/`scrypt` passwords >= 8 chars, and enforce `401 -> 403 -> 404` guards symmetrically.\n"
        "4. FRONTEND & E2E PARITY:\n"
        "   - Every API change must be reflected in React views/types using `apiRequest` from `@/api/client` (NEVER raw `localhost`), Tailwind CSS, `<form noValidate>`, and stable `data-testid`s.\n"
        f"   - {spec_contract_note}\n"
        "5. FOCUSED VERIFICATION (do NOT rewrite render.yaml or Dockerfile):\n"
        "   - Backend: `cd src/backend && uv sync && uv run ruff check . && uv run python -m compileall backend && uv run pytest <affected_test_files> -q`.\n"
        "   - Frontend: `cd src/frontend && bun install && bunx tsc --noEmit && bunx vitest run <affected_view_tests> && bun run build`.\n"
        "   - Final static gate from workspace root: `python3 .kosmo/check.py --stage all`.\n"
        "   - KOSMO runs the full historical regression suite, Alembic migration check, and real Chromium E2E right after your turn.\n"
        "\nWhen ALL edits, tests, and checks pass, finish with a concise summary of changes applied."
    )


def build_regeneration_continuation_prompt(
    task: CodegenTask,
    pending_tasks: list[str],
    *,
    turn: int,
    max_turns: int,
    batch_size: int,
) -> str:
    """Construye orden acotada por micro-lote cuando Fase 2 pausó con tareas de regeneración pendientes."""
    lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
    effective_batch = pending_tasks[: max(1, batch_size)]
    remaining_after = max(0, len(pending_tasks) - len(effective_batch))
    bullets = "\n".join(f"- {item}" for item in effective_batch)
    deferred_note = (
        f"\n({remaining_after} tarea(s) adicional(es) se completarán en el siguiente turno; enfócate SOLO en este lote.)\n"
        if remaining_after > 0
        else "\n"
    )
    return (
        f"{lang_policy}\n\n"
        f"INCOMPLETE REGENERATION — MICRO-BATCH CONTINUATION ({turn}/{max_turns}):\n"
        "Your previous response stopped BEFORE completing all planned regeneration edits on disk.\n"
        f"If needed, re-read `{REGENERATION_PLAN_RELATIVE_PATH}` and `{REGENERATION_CHANGES_RELATIVE_PATH}`.\n"
        "Do NOT write text-only summaries or plans—immediately apply edits with `edit`/`write`.\n\n"
        f"COMPLETE THIS FOCUSED BATCH ({len(effective_batch)} of {len(pending_tasks)} remaining):\n"
        f"{bullets}"
        f"{deferred_note}\n"
        "MANDATORY ACTIONS:\n"
        "1. Inspect the exact target files under `src/` and apply the pending edits/tests now.\n"
        "2. Run quick targeted checks (`ruff check .`, affected `pytest`, `tsc --noEmit`, affected `vitest`, `python3 .kosmo/check.py --stage all`) and finish once saved on disk.\n"
    )
