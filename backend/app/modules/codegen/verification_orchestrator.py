"""Orquestador de verificación determinista post-agente sobre `DatabaseSandbox` y `SandboxVerifier`.

Encapsula prechecks estructurales/calidad/seguridad/trazabilidad, catálogo de comandos de
verificación, ejecución paralela Backend/Frontend + auditoría de cobertura, y prompt de remediación.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.modules.codegen import static_gates, telemetry_and_persistence
from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.db_profiles import get_db_target, ui_language_policy
from app.modules.codegen.events import CodegenEvent, event, status_event
from app.modules.codegen.schemas import CodegenError, CodegenTask
from app.modules.codegen.tasks_contract import verify_task_files
from app.modules.codegen.technical_requirements import (
    DOC_KEY as TECHNICAL_REQUIREMENTS_DOC_KEY,
)
from app.modules.codegen.templates import _remove_symlinks
from app.modules.codegen.traceability import build_traceability, verify_executed_tests
from app.modules.codegen.verification import (
    DatabaseSandbox,
    PostgresSandbox,
    SandboxVerifier,
    create_db_sandbox,
)

logger = logging.getLogger("codegen")


def build_managed_ruff_command() -> list[str]:
    """Comando ruff gestionado por KOSMO, independiente del venv del workspace."""
    binary = shutil.which("ruff")
    return [binary, "check", "."] if binary else [sys.executable, "-m", "ruff", "check", "."]


def resolve_workspace_python_executable(workspace: Path) -> list[str]:
    """Python del venv del workspace, incluso si el ejecutable aún falta.

    El verificador repara el enlace de Python antes de importar. Si hay
    ``pyproject.toml`` no se cae al Python global: se exige el entorno del
    proyecto para no ocultar dependencias ausentes.
    """
    backend = workspace / "src" / "backend"
    for relative_python_path in (".venv/Scripts/python.exe", ".venv/bin/python", ".venv/bin/python3"):
        candidate = backend / relative_python_path
        if candidate.exists():
            return [str(candidate)]
    venv_cfg = backend / ".venv" / "pyvenv.cfg"
    if venv_cfg.exists() or (backend / "pyproject.toml").exists():
        relative_python_path = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
        return [str(backend / relative_python_path)]
    return [sys.executable or "python"]


def deploy_contract_fatal(workspace: Path) -> list[str]:
    """Violaciones ESTRUCTURALES (la app no desplegaría): bloquean el push."""
    return static_gates.deploy_contract_fatal(workspace)


def deploy_contract_warnings(workspace: Path) -> list[str]:
    """Advertencias de CONFIGURACIÓN (no bloquean): se avisan y el push continúa."""
    return static_gates.deploy_contract_warnings(workspace)


def check_spec_implementation(task: CodegenTask) -> list[str]:
    """Detecta si el agente salió prematuramente sin implementar los archivos del módulo."""
    return static_gates.check_spec_implementation(task.workspace_dir, task.spec_id, task.spec_name)


def frontend_dist_browser_check_script() -> str:
    """Script inline para verificar el build de Vite con Playwright y Chromium sobre ./dist."""
    return static_gates.frontend_dist_browser_check_script()


def migration_guard(workspace: Path) -> list[str]:
    """Exige migraciones reales cuando hay modelos ORM y bloquea operaciones destructivas."""
    versions = workspace / "src" / "backend" / "migrations" / "versions"
    alembic_ini = workspace / "src" / "backend" / "alembic.ini"
    backend_pkg = workspace / "src" / "backend" / "backend"
    problems: list[str] = []
    version_files = sorted(versions.glob("*.py")) if versions.exists() else []
    if alembic_ini.exists() and backend_pkg.exists() and not version_files:
        has_models = any(
            re.search(r"class\s+\w+\([^)]*\bBase\b", static_gates.read_generated_text(py_file))
            for py_file in backend_pkg.rglob("*.py")
            if "tests" not in py_file.parts
        )
        if has_models:
            problems.append(
                "Faltan migraciones Alembic en src/backend/migrations/versions/ para los modelos SQLAlchemy declarados."
            )
    for path in version_files:
        text = static_gates.read_generated_text(path)
        upgrade_text = text.split("def downgrade", 1)[0]
        for operation in ("op.drop_table(", "op.drop_column("):
            if operation in upgrade_text:
                problems.append(f"{path.name}: operación destructiva {operation} requiere revisión")
    return problems


def migration_check_command() -> list[str]:
    """Genera y valida migraciones dentro de un PostgreSQL/SQLite efímero."""
    script = (
        "set -eu\n"
        'if [ -z "${DATABASE_URL:-}" ]; then echo "DATABASE_URL no configurada"; exit 1; fi\n'
        'if [ ! -x .venv/bin/python ] && [ -f pyproject.toml ]; then\n'
        '  uv venv --allow-existing --system-site-packages --python /usr/local/bin/python >/dev/null 2>&1 || true\n'
        'fi\n'
        'PY=.venv/bin/python\n'
        'if [ ! -x "$PY" ]; then echo "El .venv del proyecto no tiene Python"; exit 1; fi\n'
        '"$PY" -m alembic -c alembic.ini upgrade head\n'
        'if [ ! -d migrations/versions ] || [ -z "$(find migrations/versions -maxdepth 1 -name \'*.py\' -print -quit)" ]; then\n'
        '  "$PY" -m alembic -c alembic.ini revision --autogenerate -m kosmo_initial\n'
        '  "$PY" -m alembic -c alembic.ini upgrade head\n'
        "fi\n"
        'if ! "$PY" -m alembic -c alembic.ini check; then\n'
        '  "$PY" -m alembic -c alembic.ini revision --autogenerate -m kosmo_spec\n'
        '  "$PY" -m alembic -c alembic.ini upgrade head\n'
        "fi\n"
        'if command -v ruff >/dev/null 2>&1 && [ -d migrations/versions ]; then\n'
        '  ruff check --fix --quiet migrations/versions >/dev/null 2>&1 || true\n'
        "fi\n"
        '"$PY" -m alembic -c alembic.ini check\n'
        'test "$("$PY" -m alembic -c alembic.ini heads | wc -l)" -eq 1\n'
        'if [ -n "${TEST_DATABASE_URL:-}" ] && [ "${TEST_DATABASE_URL}" != "${DATABASE_URL}" ]; then\n'
        '  DATABASE_URL="$TEST_DATABASE_URL" "$PY" -m alembic -c alembic.ini upgrade head\n'
        "fi\n"
    )
    return ["sh", "-c", script]


def has_eslint_setup(frontend_dir: Path) -> bool:
    """Determina si el frontend generado configura e instala ESLint."""
    has_config = any(
        (frontend_dir / config_filename).exists()
        for config_filename in (
            "eslint.config.js",
            "eslint.config.mjs",
            "eslint.config.ts",
            "eslint.config.cjs",
            ".eslintrc.js",
            ".eslintrc.cjs",
            ".eslintrc.json",
            ".eslintrc.yml",
            ".eslintrc",
        )
    )
    if not has_config:
        return False
    if (frontend_dir / "node_modules" / ".bin" / "eslint").exists():
        return True
    pkg_json = frontend_dir / "package.json"
    if pkg_json.exists():
        with contextlib.suppress(Exception):
            pkg_data = json.loads(static_gates.read_generated_text(pkg_json))
            deps = {
                **(pkg_data.get("dependencies") or {}),
                **(pkg_data.get("devDependencies") or {}),
            }
            return "eslint" in deps
    return False


def frontend_dependencies_hash(frontend_dir: Path) -> str:
    """Calcula hash SHA-256 de manifiestos de dependencias frontend."""
    hasher = hashlib.sha256()
    for fname in ("package.json", "bun.lock", "bun.lockb"):
        fpath = frontend_dir / fname
        if fpath.exists():
            hasher.update(fname.encode("utf-8"))
            hasher.update(fpath.read_bytes())
    return hasher.hexdigest()


def frontend_dependencies_current(workspace: Path, frontend_dir: Path) -> bool:
    """Verifica si `node_modules` frontend coincide con `.kosmo/.fe-deps.sha256`."""
    if not (frontend_dir / "node_modules" / ".bin" / "tsc").exists():
        return False
    stamp = workspace / ".kosmo" / ".fe-deps.sha256"
    current_hash = frontend_dependencies_hash(frontend_dir)
    if not stamp.exists():
        if (frontend_dir / "node_modules" / ".bin" / "vite").exists() and (
            (frontend_dir / "bun.lock").exists() or (frontend_dir / "bun.lockb").exists()
        ):
            with contextlib.suppress(OSError):
                stamp.parent.mkdir(parents=True, exist_ok=True)
                stamp.write_text(current_hash, encoding="utf-8")
            return True
        return False
    with contextlib.suppress(OSError):
        return stamp.read_text(encoding="utf-8").strip() == current_hash
    return False


def verification_checks(
    workspace: Path,
    level: str,
    *,
    include_e2e: bool = True,
    allow_missing_frontend_deps: bool = False,
    skip_playwright_smoke: bool = False,
) -> list[tuple[str, str, list[str]]]:
    """Toolchain determinista que el pipeline ejecuta (no confía en el agente)."""
    workspace_python_cmd = resolve_workspace_python_executable(workspace)
    ruff_cmd = build_managed_ruff_command()

    checks: list[tuple[str, str, list[str]]] = []
    backend_dir = workspace / "src" / "backend"
    if (
        allow_missing_frontend_deps
        and (backend_dir / "pyproject.toml").exists()
        and not (backend_dir / ".venv" / "bin" / "python").exists()
    ):
        checks.append(
            (
                "prepare backend",
                "src/backend",
                [
                    "sh",
                    "-c",
                    "uv venv --allow-existing --system-site-packages --python /usr/local/bin/python >/dev/null 2>&1 || true; "
                    "if [ -f uv.lock ]; then uv sync --frozen --offline >/dev/null 2>&1 || true; fi",
                ],
            )
        )
    checks.append(("ruff backend", "src/backend", ruff_cmd))
    frontend_dir = workspace / "src" / "frontend"
    has_frontend_deps = (frontend_dir / "node_modules").exists() or (workspace / ".kosmo" / ".bun-cache").exists()
    run_frontend = not allow_missing_frontend_deps or has_frontend_deps
    if level != "full":
        if run_frontend and (frontend_dir / "package.json").exists():
            checks.append(("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"]))
            if has_eslint_setup(frontend_dir):
                checks.append(("eslint frontend", "src/frontend", ["bunx", "eslint", "."]))
        return checks

    checks.append(("import app", "src/backend", [*workspace_python_cmd, "-c", "from backend.main import app"]))
    if (workspace / "src" / "backend" / "alembic.ini").exists():
        checks.append(
            (
                get_db_target().migration_check_name,
                "src/backend",
                migration_check_command(),
            )
        )
        ruff_migrations_cmd = [*ruff_cmd[:-1], "migrations/versions"] if ruff_cmd and ruff_cmd[-1] == "." else ruff_cmd
        checks.append(("ruff backend (final)", "src/backend", ruff_migrations_cmd))
    checks.append(
        (
            "smoke backend",
            "src/backend",
            [*workspace_python_cmd, "-c", static_gates.backend_startup_health_and_cors_script()],
        )
    )
    if (workspace / "src" / "backend" / "tests").exists():
        checks.append(
            (
                "pytest backend",
                "src/backend",
                [
                    *workspace_python_cmd,
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "--junitxml=../../.kosmo/pytest-report.xml",
                ],
            )
        )
    has_build = False
    if run_frontend and (frontend_dir / "package.json").exists():
        if not frontend_dependencies_current(workspace, frontend_dir):
            checks.append(("prepare frontend", "src/frontend", ["bun", "install", "--offline"]))
        checks.append(("tsc frontend", "src/frontend", ["bunx", "tsc", "--noEmit"]))
        if has_eslint_setup(frontend_dir):
            checks.append(("eslint frontend", "src/frontend", ["bunx", "eslint", "."]))
        frontend_tests = [
            path
            for path in frontend_dir.rglob("*")
            if path.is_file()
            and path.suffix in {".ts", ".tsx"}
            and (".test." in path.name or ".spec." in path.name)
            and "node_modules" not in path.parts
        ]
        if frontend_tests:
            package_json = frontend_dir / "package.json"
            test_script = ""
            if package_json.exists():
                with contextlib.suppress(Exception):
                    test_script = str(
                        json.loads(static_gates.read_generated_text(package_json)).get("scripts", {}).get("test") or ""
                    )
            if "vitest" in test_script.lower():
                test_command = [
                    "bunx",
                    "vitest",
                    "run",
                    "--maxWorkers=2",
                    "--reporter=default",
                    "--reporter=json",
                    "--outputFile=../../.kosmo/vitest-report.json",
                ]
            elif test_script:
                test_command = ["bun", "run", "test"]
            else:
                test_command = ["bun", "test"]
            checks.append(("test frontend", "src/frontend", test_command))

        pkg_json = frontend_dir / "package.json"
        if pkg_json.exists():
            with contextlib.suppress(Exception):
                package_json_data = json.loads(static_gates.read_generated_text(pkg_json))
                has_build = bool(package_json_data.get("scripts", {}).get("build"))
    runner_ready = (
        run_frontend
        and include_e2e
        and (workspace / ".kosmo" / "e2e" / "runner.mjs").exists()
        and (workspace / "src" / "frontend" / "dist" / "index.html").exists()
    )
    has_real_e2e = runner_ready and (workspace / ".kosmo" / "e2e" / "run-real.sh").exists()
    if has_build:
        checks.append(("build frontend", "src/frontend", ["bun", "run", "build"]))
        if not has_real_e2e and not skip_playwright_smoke:
            checks.append(
                (
                    "smoke frontend (playwright)",
                    "src/frontend",
                    ["bun", "-e", frontend_dist_browser_check_script()],
                )
            )
    if has_real_e2e:
        checks.append(("e2e frontend (real)", "src/frontend", ["sh", "../../.kosmo/e2e/run-real.sh"]))
    elif runner_ready:
        checks.append(("e2e frontend", "src/frontend", ["bun", "../../.kosmo/e2e/runner.mjs"]))
    return checks


def build_remediation_prompt(
    task: CodegenTask, problems: list[str], attempt: int = 1, max_attempts: int = 3
) -> str:
    """Generates a targeted remediation prompt for OpenCode to fix verification failures."""
    if len(problems) > 15:
        priority = [
            problem for problem in problems if not problem.startswith(("Tarea incumplida:", "Trazabilidad:"))
        ]
        missing_tasks = [problem for problem in problems if problem.startswith("Tarea incumplida:")]
        missing_trace = [problem for problem in problems if problem.startswith("Trazabilidad:")]
        selected = priority[:12] + missing_tasks[:3] + missing_trace[:6]
        omitted = max(0, len(problems) - len(selected))
        problem_lines = [f"• {verification_issue}" for verification_issue in selected]
        if omitted > 0:
            problem_lines.append(
                f"• ... (+{omitted} additional unimplemented task/traceability items omitted to keep scope focused; resolve the concrete errors, UI parity, and sample tests above first)"
            )
    else:
        problem_lines = [f"• {verification_issue}" for verification_issue in problems]
    formatted_problems = "\n".join(problem_lines)
    module_slug = ArchitectureContract.for_spec(task.spec_name, task.spec_id).module_slug
    lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
    return (
        f"{lang_policy}\n\n"
        f"CRITICAL - AUTOMATED CODE REMEDIATION (Attempt {attempt}/{max_attempts}):\n"
        "The automated verification suite found the following blocking failures:\n\n"
        f"{formatted_problems}\n\n"
        "MANDATORY FIX INSTRUCTIONS:\n"
        "1. If the failure is Playwright / real E2E / blank screen / JS runtime:\n"
        "   - Inspect src/frontend/src/App.tsx and main view components immediately.\n"
        "   - Ensure React components never crash on undefined/loading API data.\n"
        "   - The root component MUST render visible HTML elements inside `#root`.\n"
        "   - If `e2e frontend (real)` fails because the freshly migrated DB is empty (e.g. `/login` redirects to `/setup` or seed records/IDs are missing), you are AUTHORIZED to update `.kosmo/e2e/manifest.json` (keeping flow `id`s required by `quality.json`) to complete `/setup` / login (`@example.com` or `@company.com`, never `.test`/`.local`), log out before switching users (`POST /auth/logout`), wait after submit with `expect_url`/`expect_text` before `goto`, and seed real preconditions via UI or `api` steps (`capture` + `${var}`). NEVER weaken auth or guards in `src/` to pass an E2E flow.\n\n"
        "2. If the failure is API-Frontend Parity:\n"
        "   - The backend exposes routes not consumed or rendered by the frontend.\n"
        f"   - Create the missing views/tables/forms in `src/frontend/src/views/{module_slug}/` (never legacy pages/ or components/).\n"
        "   - Wire requests via `apiRequest` from `@/api/client` and register routes in `App.tsx`.\n\n"
        "3. If the failure is Auth / Security / Passwords:\n"
        "   - Expose a real login endpoint and enforce `password: str = Field(..., min_length=8)` in creation/registration Pydantic schemas.\n"
        "   - Never authorize using `X-Actor-*` headers or `localStorage`.\n\n"
        "4. If the failure is build/compile (frontend) or backend (`import app` / smoke / ruff / pytest):\n"
        "   - Fix the TypeScript/JSX, import, or test errors shown above.\n"
        "   - Ensure `from backend.main import app` and `pytest` pass cleanly.\n\n"
        f"{get_db_target().remediation_migration_hint}"
        "6. Fast scoped local check before replying:\n"
        "   - `.venv` and `node_modules` are already installed in the container: do NOT re-run `uv sync` or `bun install` unless you edited `pyproject.toml` or `package.json`, and run frontend tests via `bun run test` (never raw `vitest`).\n"
        "   - Do NOT waste turns reading `.kosmo/check.py` or `.kosmo/e2e/runner.mjs`; edit the affected files directly and validate once with `python3 .kosmo/check.py --stage all` (plus `ruff`, only failing/module tests, `tsc`, and `bun run build` for modified layers; KOSMO re-runs the full suite in Phase 4).\n"
        "   - Always use relative paths starting with `src/` (never absolute paths).\n"
        "   - You MUST invoke `write`/`edit` tools to fix files on disk; text-only replies are forbidden.\n\n"
        f"{lang_policy}"
    )


def security_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Impide publicar autenticación basada en cabeceras o localStorage del cliente."""
    return static_gates.security_contract_issues(workspace, spec_id)


def auth_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Si se crean credenciales, debe existir un login utilizable."""
    return static_gates.auth_contract_issues(workspace, spec_id)


def quality_contract_issues(workspace: Path, spec_id: str | None) -> list[str]:
    """Gates flexibles derivados del contrato de calidad de la spec."""
    return static_gates.quality_contract_issues(workspace, spec_id)


def is_environment_problem(message: str) -> bool:
    """Distingue fallos de infraestructura de fallos del código generado."""
    text = (message or "").lower()
    markers = (
        "sandbox_unavailable",
        "sandbox_start_failed",
        "sandbox_failed",
        "codegen_host_workspace_root",
        "postgresql de verificación no disponible",
        "sqlite de verificación no disponible",
        "bun is unable to write files to tempdir",
        "erofs",
        "playwright omitido",
        "e2e real requiere playwright",
        "executable doesn't exist",
        "chromium_headless_shell",
        "browser was not found",
        "docker-out-of-docker",
    )
    return any(marker in text for marker in markers)


def missing_spec_tasks(task: CodegenTask) -> list[str]:
    """Devuelve las tareas de `tasks.md` cuyos archivos declarados faltan o están vacíos."""
    if not task.spec_id:
        return []
    spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
    tasks_valid = spec_docs.get("tasks_valid") is not False
    tasks_text = str(spec_docs.get("tasks") or "") if tasks_valid else ""
    if not tasks_text.strip() or not tasks_valid:
        return []
    return verify_task_files(task.workspace_dir, tasks_text)


def build_task_continuation_prompt(
    task: CodegenTask,
    pending_tasks: list[str],
    turn: int = 1,
    max_turns: int = 6,
    batch_size: int = 3,
) -> str:
    """Construye una orden acotada por micro-lote para continuar cuando el agente pausó."""
    lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
    effective_batch = pending_tasks[: max(1, batch_size)]
    remaining_after_batch = max(0, len(pending_tasks) - len(effective_batch))
    pending_bullets = "\n".join(f"- {issue}" for issue in effective_batch)
    contract = ArchitectureContract.for_spec(task.spec_name, task.spec_id)
    deferred_note = (
        f"\n({remaining_after_batch} additional pending task(s) are intentionally deferred to the next turn — focus ONLY on this batch.)\n"
        if remaining_after_batch > 0
        else "\n"
    )
    return (
        f"{lang_policy}\n\n"
        f"INCOMPLETE IMPLEMENTATION — MICRO-BATCH CONTINUATION ({turn}/{max_turns}):\n"
        "Your previous response stopped BEFORE implementing all required tasks on disk.\n"
        "Do NOT repeat existing files and do NOT write plans, refusals, or text-only progress updates—the CLI exits whenever you emit final text without tool calls.\n\n"
        f"IMPLEMENT ONLY THIS FOCUSED BATCH ({len(effective_batch)} of {len(pending_tasks)} remaining):\n"
        f"{pending_bullets}"
        f"{deferred_note}\n"
        "MANDATORY ACTIONS RIGHT NOW:\n"
        "1. Inspect existing files under `src/` so you build directly on what is already on disk.\n"
        f"2. Immediately use `write` / `edit` tools to implement ONLY the {len(effective_batch)} task(s) in this batch "
        f"(wire routers in `main.py` or views under `{contract.frontend_dir}/` + `App.tsx` when included in this batch; never leave dummy `assert True`/placeholder stubs).\n"
        "3. Run a quick syntax/import check on the files you modified and finish once this batch is physically saved on disk.\n"
    )


def hard_verification_blockers(
    fatal_problems: list[str],
    non_blocking_problems: list[str],
) -> list[str]:
    """Filtra fallos estructurales/de compilación o tareas incumplidas que impiden entregar como `Completed`."""
    blockers: list[str] = [
        issue for issue in non_blocking_problems if issue.startswith("Tarea incumplida:")
    ]
    hard_prefixes = (
        "ruff backend",
        "import app",
        "migrations postgres",
        "migrations sqlite",
        "smoke backend",
        "tsc frontend",
        "eslint frontend",
        "vite build",
        "build frontend",
        "El contrato técnico",
    )
    for issue in fatal_problems:
        if issue.startswith(hard_prefixes) or "no se encontraron archivos" in issue.lower():
            blockers.append(issue)
    return blockers


def collect_static_and_contract_issues(
    task: CodegenTask,
    emit_event: Callable[[CodegenTask, CodegenEvent], CodegenEvent | None] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Separa fallos estructurales de hallazgos de calidad/contrato no bloqueantes al publicar."""
    workspace_dir = task.workspace_dir
    structural: list[str] = list(deploy_contract_fatal(workspace_dir))
    non_blocking: list[str] = []
    warnings: list[str] = list(deploy_contract_warnings(workspace_dir))

    if task.spec_id and getattr(task, "is_regeneration", False):
        non_blocking.extend(
            f"Tarea incumplida: {issue}"
            for issue in static_gates._regeneration_plan_traceability_issues(workspace_dir)
        )
        specs_to_trace = list(
            dict.fromkeys(
                sid
                for sid in [*(getattr(task, "regeneration_changed_spec_ids", None) or []), task.spec_id]
                if sid
            )
        )
        for trace_sid in specs_to_trace:
            sid_docs = task.documents.get("specs", {}).get(trace_sid, {})
            technical_raw = str(sid_docs.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
            if not technical_raw:
                continue
            try:
                technical_value = json.loads(technical_raw)
                trace = build_traceability(
                    workspace_dir,
                    technical_value,
                    "",
                    require_tasks=False,
                )
                if trace_sid == task.spec_id:
                    telemetry_and_persistence.persist_traceability(task, technical_value, trace)
                for issue in trace.issues:
                    non_blocking.append(f"Trazabilidad ({trace_sid}): {issue}")
            except (TypeError, ValueError, json.JSONDecodeError):
                structural.append(f"El contrato técnico oculto de {trace_sid} no es un JSON válido.")
    elif task.spec_id:
        spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
        tasks_valid = spec_docs.get("tasks_valid") is not False
        tasks_text = str(spec_docs.get("tasks") or "") if tasks_valid else ""
        if tasks_text and tasks_valid:
            task_issues = verify_task_files(workspace_dir, tasks_text)
            non_blocking.extend(f"Tarea incumplida: {issue}" for issue in task_issues)

        technical_raw = str(spec_docs.get(TECHNICAL_REQUIREMENTS_DOC_KEY) or "")
        if technical_raw:
            try:
                technical_value = json.loads(technical_raw)
                trace = build_traceability(workspace_dir, technical_value, tasks_text)
                telemetry_and_persistence.persist_traceability(task, technical_value, trace)
                has_tasks = bool((tasks_text or "").strip())
                for issue in trace.issues:
                    if not has_tasks and issue.endswith("sin tarea asociada"):
                        warnings.append(f"Trazabilidad: {issue}")
                    else:
                        non_blocking.append(f"Trazabilidad: {issue}")
            except (TypeError, ValueError, json.JSONDecodeError):
                structural.append("El contrato técnico oculto no es un JSON válido.")

    quality_issues = quality_contract_issues(workspace_dir, task.spec_id)
    for issue in quality_issues:
        if emit_event is not None:
            emit_event(task, event("text", text=f"▲ Calidad: {issue}"))
    non_blocking.extend(quality_issues)

    security_issues = security_contract_issues(workspace_dir, task.spec_id)
    for issue in security_issues:
        if emit_event is not None:
            emit_event(task, event("text", text=f"▲ Seguridad: {issue}"))
    non_blocking.extend(security_issues)

    auth_issues = auth_contract_issues(workspace_dir, task.spec_id)
    for issue in auth_issues:
        if emit_event is not None:
            emit_event(task, event("text", text=f"▲ Autenticación: {issue}"))
    non_blocking.extend(auth_issues)

    non_blocking.extend(check_spec_implementation(task))
    return structural, non_blocking, warnings


async def execute_checks_in_sandbox(
    task: CodegenTask,
    verifier: SandboxVerifier,
    checks: list[tuple[str, str, list[str]]],
    fatal_problems: list[str],
    warnings: list[str],
    *,
    fail_fast: bool = True,
    emit_event: Callable[[CodegenTask, CodegenEvent], CodegenEvent | None] | None = None,
) -> bool:
    """Ejecuta una lista de checks dentro del mismo SandboxVerifier. Devuelve migration_guard_checked."""
    workspace_dir = task.workspace_dir
    loop = asyncio.get_running_loop()
    migration_guard_checked = False
    blocking_names = {
        "import app",
        "smoke backend",
        "build frontend",
        "smoke frontend (playwright)",
        "e2e frontend",
        "e2e frontend (real)",
        "ruff backend",
        "ruff backend (final)",
        "tsc frontend",
        "eslint frontend",
        "migrations postgres",
        "migrations sqlite",
        "pytest backend",
        "test frontend",
    }
    for name, cwd_rel, check_command in checks:
        if task.cancel_requested:
            break
        if (
            task.level != "full"
            and name in ("tsc frontend", "eslint frontend")
            and not (workspace_dir / "src" / "frontend" / "node_modules").exists()
        ):
            if emit_event is not None:
                emit_event(
                    task,
                    event("text", text=f"[INFO] {name}: omitido (node_modules no instalado en nivel {task.level})"),
                )
            continue
        if emit_event is not None:
            emit_event(task, status_event("verifying", name))
        check_started = time.monotonic()
        check_passed, check_output = await loop.run_in_executor(None, verifier.run_check, name, cwd_rel, check_command)
        logger.info(
            "[codegen] verificación %s: %.2fs (%s)",
            name,
            time.monotonic() - check_started,
            "ok" if check_passed else "falló",
        )
        if check_passed and name == "prepare frontend":
            with contextlib.suppress(OSError):
                stamp = workspace_dir / ".kosmo" / ".fe-deps.sha256"
                stamp.parent.mkdir(parents=True, exist_ok=True)
                stamp.write_text(
                    frontend_dependencies_hash(workspace_dir / "src" / "frontend"),
                    encoding="utf-8",
                )
        if check_passed and name in {"migrations postgres", "migrations sqlite"}:
            guard_issues = migration_guard(workspace_dir)
            migration_guard_checked = True
            if guard_issues:
                fatal_problems.extend(guard_issues)
                if fail_fast:
                    break
        if not check_passed:
            if check_output:
                tail = check_output[-800:].strip()
                if len(check_output) > 800 and "\n" in tail:
                    tail = tail.split("\n", 1)[1].strip() or tail
            else:
                tail = "Error desconocido"
            if name in blocking_names:
                fatal_problems.append(f"{name} falló:\n{tail}")
                if fail_fast:
                    break
            else:
                warnings.append(f"{name}: {tail}")
                if emit_event is not None:
                    emit_event(
                        task,
                        event("text", text=f"▲ {name}: observaciones de verificación (no bloqueante)\n{check_output}"),
                    )
        elif check_output and "omitido" in check_output and emit_event is not None:
            emit_event(task, event("text", text=f"[INFO] {check_output}"))
    return migration_guard_checked


async def run_verification_and_collect_issues(
    task: CodegenTask,
    *,
    include_e2e: bool = True,
    run_static_checks: bool = True,
    only_e2e: bool = False,
    skip_backend: bool = False,
    fail_fast: bool = True,
    treat_non_blocking_as_warnings: bool = False,
    non_blocking_out: list[str] | None = None,
    db_sandbox: DatabaseSandbox | None = None,
    requirements_audit_runner: Callable[[], list[str]] | None = None,
    audit_out: dict[str, Any] | None = None,
    emit_event: Callable[[CodegenTask, CodegenEvent], CodegenEvent | None] | None = None,
    active_verifiers: dict[str, SandboxVerifier] | None = None,
) -> tuple[list[str], list[str]]:
    """Ejecuta verificaciones estáticas y toda la toolchain en 1 DatabaseSandbox + 1 SandboxVerifier."""
    workspace_dir = task.workspace_dir
    _remove_symlinks(workspace_dir)
    (workspace_dir / ".kosmo").mkdir(parents=True, exist_ok=True)
    if not only_e2e:
        if not skip_backend:
            (workspace_dir / ".kosmo" / "pytest-report.xml").unlink(missing_ok=True)
        (workspace_dir / ".kosmo" / "vitest-report.json").unlink(missing_ok=True)
    fatal_problems: list[str] = []
    warnings: list[str] = []

    if run_static_checks:
        structural, non_blocking, static_warnings = collect_static_and_contract_issues(task, emit_event=emit_event)
        fatal_problems.extend(structural)
        if non_blocking_out is not None:
            non_blocking_out.extend(non_blocking)
        if not treat_non_blocking_as_warnings:
            fatal_problems.extend(non_blocking)
        warnings.extend(static_warnings)

        if structural and fail_fast:
            return fatal_problems, warnings

    will_run_real_e2e = (
        include_e2e
        and not only_e2e
        and (workspace_dir / ".kosmo" / "e2e" / "runner.mjs").exists()
        and (workspace_dir / ".kosmo" / "e2e" / "run-real.sh").exists()
    )
    stage1_checks = verification_checks(
        workspace_dir,
        task.level,
        include_e2e=False,
        allow_missing_frontend_deps=task.publish_only,
        skip_playwright_smoke=will_run_real_e2e,
    )
    if only_e2e:
        stage1_checks = [
            check
            for check in verification_checks(
                workspace_dir,
                task.level,
                include_e2e=True,
                allow_missing_frontend_deps=task.publish_only,
            )
            if "e2e frontend" in check[0]
        ]
    elif skip_backend:
        stage1_checks = [check for check in stage1_checks if check[1] != "src/backend"]

    owns_db_sandbox = False
    db_sandbox_failed = False
    verifier = None
    audit_task: asyncio.Task[list[str]] | None = None
    try:
        if (workspace_dir / "src" / "backend" / "alembic.ini").exists():
            if db_sandbox is not None:
                await asyncio.to_thread(db_sandbox.reset_verify_database)
            else:
                db_sandbox = create_db_sandbox(task)
                owns_db_sandbox = True
                try:
                    await asyncio.to_thread(db_sandbox.start)
                except Exception as exc:
                    db_label = "PostgreSQL" if isinstance(db_sandbox, PostgresSandbox) else "SQLite"
                    fatal_problems.append(f"{db_label} de verificación no disponible: {exc}")
                    await asyncio.to_thread(db_sandbox.close)
                    db_sandbox = None
                    db_sandbox_failed = True
        if db_sandbox_failed:
            stage1_checks = [
                check
                for check in stage1_checks
                if check[0] not in {"migrations postgres", "migrations sqlite", "e2e frontend (real)"}
            ]
            if not stage1_checks:
                return fatal_problems, warnings
        if db_sandbox is not None and db_sandbox.dev_database_url and not only_e2e and not skip_backend:
            await asyncio.to_thread(db_sandbox.reset_dev_database)
        verifier_env = None
        if db_sandbox is not None:
            ran_migrations_in_pass = (
                not only_e2e
                and not skip_backend
                and (workspace_dir / "src" / "backend" / "alembic.ini").exists()
            )
            verifier_env = {
                "DATABASE_URL": db_sandbox.database_url,
                "KOSMO_E2E_RESET_DB": "0" if ran_migrations_in_pass else "1",
            }
            if db_sandbox.dev_database_url:
                verifier_env["TEST_DATABASE_URL"] = db_sandbox.dev_database_url
        verifier = SandboxVerifier(
            task,
            network_name=db_sandbox.network_name if db_sandbox else None,
            extra_environment=verifier_env,
        )
        try:
            await asyncio.to_thread(verifier.start)
            if active_verifiers is not None:
                active_verifiers[task.run_id] = verifier
        except Exception as exc:
            fatal_problems.append(f"sandbox_unavailable: {exc}")
            return fatal_problems, warnings

        if only_e2e:
            migration_guard_checked = await execute_checks_in_sandbox(
                task,
                verifier,
                stage1_checks,
                fatal_problems,
                warnings,
                fail_fast=fail_fast,
                emit_event=emit_event,
            )
        else:
            prefix_names = {"prepare backend", "ruff backend", "import app"}
            prefix_checks = [check_entry for check_entry in stage1_checks if check_entry[0] in prefix_names]
            backend_checks = [
                check_entry
                for check_entry in stage1_checks
                if check_entry[0] not in prefix_names and check_entry[1] == "src/backend"
            ]
            frontend_checks = [
                check_entry
                for check_entry in stage1_checks
                if check_entry[0] not in prefix_names and check_entry[1] != "src/backend"
            ]

            pre_prefix_fatal_count = len(fatal_problems)
            migration_guard_checked = await execute_checks_in_sandbox(
                task,
                verifier,
                prefix_checks,
                fatal_problems,
                warnings,
                fail_fast=fail_fast,
                emit_event=emit_event,
            )
            prefix_failed = len(fatal_problems) > pre_prefix_fatal_count
            if prefix_failed and fail_fast:
                _remove_symlinks(workspace_dir)
                return fatal_problems, warnings

            if requirements_audit_runner is not None and not prefix_failed:
                audit_task = asyncio.create_task(asyncio.to_thread(requirements_audit_runner))

            backend_fatal_issues: list[str] = []
            backend_warnings: list[str] = []
            frontend_fatal_issues: list[str] = []
            frontend_warnings: list[str] = []

            async def _run_backend_branch() -> bool:
                if not backend_checks:
                    return False
                return await execute_checks_in_sandbox(
                    task,
                    verifier,
                    backend_checks,
                    backend_fatal_issues,
                    backend_warnings,
                    fail_fast=fail_fast,
                    emit_event=emit_event,
                )

            async def _run_frontend_branch() -> bool:
                if not frontend_checks:
                    return False
                return await execute_checks_in_sandbox(
                    task,
                    verifier,
                    frontend_checks,
                    frontend_fatal_issues,
                    frontend_warnings,
                    fail_fast=fail_fast,
                    emit_event=emit_event,
                )

            backend_migration_guard_checked, _ = await asyncio.gather(
                _run_backend_branch(),
                _run_frontend_branch(),
            )
            migration_guard_checked = migration_guard_checked or backend_migration_guard_checked
            fatal_problems.extend(backend_fatal_issues)
            fatal_problems.extend(frontend_fatal_issues)
            warnings.extend(backend_warnings)
            warnings.extend(frontend_warnings)

            if not fatal_problems and include_e2e:
                e2e_checks = [
                    check
                    for check in verification_checks(
                        workspace_dir,
                        task.level,
                        include_e2e=True,
                        allow_missing_frontend_deps=task.publish_only,
                    )
                    if "e2e frontend" in check[0]
                ]
                if e2e_checks:
                    await execute_checks_in_sandbox(
                        task,
                        verifier,
                        e2e_checks,
                        fatal_problems,
                        warnings,
                        fail_fast=fail_fast,
                        emit_event=emit_event,
                    )

        _remove_symlinks(workspace_dir)
        if not only_e2e and not migration_guard_checked:
            fatal_problems.extend(migration_guard(workspace_dir))
        if not only_e2e and not fatal_problems and task.spec_id:
            tech_raw = str(
                task.documents.get("specs", {}).get(task.spec_id, {}).get(TECHNICAL_REQUIREMENTS_DOC_KEY) or ""
            )
            if tech_raw:
                with contextlib.suppress(ValueError, TypeError, json.JSONDecodeError):
                    fatal_problems.extend(verify_executed_tests(workspace_dir, json.loads(tech_raw)))

        if not only_e2e and audit_task is not None:
            joined_fatal = "\n".join(fatal_problems)
            blocked_audit = any(
                migration_or_boot_check in joined_fatal
                for migration_or_boot_check in (
                    "ruff backend",
                    "import app",
                    "migrations postgres",
                    "migrations sqlite",
                    "sandbox_unavailable",
                    "PostgreSQL de verificación",
                    "SQLite de verificación",
                )
            )
            if blocked_audit:
                audit_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await audit_task
            else:
                audit_gaps = await audit_task
                if audit_out is not None:
                    audit_out["reviewed"] = True
                    audit_out["gaps"] = audit_gaps
    finally:
        if audit_task is not None and not audit_task.done():
            audit_task.cancel()
        _remove_symlinks(workspace_dir)
        if active_verifiers is not None:
            active_verifiers.pop(task.run_id, None)
        if verifier is not None:
            await asyncio.to_thread(verifier.close)
        if owns_db_sandbox and db_sandbox is not None:
            await asyncio.to_thread(db_sandbox.close)

    return fatal_problems, warnings


async def verify_artifact_contract(
    task: CodegenTask,
    *,
    emit_event: Callable[[CodegenTask, CodegenEvent], CodegenEvent | None] | None = None,
    active_verifiers: dict[str, SandboxVerifier] | None = None,
) -> None:
    """Hard gates post-agente: solo lo ESTRUCTURAL bloquea el push."""
    fatal_problems, warnings = await run_verification_and_collect_issues(
        task,
        treat_non_blocking_as_warnings=True,
        emit_event=emit_event,
        active_verifiers=active_verifiers,
    )
    for warning in warnings:
        if emit_event is not None:
            emit_event(task, event("text", text=f"▲ Advertencia de despliegue: {warning}"))
    if fatal_problems:
        raise CodegenError(
            "deploy_check_failed",
            "Contrato de despliegue o verificación violado: " + " | ".join(fatal_problems[:6]),
        )
