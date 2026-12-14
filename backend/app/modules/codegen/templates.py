"""Generación del workspace por proyecto: AGENTS.md, opencode.json, specs/, .gitignore, README,
render.yaml y Dockerfile.

TemplateWriter + Simple Factories:
  - level_config(level): VerificationLevel → opencode.json (static-pure/static-lint/full)
  - STACK_REGISTRY + stack_config(stack): stack objetivo → render.yaml + Dockerfile +
    reglas de deploy-readiness para el prompt. El módulo deployments es AGNÓSTICO al
    stack (solo sincroniza el render.yaml con la API de Render): añadir un stack nuevo
    = añadir una entrada al registro, sin tocar deployments/frontend.
"""
from __future__ import annotations

import contextlib
import html
import json
import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.render_naming import (
    build_render_subdomain_prefix as _build_render_subdomain_prefix,
)
from app.modules.codegen.alembic_templates import (
    ALEMBIC_ENV,
    ALEMBIC_INI,
    DATABASE_PY,
    SCRIPT_PY_MAKO,
)
from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.db_profiles import get_db_target, ui_language_policy
from app.modules.codegen.project_context import build_project_context
from app.modules.codegen.regeneration_changes import format_regeneration_changes_for_prompt
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.technical_requirements import (
    render_markdown as render_technical_requirements,
)
from app.modules.projects.specs_repository_layout import (
    PROJECT_ROOT_SPEC_FILES,
    SPEC_DIRECTORY_FILES,
    build_specs_manifest_payload,
)

_SYMLINK_SKIP_DIRS = frozenset({"node_modules", ".venv", ".git", "__pycache__"})


def _remove_symlinks(root: Path) -> None:
    """Remove symlinks from an untrusted workspace before KOSMO writes into it.

    Prunes vendor/env directories (node_modules, .venv, .git) after checking that
    the directory entry itself is not a symlink, so toolchains like `.bin/*` and
    `.venv/bin/python` remain intact across verification and remediation passes.
    """
    if not root.exists():
        return
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        kept_dirs: list[str] = []
        for name in dirs:
            candidate = current_path / name
            if candidate.is_symlink():
                candidate.unlink(missing_ok=True)
                continue
            if name in _SYMLINK_SKIP_DIRS:
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in files:
            candidate = current_path / name
            if candidate.is_symlink():
                candidate.unlink(missing_ok=True)

LINT_ALLOWLIST = [
    "ruff check *",
    "cd src/backend && *ruff check *",
    "tsc --noEmit*",
    "bunx tsc --noEmit*",
    "cd src/frontend && *tsc --noEmit*",
    "eslint*",
    "bunx eslint*",
    "cd src/frontend && *eslint*",
    "pyright*",
    "cd src/backend && *pyright*",
    "python -m py_compile *",
    "python3 -m py_compile *",
    "python -m compileall *",
    "python3 -m compileall *",
    "cd src/backend && python* -m py_compile *",
    "cd src/backend && python* -m compileall *",
]

LEVELS = ("static-pure", "static-lint", "full")


def _deploy_rules_fastapi_react() -> str:
    target = get_db_target()
    return (
        "DEPLOYMENT RULES (Render-deployable code):\n"
        f"{target.deploy_rule_persistence}\n"
        "2. backend/main.py: CORSMiddleware is MANDATORY. Keep allow_origins from BACKEND_CORS_ORIGINS and allow_credentials=True (never use wildcard allow_origin_regex such as https://.*\\.onrender\\.com with allow_credentials=True). "
        "NEVER remove or comment out CORS middleware when registering routers.\n"
        "3. backend/main.py: GET /health endpoint returning {\"status\": \"ok\"} (Render health check).\n"
        "4. frontend: STRICTLY FORBIDDEN to use 'http://localhost' or 'http://127.0.0.1' in components, hooks, or pages. "
        "In production (Render) the frontend runs in the user's browser and cannot reach localhost.\n"
        "5. frontend/src/api/client.ts: EVERY backend request MUST import and use `apiRequest` from `src/api/client.ts` "
        "(or `@/api/client`). apiRequest normalizes URLs, handles VITE_API_URL, and absorbs Render cold-start retries.\n"
        "6. backend: Register every functional module router in main.py with prefix `/api/{module}`.\n"
        "7. Backend Python package MUST be importable as `backend.main` (src/backend/backend/ with __init__.py and main.py) — "
        "the canonical Dockerfile runs migrations and `uvicorn backend.main:app`. Do NOT use other package names.\n"
        "8. Frontend build MUST output dist/ via `bun run build` (matches staticPublishPath).\n"
        "9. All frontend navigation uses react-router Link/useNavigate: FORBIDDEN <a href> or window.location.\n"
        "10. SECRET_KEY (if backend signs tokens/encrypts): read from env SECRET_KEY; no weak hardcoded default in production.\n"
        "11. Visible app title/brand MUST use the PROJECT NAME (not the spec domain).\n"
        "12. FORBIDDEN to modify render.yaml or Dockerfile (managed by KOSMO and validated before push).\n"
        "13. FORBIDDEN to use Base.metadata.create_all as a production strategy. Schema is created and evolved via versioned Alembic migrations.\n"
        "14. Generated project includes `src/backend/alembic.ini` and `src/backend/migrations/`. Do not delete them or edit prior migrations; KOSMO runs `alembic revision --autogenerate` after the agent.\n"
        f"{target.deploy_rules_closing}"
    )


def _dockerfile_fastapi_react() -> str:
    target = get_db_target()
    return (
        "FROM python:3.12-slim\n\n"
        "WORKDIR /app\n\n"
        "# Instalar dependencias primero en capa cacheable antes de copiar el código fuente\n"
        "COPY src/backend/pyproject.toml ./backend/pyproject.toml\n"
        "RUN mkdir -p ./backend/backend \\\n"
        "    && touch ./backend/backend/__init__.py \\\n"
        "    && pip install --no-cache-dir ./backend \\\n"
        "    && rm -rf ./backend/backend\n\n"
        "COPY src/backend ./backend\n"
        "RUN pip install --no-cache-dir --no-deps ./backend\n\n"
        "EXPOSE 8000\n"
        f"{target.dockerfile_cmd}"
    )


def _dockerignore_fastapi_react() -> str:
    return (
        ".git/\n"
        ".github/\n"
        ".kosmo/\n"
        ".opencode/\n"
        "specs/\n"
        "src/frontend/\n"
        "src/backend/.venv/\n"
        "src/backend/tests/\n"
        "**/__pycache__/\n"
        "**/*.pyc\n"
        ".pytest_cache/\n"
        ".ruff_cache/\n"
        "*.db\n"
        "*.sqlite*\n"
        ".env\n"
        ".env.*\n"
    )


AUTOMATIC_RENDER_BLUEPRINT = "render.automatic.yaml"


def _render_yaml_fastapi_react(slug: str, *, engine: str | None = None, legacy: bool = False) -> str:
    target = get_db_target(engine)
    autodeploy = "" if legacy else "    autoDeployTrigger: commit\n"
    frontend_build = (
        "    rootDir: src/frontend\n"
        "    buildCommand: bun install && bun run build\n"
        "    staticPublishPath: ./dist\n"
        if legacy else
        "    buildCommand: cd src/frontend && bun install && bun run build\n"
        "    staticPublishPath: ./src/frontend/dist\n"
    )
    return (
        "# Blueprint de Render generado por KOSMO (NO modificar manualmente).\n"
        "# Los nombres de servicio son deterministas: {slug}-api / {slug}-web\n"
        "# -> URLs https://{slug}-api.onrender.com y https://{slug}-web.onrender.com\n"
        f"{target.render_yaml_header_note()}"
        f"{target.render_yaml_databases_block(slug)}"
        "services:\n"
        "  - type: web\n"
        f"    name: {slug}-api\n"
        "    runtime: docker\n"
        "    dockerfilePath: ./Dockerfile\n"
        "    plan: free\n"
        f"{autodeploy}"
        "    healthCheckPath: /health\n"
        "    envVars:\n"
        f"{target.render_yaml_database_env(slug)}"
        "      - key: BACKEND_CORS_ORIGINS\n"
        f"        value: https://{slug}-web.onrender.com,http://localhost:5173,http://localhost:3000\n"
        "      - key: PYTHON_VERSION\n"
        "        value: 3.12.0\n"
        "      - key: ENVIRONMENT\n"
        "        value: production\n"
        "      - key: SECRET_KEY\n"
        "        generateValue: true\n"
        "  - type: web\n"
        f"    name: {slug}-web\n"
        "    runtime: static\n"
        f"{frontend_build}"
        f"{autodeploy}"
        "    routes:\n"
        "      - type: rewrite\n"
        "        source: /api/*\n"
        f"        destination: https://{slug}-api.onrender.com/api/*\n"
        "      - type: rewrite\n"
        "        source: /*\n"
        "        destination: /index.html\n"
        "    envVars:\n"
        "      - key: VITE_API_URL\n"
        "        value: /api\n"
    )


STACK_REGISTRY: dict[str, dict[str, Any]] = {
    "fastapi-react": {
        "label": "FastAPI + React (Vite)",
        "display_name": "FastAPI + React (Vite)",
        "frontend_runtime": "React 18 · Vite 5 · TypeScript · Tailwind 3",
        "backend_runtime": "FastAPI · Python 3.12 · SQLAlchemy 2.x",
        "deploy_rules": _deploy_rules_fastapi_react,
        "render_yaml": _render_yaml_fastapi_react,
        "dockerfile": _dockerfile_fastapi_react,
    },
}


def stack_config(stack: str) -> dict[str, Any]:
    """Simple Factory: stack id → configuración de despliegue (render.yaml/Dockerfile/reglas).

    Stack desconocido → fallback al default (fastapi-react). Añadir soporte a otro stack
    = añadir una entrada a STACK_REGISTRY: el resto del sistema no cambia.
    """
    return STACK_REGISTRY.get(stack) or STACK_REGISTRY["fastapi-react"]


def render_yaml_for(stack: str, slug: str, *, engine: str | None = None, legacy: bool = False) -> str:
    fn: Callable[..., str] = stack_config(stack)["render_yaml"]
    return fn(slug, engine=engine, legacy=legacy)


def automatic_render_slug(slug: str, project_id: str) -> str:
    # Render requires globally unique subdomains for the same-origin API rewrite.
    return f"{slug[:18].rstrip('-')}-{project_id.replace('-', '')[:16]}"


def automatic_render_yaml(slug: str, project_id: str, engine: str | None = None) -> str:
    return _render_yaml_fastapi_react(automatic_render_slug(slug, project_id), engine=engine)


def dockerfile_for(stack: str) -> str:
    fn: Callable[[], str] = stack_config(stack)["dockerfile"]
    return fn()


def deploy_rules_for(stack: str) -> str:
    rules = stack_config(stack)["deploy_rules"]
    return str(rules() if callable(rules) else rules)


def level_config(level: str) -> dict[str, Any]:
    """Simple Factory: VerificationLevel → template de opencode.json."""
    if level not in LEVELS:
        level = "full"

    permission: dict[str, Any] = {
        "question": "deny",       # único hang real en headless
        "doom_loop": "deny",      # falla rápido en vez de preguntar
        "edit": "allow",
        "todowrite": "allow",
        "webfetch": "allow",
        "websearch": "allow",
        # Skills (frontend/design/testing) cargan sin prompt: ver skills/NOTICE.md
        "skill": {"*": "allow"},
    }

    tools: dict[str, Any] = {}

    if level == "static-pure":
        tools["bash"] = False
    elif level == "static-lint":
        bash_rules: dict[str, str] = {"*": "deny"}
        for cmd in LINT_ALLOWLIST:
            bash_rules[cmd] = "allow"
        permission["bash"] = bash_rules
    # full: sin reglas de bash → --auto permite todo (installs/tests/servidores)

    return {"permission": permission, "tools": tools}


def _manifest(specs: list[dict[str, Any]], implemented_spec_ids: set[str] | None = None) -> dict[str, Any]:
    return build_specs_manifest_payload(specs, implemented_spec_ids)


def write_manifest(
    workspace: Path,
    task: CodegenTask,
    implemented_spec_ids: set[str] | None = None,
) -> None:
    """Escribe el manifiesto de specs con el estado de implementación explícito."""
    specs_dir = workspace / "specs" / "project"
    specs_dir.mkdir(parents=True, exist_ok=True)
    implemented = implemented_spec_ids if implemented_spec_ids is not None else task.implemented_spec_ids
    (specs_dir / "manifest.json").write_text(
        json.dumps(_manifest(task.specs, implemented), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def verification_rules(level: str) -> str:
    """Generated code verification instructions by level (without starting servers)."""
    if level == "static-pure":
        return (
            "VERIFICATION (static-pure):\n"
            "Do not run shell commands. Review your code carefully for syntax errors, "
            "broken imports, and consistency with the spec contracts."
        )

    if level == "static-lint":
        return (
            "VERIFICATION (static-lint):\n"
            "1. Only linters/static checks are allowed in bash: `cd src/backend && ruff check .`, "
            "`cd src/frontend && bunx tsc --noEmit`, `python3 -m py_compile ...` / `python3 -m compileall src/backend`.\n"
            "2. Do NOT run `uv sync`, `pytest`, `bun run build`, or start servers.\n"
            "3. Review contracts and imports and fix any lint or type errors."
        )

    rules = [
        "FAST INCREMENTAL VERIFICATION (layer by layer, no redundant reads or re-runs):",
        "0. FORBIDDEN to read `.kosmo/check.py`, `.kosmo/e2e/runner.mjs`, `.kosmo/e2e/run-real.sh`, or base scaffold files (`database.py`, `alembic.ini`, `migrations/env.py`, `pyproject.toml`, `vite.config.ts`, `tsconfig.json`, `vitest.config.ts`, `package.json`, `render.yaml`, `Dockerfile`) unless a build fails; NEVER run `find` without excluding `.kosmo`/`.venv`/`node_modules`, and NEVER write manual Playwright/Chromium/proxy scripts or `alembic`/`Base.metadata` inspection commands in bash (KOSMO runs migrations, smoke, and real E2E after your turn). Read `specs/` and `.kosmo/e2e/manifest.json` once and start writing independent files in parallel batches.",
        "   - `.kosmo/check.py` summary: `--stage schemas` validates password `min_length>=8`, ORM `String(N)` >= max regex, and canonical routes; `--stage backend` validates `/health`, CORS, symmetric auth `Depends` on sibling routes, zero `X-Actor-*`, no auto `/auth/dev-session` fallback when real login exists, and traceability; `--stage frontend` validates `VITE_API_URL`, zero `localhost`, API-UI parity, and E2E manifest `data-testid`/`name=` selectors.",
        "   - Group backend tests into **2 to 4 files** using `@pytest.mark.parametrize` and frontend tests into **1 to 2 `*.test.tsx` files**. Do NOT create a duplicate `e2e-manifest.json` inside `src/frontend/`; the only executed E2E manifest is `.kosmo/e2e/manifest.json`.",
        "   - Layer 1 (models.py + schemas.py): `cd src/backend && uv sync && uv run python -c \"import backend.<slug>.models, backend.<slug>.schemas\"` then `python3 .kosmo/check.py --stage schemas` from workspace root.",
        f"   - Layer 2 (services.py + routes.py + tests): run `uv run ruff check . && uv run python -m compileall backend && uv run python -c \"from backend.main import app\"` and ONLY this spec's new tests (`uv run pytest <module_test_files> -q`, plus other module tests only if you edited their code), then `python3 .kosmo/check.py --stage backend` from root. Do NOT waste turns running the full historical suite inside OpenCode: KOSMO Phase 4 runs the full regression suite on {get_db_target().label} right after your turn.\n"
        "   - Layer 3 (React views + App.tsx + tests): `cd src/frontend && bun install && bunx tsc --noEmit && bunx vitest run src/views/<module_slug>/ && bun run build` (use `bun run test` on the initial spec or if you modified prior views; `bunx eslint .` ONLY if eslint config exists) then `python3 .kosmo/check.py --stage frontend` from root.",
        "   - Layer 4 (single final check without repeating full suites or scripting E2E): run `python3 .kosmo/check.py --stage all` from root; only re-run `ruff`/module tests/`tsc`/`build` if you edited files after Layer 2 or 3.",
        "1. Install dependencies: uv sync (backend) and bun install (frontend, if applicable).",
        "2. Static checks (always using project venv, never system Python):",
        '   - backend: uv run python -m compileall backend && uv run python -c "from backend.main import app"',
        "   - backend: uv run ruff check .",
        "   - frontend: bunx tsc --noEmit (and bunx eslint . only if eslint config exists).",
    ]
    if level == "full":
        rules += [
            "3. Dynamic tests (no dev server): run only the current module tests via `uv run pytest <module_test_files> -q` and `bunx vitest run src/views/<module_slug>/` (or `bun run test` on initial spec); KOSMO runs the full incremental regression in Phase 4. "
            "Use `@pytest.mark.parametrize` for equivalent cases (e.g. suspended vs deactivated account) while keeping all required `test_...` names from the contract.",
            "4. Production build: bun run build (validates bundling without dev server).",
            "5. STRICTLY FORBIDDEN to start background servers (uvicorn &, vite dev, fastapi dev, python -m http.server): validate endpoints with TestClient/httpx in pytest. "
            f"Do NOT run `--stage smoke`: KOSMO executes smoke, {get_db_target().label} migrations, and real E2E in an isolated container after your turn.",
            "6. SKILLS: if `skill` fails with permission errors (`tar`), do NOT retry or waste turns reading them; key rules from `kosmo-self-review`, `backend-security`, `frontend-design`, and `systematic-debugging` are already included above.",
        ]
    else:
        rules.append("3. FORBIDDEN to start servers or execute the app.")
    db_target = get_db_target()
    rules.append(
        "7. MIGRATIONS & DB: do not write manual migrations or edit existing migrations; do not run temporary `alembic revision/upgrade/downgrade`. "
        f"KOSMO runs `alembic` and full {db_target.label} verification at the end. "
        "In `src/backend/tests/conftest.py`, read `TEST_DATABASE_URL`, `DATABASE_URL`, or `KOSMO_POSTGRES_DEV_URL` via `os.environ.get(...)` "
        "(never overwrite unconditionally; fall back to an isolated `tempfile` SQLite file only when unset), set `os.environ.setdefault('TESTING', '1')` before importing the app "
        "(so `scrypt` uses `N=2**10` in tests while keeping `N=2**14` in production), include a session-scoped autouse fixture "
        "`@pytest.fixture(scope='session', autouse=True)` that runs `Base.metadata.create_all(bind=engine)` if tables are missing "
        "on startup and `Base.metadata.drop_all(bind=engine)` on teardown (the `create_all` ban applies only to production code in `src/backend/backend/`, never `tests/conftest.py`), "
        "and clean between tests using the active engine's strategy (`DELETE` in reverse `sorted_tables` order for SQLite, or `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` for PostgreSQL)."
    )
    if db_target.engine_id == "sqlite":
        rules.append(
            "8. DATABASE: use the SQLite engine configured by `DATABASE_URL`; "
            "do not leave verification `.db` files in the repository."
        )
    else:
        rules.append(
            "8. DATABASE: never run migrations against SQLite or create `app.db` as a verification database."
        )
    rules.append(
        "9. MULTI-MODULE COHERENCE (`shared/`): on backend reuse the single audit/denied-access table and "
        "extend permissions in the base RBAC (`roles.permisos` / `requerir_permiso`) instead of duplicating tables per module; "
        "in cross-module composite operations call `db.flush()` in sub-services and a single `db.commit()` in the orchestrator "
        "with canonical lock ordering (`with_for_update()`); never use `assert` in `services.py` (use explicit validation + `HTTPException`). "
        "On frontend centralize error helpers and role guards (`data-testid=\"access-denied\"` + link `\"/\"`) in `src/frontend/src/shared/`, "
        "never leave permanent `blocked=true` state on `409`/`422`, guard secondary role-restricted calls in shared panels, "
        "and keep visible navigation links for ALL modules registered in `App.tsx`."
    )
    rules.append("Fix ALL reported errors before finishing.")
    return "\n".join(rules)


def _extract_module_hints(
    task: CodegenTask, contract: ArchitectureContract | None = None
) -> tuple[str, list[str]]:
    """Extrae el slug canónico del módulo y los archivos sugeridos compatibles."""
    spec_docs = task.documents.get("specs", {}).get(task.spec_id, {}) if task.spec_id else {}
    design_files_text = spec_docs.get("design_files") or spec_docs.get("design_files.md") or ""

    module_name = ""
    new_files: list[str] = []
    for line in design_files_text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if "[Nuevo]" in clean:
            item = re.sub(r"^[│├└─\s]+", "", clean).replace("[Nuevo]", "").strip()
            if item.endswith("/"):
                folder = item.rstrip("/")
                if folder not in ("src", "backend", "frontend", "api", "components", "views"):
                    module_name = folder
            new_files.append(item)
    if contract is not None:
        module_name = contract.module_slug
        normalized_files = [
            path.replace("src/frontend/src/pages/", f"{contract.frontend_dir}/")
            .replace("src/frontend/src/components/", f"{contract.frontend_dir}/components/")
            for path in new_files
        ]
        new_files = [path for path in normalized_files if contract.is_allowed_path(path)]
    elif not module_name and task.spec_name:
        module_name = _build_render_subdomain_prefix(task.spec_name).replace("-", "_")
    return module_name or "modulo", new_files


def _format_tasks_execution_rule(task: CodegenTask) -> str:
    spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
    spec_tasks = spec_docs.get("tasks")
    if not spec_tasks or spec_docs.get("tasks_valid") is False:
        return ""
    return (
        f"0. PRESCRIPTIVE SEQUENTIAL TASK PLAN (specs/{task.spec_id}/tasks.md):\n"
        f"Your mandatory engineering plan is in `specs/{task.spec_id}/tasks.md` "
        f"and its structured contract in `specs/{task.spec_id}/tasks.json`. "
        "Execute every task strictly in order: "
        "first persistence models (Phase 1), then API routes and services (Phase 2), "
        "then React views and UI (Phase 3), and finally automated verification (Phase 4). "
        "Each task explicitly declares the EARS requirement it satisfies and target files.\n\n"
    )


def build_prompt(task: CodegenTask) -> str:
    lang_policy = ui_language_policy(getattr(task, "content_language", "es"))
    if not task.spec_id:
        return (
            f"{lang_policy}\n\n"
            "Generate the base project scaffold in src/ following specs/project/steering.md, "
            "the roadmap, and stack conventions (bun/uv). "
            "Create the backend+frontend structure and a README with verification and run instructions.\n"
            "REUSE: if src/ already contains files from a previous run of this scaffold "
            "(e.g. an interrupted run), reuse them and fix ONLY what is missing or failing — do not rewrite from scratch.\n\n"
            f"{verification_rules(task.level)}\n\n"
            f"{deploy_rules_for(task.stack)}\n\n"
            f"{lang_policy}"
        )

    current_spec = next((spec_entry for spec_entry in task.specs if spec_entry.get("id") == task.spec_id), {})
    spec_names = {spec_entry.get("id"): (spec_entry.get("name") or spec_entry.get("id")) for spec_entry in task.specs if spec_entry.get("id")}
    dep_ids = [dep_id for dep_id in (current_spec.get("dependencies") or []) if isinstance(dep_id, str)]
    dep_pairs = [(dep_id, str(spec_names.get(dep_id) or dep_id)) for dep_id in dep_ids]
    dep_lines = "\n".join(
        f"- Upstream functional area '{dep_name}' is already implemented in "
        f"'src/backend/backend/{ArchitectureContract.for_spec(dep_name, dep_id).module_slug}/'. "
        f"Inspect its 'models.py' and 'routes.py' directly on disk to import its models or reference its ForeignKeys."
        for dep_id, dep_name in dep_pairs
    )

    is_regeneration = bool(getattr(task, "is_regeneration", False))
    regeneration_spec_changes = list(getattr(task, "regeneration_spec_changes", None) or [])
    changed_spec_ids = {getattr(change_entry, "spec_id", "") for change_entry in regeneration_spec_changes if getattr(change_entry, "spec_id", "")}
    extra_module_slugs = tuple(
        change_entry.module_slug
        for change_entry in regeneration_spec_changes
        if getattr(change_entry, "spec_id", None) != task.spec_id and getattr(change_entry, "module_slug", "")
    )

    implemented_names = [
        spec_entry.get("name") for spec_entry in task.specs
        if spec_entry.get("id") in task.implemented_spec_ids
        and spec_entry.get("id") != task.spec_id
        and spec_entry.get("id") not in changed_spec_ids
    ]
    implemented_line = (
        f"Already implemented modules in src/ (do NOT rewrite their internal logic): {', '.join(implemented_names)}."
        if implemented_names else ""
    )

    contract = ArchitectureContract.for_spec(
        task.spec_name,
        task.spec_id,
        extra_module_slugs=extra_module_slugs,
    )
    changes_section = ""
    if is_regeneration and regeneration_spec_changes:
        frozen_pairs = [
            (
                str(spec_entry.get("name") or spec_entry.get("id") or ""),
                ArchitectureContract.for_spec(
                    spec_entry.get("name"),
                    spec_entry.get("id"),
                ).module_slug,
            )
            for spec_entry in task.specs
            if spec_entry.get("id") in task.implemented_spec_ids
            and spec_entry.get("id") not in changed_spec_ids
        ]
        changes_section = (
            format_regeneration_changes_for_prompt(
                regeneration_spec_changes,
                frozen_specs=frozen_pairs,
            )
            + "\n\n"
        )
    module_name, new_files = _extract_module_hints(task, contract)
    files_hint = "\n".join(f"   - {file_path}" for file_path in new_files[:15]) if new_files else ""
    files_section = (
        f"\nKey files declared in the specification:\n{files_hint}\n"
        if files_hint else ""
    )

    project_context = build_project_context(task, task.workspace_dir)
    tasks_rule = _format_tasks_execution_rule(task)
    spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
    technical_raw = str(spec_docs.get("technical_requirements") or "")
    technical_section = ""
    if technical_raw:
        try:
            from app.modules.codegen.technical_requirements import sanitize_e2e_ui_flows

            parsed_tech = json.loads(technical_raw)
            e2e_notes = sanitize_e2e_ui_flows(
                parsed_tech,
                incremental_context=project_context,
                autofix_emails=True,
            )
            notes_block = (
                "PRIOR E2E CONTRACT NOTES (fix in `.kosmo/e2e/manifest.json` during this pass):\n"
                + "\n".join(f"- {note}" for note in e2e_notes)
                + "\n\n"
                if e2e_notes
                else ""
            )
            rendered_tech = render_technical_requirements(parsed_tech)
            if len(rendered_tech) > 10_000 and task.spec_id:
                req_index_lines: list[str] = []
                for requirement_entry in parsed_tech.get("requirements") or []:
                    if not isinstance(requirement_entry, dict):
                        continue
                    requirement_id = str(requirement_entry.get("id") or "REQ")
                    goal = str(requirement_entry.get("business_goal") or "").strip()
                    apis = ", ".join(str(api_entry) for api_entry in (requirement_entry.get("api_contracts") or [])[:4])
                    required_tests_count = len(requirement_entry.get("required_tests") or [])
                    req_index_lines.append(
                        f"- {requirement_id}: {goal}"
                        + (f" | API: {apis}" if apis else "")
                        + (f" | required tests: {required_tests_count}" if required_tests_count else "")
                    )
                ui_routes = ", ".join(str(route_entry) for route_entry in ((parsed_tech.get("ui") or {}).get("routes") or [])[:16])
                body_tech = (
                    f"Full technical contract on disk: read `specs/{task.spec_id}/technical_requirements.md` "
                    "(contains ALL AC criteria, API/data/security contracts, and exact required `test_...` names).\n"
                    + (f"Declared UI routes: {ui_routes}\n" if ui_routes else "")
                    + "Requirements index:\n"
                    + "\n".join(req_index_lines)
                )
            else:
                body_tech = rendered_tech
            technical_section = (
                "=== HIDDEN TECHNICAL CONTRACT (MANDATORY) ===\n"
                + notes_block
                + body_tech
                + "\n"
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            technical_section = (
                "=== HIDDEN TECHNICAL CONTRACT (MANDATORY) ===\n"
                f"{technical_raw}\n"
            )
    planning_rule = (
        "8. STRICT TASK PLAN EXECUTION: Rule 0 is prescriptive. "
        "Implement each task in order, respect the declared files, and map each change "
        "to its EARS requirement. Never improvise an alternative plan or skip tasks. "
        "If a task declares a specific path while your implementation lives in another canonical file, "
        "also create a minimal re-export at the declared path so traceability passes.\n"
        if tasks_rule
        else (
            "8. SELF-PLANNING & CONVENTIONS: Follow specs/project/steering.md (bun/uv stack). "
            "Plan and execute immediately: 1. SQLAlchemy models & Pydantic schemas -> "
            "2. Services & FastAPI routers -> 3. Complete React views with Tailwind -> "
            "4. Register in main.py & App.tsx -> 5. Build & Tests.\n"
        )
    )

    opening_goal = (
        f"INCREMENTAL REGENERATION MODE: Apply ONLY the specification changes for '{task.spec_name}' "
        "(and any prior modules explicitly listed in SPECIFICATION CHANGES) on the existing codebase.\n\n"
        if is_regeneration
        else f"Implement the functional module '{task.spec_name}' of the project.\n\n"
    )
    reuse_rule_text = (
        "3. INCREMENTAL REGENERATION & MIGRATION RULE:\n"
        "The codebase in `src/` already exists and passes prior specs. Use `edit` tools on existing files instead of rewriting from scratch. "
        "NEVER rewrite or delete UNCHANGED requirements/modules. "
        "If ORM models or columns change, ALWAYS create a NEW forward Alembic migration on top of the current head; NEVER modify or delete already-applied migration files.\n\n"
        if is_regeneration
        else (
            "3. REUSE RULE:\n"
            f"Reuse existing base infrastructure (`database.py`, CORS config, `package.json` scripts), "
            f"and implement '{task.spec_name}' completely if its files do not exist or are empty.\n\n"
        )
    )
    cross_module_rule_text = (
        "8. Frozen modules (not listed in SPECIFICATION CHANGES) are strictly read-only. "
        "For modules explicitly listed in SPECIFICATION CHANGES, edit ONLY the affected files/behaviors and shared integration files (`main.py`, `App.tsx`, `tests/conftest.py`).\n"
        if is_regeneration
        else "8. Do not rewrite internal logic of already-implemented modules; only update shared files when needed to integrate this module (`App.tsx`, shared navbar/Dashboard links, `tests/conftest.py`).\n"
    )

    return (
        opening_goal
        + f"{lang_policy}\n\n"
        + "STRICT RULES:\n"
        + f"{changes_section}"
        + f"{technical_section}"
        + f"{project_context}\n"
        + f"{tasks_rule}"
        + "1. NO TEXT-ONLY OR PREMATURE EXIT:\n"
        + "You are STRICTLY FORBIDDEN from ending your turn with only explanations, summaries, file reads, "
        + "or plans without invoking file-creation/editing tools (`write` / `edit`). "
        + "NEVER pause between Phase 1, Phase 2, Phase 3, or Phase 4 to emit progress updates like 'Phase 1 complete, proceeding step-by-step'—this CLI terminates as soon as you output final text without tool calls. "
        + "Your job is to PHYSICALLY IMPLEMENT all working code and tests on disk continuously in this run (models, schemas, services, routes, views, and tests).\n\n"
        + "2. PRE-CONFIGURED BASE INFRASTRUCTURE:\n"
        + "Do NOT waste turns inspecting boilerplate: "
        + "`src/backend/backend/database.py` exports `Base`, `SessionLocal`, `get_db`; "
        + "`src/backend/backend/main.py` creates `app = FastAPI(...)`, CORS, and `GET /health`; "
        + "`src/frontend/src/api/client.ts` exports `apiRequest` (`credentials: 'include'`, `VITE_API_URL || '/api'`); "
        + "`src/frontend/vite.config.ts` configures `@ -> ./src` and `/api -> localhost:8000`; "
        + "`src/frontend/vitest.config.ts` configures `jsdom`, `globals: true`, `setupFiles: ['./src/test/setup.ts']`; "
        + "`src/frontend/src/App.tsx` mounts the root React router. "
        + "When upstream modules exist (incremental spec), read only their `models.py`/`routes.py` and `App.tsx` to integrate.\n\n"
        + reuse_rule_text
        + "4. RELATIVE PATHS ONLY: Always use relative paths starting with `src/` (`src/backend/...`, `src/frontend/...`). NEVER use absolute paths or `/workspaces/`.\n\n"
        + f"{contract.render_for_prompt()}\n"
        + "5. CANONICAL ARCHITECTURE & DOMAIN FLEXIBILITY:\n"
        + f"   - Backend package at `src/backend/backend/{module_name}/`: `__init__.py`, `models.py` (`backend.database.Base`), `schemas.py`, `services.py`, `routes.py` (`APIRouter`).\n"
        + f"   - Helper modules, report exporters, or external service clients belong inside `{contract.backend_dir}/` or `{contract.frontend_dir}/`. NEVER create compatibility routes outside the contract.\n"
        + f"   - Register router in `src/backend/backend/main.py`: `from backend.{module_name}.routes import router as {module_name}_router` and `app.include_router({module_name}_router, prefix=\"/api/{module_name}\", tags=[\"{task.spec_name}\"])`. Always keep `GET /health` returning `{{\"status\": \"ok\"}}` and CORS.\n"
        + "   - Frontend & UI Integration (FULL BACKEND-UI PARITY):\n"
        + f"     * CANONICAL LOCATION: `src/frontend/src/views/{module_name}/`, wired in `src/frontend/src/App.tsx` using module-prefixed page import aliases (e.g. `import OrdersPage from './views/orders/OrdersPage'`) to avoid `TS2300` collisions.\n"
        + "       If a shared navbar/sidebar/Dashboard exists from an earlier spec, ADD visible navigation links/cards to this module respecting roles/permissions AND KEEP visible links to ALL previously registered modules in `App.tsx`. NEVER alter prior post-login redirect logic just to shortcut an E2E flow.\n"
        + "     * PAGINATION & HIERARCHIES: render real pagination or server-side search controls when `total` exceeds page size; validate case-insensitive code uniqueness and transitive cycles (`A -> B -> A`).\n"
        + "     * 50/50 EFFORT & FULL UI COVERAGE: every backend endpoint/resource MUST have real React views (tables, badges, create/edit forms/modals with `POST`/`PUT`/`PATCH`, action buttons for state changes, role changes, `/sync`, `/auth/token`, etc.) using `apiRequest`. Never leave orphan endpoints, unused exports in `src/frontend/src/api/`, or unreachable routes in `App.tsx`.\n"
        + "     * FORM & VIEW INVARIANTS:\n"
        + "       - Cover all equivalent state transitions, disable controls during async requests, and hide/block invalid actions on protected/immutable records.\n"
        + "       - Use `<form noValidate>`; display field errors (`extractFieldErrors`, never raw JSON) and a general error banner on `422`/`409`/`403`; never fabricate dummy values on empty submit.\n"
        + "       - On edit (`PUT`/`PATCH`), send `null`/`\"\"` explicitly when clearing optional fields, resync inputs after save, reset on `:id` change, and verify ownership/permissions before rendering editable forms for another user's resource.\n"
        + "       - Modal actions MUST show errors/confirmations INSIDE the modal (never hidden behind the overlay); render one button per action per row (never duplicate buttons for different `data-testid`s); use `AbortController` or a request sequence counter in reactive search/filter views to discard stale responses. If this spec adds a filterable field to an upstream model, expose it in that model's create/edit/detail UI as well.\n"
        + "       - If setup/registration already authenticates in backend, sync UI session state without forcing double login; on parameterized views use `useParams()` + `GET /.../{id}` (`GET /auth/me` for current user, never call admin endpoints from non-admin roles); isolate primary vs secondary fetches in separate `try/catch` blocks so a secondary `403` never blocks the main view; never swallow HTTP errors with `.catch(() => null)`; keep `data-testid`s mounted while saving.\n"
        + "     * STYLING & API CLIENT: Tailwind CSS v3 + `lucide-react` (NO inline `style={ ... }`); always import `apiRequest` from `@/api/client` (NEVER raw `fetch` to `localhost`/`127.0.0.1`).\n"
        + "     * FRONTEND TESTS: add Vitest + Testing Library tests in `src/frontend/src/**/*.test.tsx` covering forms, role guards, loading/empty/error states, and negative cases (`422`, `403`, `409`). Keep `data-testid`s mounted even when lists are empty. Never mock your own API in E2E.\n"
        + "     * REAL E2E (ALIGNED IN THIS PASS): inspect `.kosmo/e2e/manifest.json` before finishing (keep `quality.json` flow `id`s) so it runs cleanly on an empty migrated DB: (a) complete `/setup` and seed users/entities via UI or `api` (`capture` + `${var}`) before `/login`; (b) use `@example.com` or `@company.com` emails (NEVER `.test`/`.invalid`/`.local`); (c) log out before switching users; (d) wait for common authenticated shell `expect_visible` or role-matching `expect_url` after `/login`/`/setup` submit BEFORE the next `goto`; (e) mark read-only flows `read_only: true` and ensure mutating flows trigger real `POST`/`PATCH`/`PUT`/`DELETE` calls.\n"
        + "     * CROSS-PLATFORM: never set `NODE_ENV=...` or `process.env.NODE_ENV = 'test'` in `package.json`/tests; use `tmp_path`/`tempfile` in pytest (never `/tmp`).\n"
        + "     * SECURITY, DATA INTEGRITY & CONCURRENCY:\n"
        + "       - Auth & boundaries (`401 -> 403 -> 404`): when `quality.has_auth=true`, reuse upstream `get_current_user` / `/auth/login` / `AuthContext` if present, or implement real auth (`password_hash`, `POST /auth/login`, `POST /auth/logout`, `/login`). Enforce setup (`423`), role, and active-account guards symmetrically across ALL endpoints and helpers (including `get_current_user_optional`, which MUST catch invalid/expired tokens and return `None`, never `401`), authorizing `403` BEFORE `404` on foreign resources. Never authorize via `X-Actor-*`, `localStorage`, or UI role selectors (gate `/auth/dev-session` to `ALLOW_DEV_SESSION == '1'` or `ENVIRONMENT != 'production'`, and never auto-call it when password login exists). Use identical `samesite`/`secure` (`none`/`True` under HTTPS or `ENVIRONMENT=production`, `lax`/`False` locally) in both `set_cookie` and `delete_cookie`.\n"
        + "       - Symmetric invariants & survival: use `payload.model_fields_set` in `PATCH`/`PUT` and validate resulting state before commit. Protect privileged/structural records by **resulting operational state** (never allow deactivating/demoting the sole admin). An owner `PATCH`/`PUT` must NEVER revert an admin withdrawal/lock; public/shared resource queries must exclude records whose owner account is inactive/suspended; avoid `db.commit()` inside `GET` handlers (recompute aggregates on write). Verify both sides of a relation remain active before operating.\n"
        + f"       - Persistence & concurrency: use `lambda: datetime.now(UTC)`, `joinedload`/`selectinload` against `N+1`, and {get_db_target().build_prompt_model_db_rule}. Back uniqueness/singleton rules with DB constraints/indexes + `IntegrityError -> 409`. In batch/sync jobs log audit events and wrap per-row `DataError`/`IntegrityError` in `db.begin_nested()`. In `tests/*.py`, wrap UUID strings in `uuid.UUID(...)` when calling `db.get(...)` on `Uuid(as_uuid=True)` columns.\n"
        + "     * EXTERNAL SERVICES / AI: keys live only in backend env vars; add timeouts, error handling, and fake/double tests.\n"
        + "     * IDENTITY & DESTRUCTIVE OPS: use declared identity keys only (never fuzzy first names); validate group ownership and test false positives / foreign IDs.\n"
        + "     * BACKEND ENV: verify with `uv run ...` inside `src/backend`; never alter `pyproject.toml`/`uv.lock` to bypass cache/network or remove `ruff`/`pytest`/`httpx`.\n"
        + f"{files_section}\n"
        + f"6. Rigorously satisfy ALL Given/When/Then acceptance criteria in `specs/{task.spec_id}/requirements.md` and every `acceptance_criteria` + `ui_obligations` item in the Technical Contract, testing all actor/state extremes.\n"
        + f"7. Upstream dependencies (consume, do NOT reimplement):\n{dep_lines or '   (none)'}\n"
        + cross_module_rule_text
        + f"{planning_rule}"
        + f"10. {implemented_line}\n"
        + f"11. {verification_rules(task.level)}\n"
        + "12. DEPLOYMENT RULES (Render): strictly follow the 'Despliegue (Render)' section of `AGENTS.md` "
        + f"{get_db_target().build_prompt_deploy_summary}"
        + "`backend.main` package, `bun run build` -> `dist/`, Alembic without `create_all`, and FORBIDDEN to edit `render.yaml` or `Dockerfile`).\n"
        + "13. CONFIGURATION & BUILD AUTONOMY:\n"
        + (
            "If verification commands (`bun run build`, `tsc --noEmit`, `ruff check .`, `pytest`) require updating dependencies in `src/frontend/package.json` or `src/backend/pyproject.toml`, "
            "you are AUTHORIZED to do so. Ensure `package.json` has valid scripts (`\"build\": \"vite build\"`, `\"dev\": \"vite\"`), `client.ts` is wired, and `bun run build` succeeds.\n"
            "NEVER end your turn while any build or verification command fails.\n"
            if task.level == "full"
            else "Ensure `package.json` and `pyproject.toml` declare valid scripts/dependencies without running builds or servers forbidden by your verification level.\n"
        )
        + f"\n{lang_policy}\n"
        + "When finished, reply with a concise summary of what you implemented."
    )


def project_readme(task: CodegenTask) -> str:
    return (
        f"# {task.project_name}\n\n"
        "Proyecto generado por KOSMO (Spec-Driven Development).\n\n"
        "## Verificar sin levantar servidores\n\n"
        "**Backend:**\n"
        "```bash\n"
        "uv sync\n"
        "uv run python -m compileall backend\n"
        'uv run python -c "from backend.main import app"   # importa la app (valida cableado, sin HTTP)\n'
        "uv run ruff check .\n"
        "uv run pytest                           # tests con TestClient/httpx (sin servidores)\n"
        "```\n\n"
        "**Frontend:**\n"
        "```bash\n"
        "bun install\n"
        "bunx tsc --noEmit                        # typecheck estricto\n"
        "bunx eslint .\n"
        "bun run test                            # tests de componentes (Vitest + Testing Library)\n"
        "bun run build                           # build de producción (sin dev server)\n"
        "```\n\n"
        "## Aplicar migraciones\n\n"
        "```bash\n"
        "alembic -c backend/alembic.ini upgrade head\n"
        "```\n\n"
        "## Ejecutar (manual, cuando quieras)\n\n"
        "```bash\n"
        "uv run uvicorn backend.main:app --reload --port 8000\n"
        "bun run dev\n"
        "```\n\n"
        "## Despliegue (Render)\n\n"
        "El repo incluye `render.yaml` (Blueprint) y `Dockerfile` escritos por KOSMO.\n"
        "NO los modifiques: se re-escriben canónicamente y se validan antes de cada push.\n"
        "Render los usa tal cual: API en `/health`, CORS por `BACKEND_CORS_ORIGINS`, frontend\n"
        "estático en `dist/` con proxy same-origin `/api/*` -> `https://{slug}-api.onrender.com/api/*`\n"
        "(para cookies HttpOnly seguras sin bloqueo cross-site), rewrite SPA `/*` -> `index.html` y `VITE_API_URL=/api`.\n"
        "El nombre del Blueprint en Render es libre (solo es una etiqueta); los nombres de\n"
        "los servicios y sus URLs los define este `render.yaml`.\n"
        f"{get_db_target().readme_deploy_note}\n"
    )


def write_deploy_files(workspace: Path, task: CodegenTask) -> None:
    """Escribe render.yaml + Dockerfile + .dockerignore canónicos (determinista; KOSMO, nunca el agente).

    Se invoca ANTES del agente (write_workspace) y DESPUÉS (pipeline, antes del push)
    para garantizar que el commit SIEMPRE lleve el deploy config correcto aunque el
    agente los haya tocado.
    """
    _remove_symlinks(workspace)
    render_subdomain_prefix = _build_render_subdomain_prefix(
        (task.repo_name or task.project_name).split("/")[-1],
        project_id_suffix=task.project_id,
    )
    (workspace / "render.yaml").write_text(
        render_yaml_for(task.stack, render_subdomain_prefix), encoding="utf-8"
    )
    (workspace / AUTOMATIC_RENDER_BLUEPRINT).write_text(
        automatic_render_yaml(render_subdomain_prefix, task.project_id), encoding="utf-8"
    )
    (workspace / "Dockerfile").write_text(dockerfile_for(task.stack), encoding="utf-8")
    (workspace / ".dockerignore").write_text(_dockerignore_fastapi_react(), encoding="utf-8")


def _write_alembic_scaffold(workspace: Path) -> None:
    """Crea la infraestructura Alembic sin borrar migraciones existentes."""
    backend_root = workspace / "src" / "backend"
    migrations_dir = backend_root / "migrations"
    versions_dir = migrations_dir / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    files = {
        backend_root / "alembic.ini": ALEMBIC_INI,
        migrations_dir / "env.py": ALEMBIC_ENV,
        migrations_dir / "script.py.mako": SCRIPT_PY_MAKO,
        versions_dir / ".gitkeep": "",
    }
    for path, content in files.items():
        if not path.exists():
            path.write_text(content, encoding="utf-8")


def _ensure_frontend_quality_tooling(frontend_root: Path) -> None:
    """Añade tooling de tests sin borrar configuración existente del proyecto."""
    package_path = frontend_root / "package.json"
    if not package_path.exists():
        return
    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return
    if not isinstance(package, dict):
        return
    scripts = package.setdefault("scripts", {})
    changed = False
    if isinstance(scripts, dict) and "test" not in scripts:
        scripts["test"] = "vitest run --passWithNoTests"
        scripts.setdefault("test:watch", "vitest")
        changed = True
    dev_dependencies = package.setdefault("devDependencies", {})
    required = {
        "vitest": "^2.1.9",
        "@testing-library/react": "^16.0.0",
        "@testing-library/jest-dom": "^6.4.0",
        "@testing-library/user-event": "^14.5.2",
    }
    if isinstance(dev_dependencies, dict):
        if "jsdom" not in dev_dependencies and "happy-dom" not in dev_dependencies:
            required["jsdom"] = "^25.0.0"
        for name, version in required.items():
            if name not in dev_dependencies:
                dev_dependencies[name] = version
                changed = True
    if changed:
        package_path.write_text(json.dumps(package, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    tsconfig_path = frontend_root / "tsconfig.json"
    if tsconfig_path.exists():
        try:
            tsconfig = json.loads(tsconfig_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            tsconfig = None
        if isinstance(tsconfig, dict):
            options = tsconfig.setdefault("compilerOptions", {})
            if isinstance(options, dict):
                options["strict"] = True
                options.pop("baseUrl", None)
                paths = options.get("paths")
                if not isinstance(paths, dict):
                    paths = {}
                paths.setdefault("@/*", ["./src/*"])
                options["paths"] = paths
                types = options.get("types")
                if not isinstance(types, list):
                    types = []
                for item in ("vite/client", "vitest/globals"):
                    if item not in types:
                        types.append(item)
                options["types"] = types
                tsconfig_path.write_text(
                    json.dumps(tsconfig, indent=2) + "\n", encoding="utf-8"
                )


def write_base_scaffold(workspace: Path, task: CodegenTask) -> None:
    """Pre-crea la estructura base canónica si aún no existe en el workspace.

    Garantiza que los archivos marcados como [Existente] en design_files.md
    (main.py, __init__.py, database.py, pyproject.toml, api/client.ts) existan físicamente,
    satisfaciendo el contrato de despliegue antes de que el agente implemente el módulo.
    """
    _remove_symlinks(workspace)
    backend_pkg = workspace / "src" / "backend" / "backend"
    backend_pkg.mkdir(parents=True, exist_ok=True)
    init_file = backend_pkg / "__init__.py"
    if not init_file.exists():
        init_file.write_text('"""Paquete backend principal."""\n', encoding="utf-8")

    db_file = backend_pkg / "database.py"
    if not db_file.exists():
        db_file.write_text(DATABASE_PY, encoding="utf-8")

    main_py = backend_pkg / "main.py"
    if not main_py.exists():
        main_py.write_text(
            "import os\n\n"
            "from fastapi import FastAPI\n"
            "from fastapi.middleware.cors import CORSMiddleware\n\n"
            f'app = FastAPI(title={json.dumps(task.project_name)})\n\n'
            'origins = [o.strip() for o in os.getenv("BACKEND_CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(",") if o.strip()]\n'
            'origin_regex = os.getenv("BACKEND_CORS_ORIGIN_REGEX", "").strip() or None\n'
            "app.add_middleware(\n"
            "    CORSMiddleware,\n"
            "    allow_origins=origins,\n"
            "    allow_origin_regex=origin_regex,\n"
            "    allow_credentials=True,\n"
            "    allow_methods=['*'],\n"
            "    allow_headers=['*'],\n"
            ")\n\n"
            '@app.get("/health")\n'
            "def health_check():\n"
            '    return {"status": "ok"}\n',
            encoding="utf-8",
        )

    target = get_db_target()
    pyproject = workspace / "src" / "backend" / "pyproject.toml"
    if not pyproject.exists():
        db_dep = '    "psycopg[binary]>=3.2.0",\n' if target.include_psycopg else ""
        pyproject.write_text(
            '[project]\n'
            'name = "backend"\n'
            'version = "0.1.0"\n'
            'dependencies = [\n'
            '    "fastapi>=0.115.0,<0.116.0",\n'
            '    "starlette>=0.40.0,<0.47.0",\n'
            '    "uvicorn>=0.28.0",\n'
            '    "sqlalchemy>=2.0.0",\n'
            '    "pydantic>=2.6.0",\n'
            '    "email-validator>=2.1.0",\n'
            '    "alembic>=1.13.0",\n'
            f"{db_dep}"
            ']\n\n'
            '[dependency-groups]\n'
            'dev = ["ruff>=0.9.0", "pytest>=8.0", "httpx>=0.27"]\n\n'
            '[tool.setuptools.packages.find]\n'
            'include = ["backend*"]\n\n'
            '[build-system]\n'
            'requires = ["setuptools>=61.0"]\n'
            'build-backend = "setuptools.build_meta"\n\n'
            '[tool.ruff.lint]\n'
            'ignore = ["B008"]\n\n'
            '[tool.ruff.lint.per-file-ignores]\n'
            '"migrations/**" = ["I001", "F401", "RUF100"]\n',
            encoding="utf-8",
        )

    _write_alembic_scaffold(workspace)

    ci_file = workspace / ".github" / "workflows" / "ci.yml"
    if not ci_file.exists():
        ci_file.parent.mkdir(parents=True, exist_ok=True)
        ci_file.write_text(
            "name: ci\n"
            "on:\n"
            "  push:\n"
            "  pull_request:\n"
            "jobs:\n"
            "  backend:\n"
            "    runs-on: ubuntu-latest\n"
            f"{target.ci_backend_services_block()}"
            f"{target.ci_backend_env_block()}"
            "    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "      - uses: actions/setup-python@v5\n"
            "        with: {python-version: '3.12'}\n"
            "      - run: python -m pip install -e ./src/backend ruff pytest httpx\n"
            "      - run: ruff check .\n"
            "        working-directory: src/backend\n"
            "      - run: alembic -c alembic.ini upgrade head\n"
            "        working-directory: src/backend\n"
            "      - run: pytest -q\n"
            "        working-directory: src/backend\n"
            "  frontend:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "      - uses: oven-sh/setup-bun@v2\n"
            "      - run: bun install\n"
            "        working-directory: src/frontend\n"
            "      - run: bunx tsc --noEmit\n"
            "        working-directory: src/frontend\n"
            "      - run: if [ -f eslint.config.js ] || [ -f eslint.config.mjs ] || [ -f eslint.config.ts ] || [ -f eslint.config.cjs ] || [ -f .eslintrc.json ] || [ -f .eslintrc.cjs ] || [ -f .eslintrc.js ]; then bunx eslint .; fi\n"
            "        working-directory: src/frontend\n"
            "      - run: bun run test\n"
            "        working-directory: src/frontend\n"
            "      - run: bun run build\n"
            "        working-directory: src/frontend\n",
            encoding="utf-8",
        )

    frontend_root = workspace / "src" / "frontend"
    api_dir = frontend_root / "src" / "api"
    client_ts = api_dir / "client.ts"
    if not client_ts.exists():
        api_dir.mkdir(parents=True, exist_ok=True)
        client_ts.write_text(
            "export const API_BASE = (import.meta.env.VITE_API_URL || '/api').replace(/\\/+$/, '');\n\n"
            "let unauthorizedHandler: (() => void) | null = null;\n\n"
            "export function setOnUnauthorized(handler: (() => void) | null): void {\n"
            "  unauthorizedHandler = handler;\n"
            "}\n\n"
            "function resolveApiUrl(endpoint: string): string {\n"
            "  const cleanEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;\n"
            "  if (API_BASE.endsWith('/api') && cleanEndpoint.startsWith('/api/')) {\n"
            "    return `${API_BASE}${cleanEndpoint.slice(4)}`;\n"
            "  }\n"
            "  return `${API_BASE}${cleanEndpoint}`;\n"
            "}\n\n"
            "export async function apiRequest<T>(endpoint: string, options: RequestInit = {}, retries = 3): Promise<T> {\n"
            "  const url = resolveApiUrl(endpoint);\n"
            "  const method = String(options.method || 'GET').toUpperCase();\n"
            "  const effectiveRetries = method === 'GET' || method === 'HEAD' ? retries : 0;\n"
            "  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;\n"
            "  const defaultHeaders: Record<string, string> = isFormData ? {} : { 'Content-Type': 'application/json' };\n"
            "  for (let attempt = 0; attempt <= effectiveRetries; attempt++) {\n"
            "    try {\n"
            "      const res = await fetch(url, {\n"
            "        credentials: 'include',\n"
            "        ...options,\n"
            "        headers: {\n"
            "          ...defaultHeaders,\n"
            "          ...(options.headers || {}),\n"
            "        },\n"
            "      });\n"
            "      if (!res.ok) {\n"
            "        if (res.status === 401 && unauthorizedHandler) {\n"
            "          try { unauthorizedHandler(); } catch {}\n"
            "        }\n"
            "        let errDetail = `API error: ${res.status} ${res.statusText}`;\n"
            "        try {\n"
            "          const body = await res.json();\n"
            "          if (body?.detail) {\n"
            "            errDetail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);\n"
            "          }\n"
            "        } catch {}\n"
            "        const err = new Error(errDetail) as Error & { status?: number };\n"
            "        err.status = res.status;\n"
            "        throw err;\n"
            "      }\n"
            "      if (res.status === 204 || res.status === 205 || res.headers.get('content-length') === '0') {\n"
            "        return undefined as T;\n"
            "      }\n"
            "      const rawText = await res.text();\n"
            "      return (rawText ? JSON.parse(rawText) : undefined) as T;\n"
            "    } catch (err: any) {\n"
            "      const status: number | undefined = typeof err?.status === 'number' ? err.status : undefined;\n"
            "      const isTransientGateway = status === 502 || status === 503 || status === 504;\n"
            "      const isNetworkError = status === undefined && (err?.name === 'TypeError' || err?.message?.includes('Failed to fetch') || err?.message?.includes('NetworkError'));\n"
            "      if (attempt < effectiveRetries && (isTransientGateway || isNetworkError)) {\n"
            "        await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));\n"
            "        continue;\n"
            "      }\n"
            "      throw err;\n"
            "    }\n"
            "  }\n"
            "  throw new Error(`Failed to fetch ${url} after ${effectiveRetries} retries`);\n"
            "}\n",
            encoding="utf-8",
        )

    vite_env = frontend_root / "src" / "vite-env.d.ts"
    if not vite_env.exists():
        vite_env.parent.mkdir(parents=True, exist_ok=True)
        vite_env.write_text(
            '/// <reference types="vite/client" />\n\n'
            "interface ImportMetaEnv {\n"
            "  readonly VITE_API_URL?: string;\n"
            "}\n\n"
            "interface ImportMeta {\n"
            "  readonly env: ImportMetaEnv;\n"
            "}\n",
            encoding="utf-8",
        )

    pkg_json = frontend_root / "package.json"
    if not pkg_json.exists():
        frontend_root.mkdir(parents=True, exist_ok=True)
        app_name_prefix = _build_render_subdomain_prefix(
            (task.repo_name or task.project_name).split("/")[-1],
            project_id_suffix=task.project_id,
        )
        pkg_json.write_text(
            json.dumps(
                {
                    "name": f"{app_name_prefix}-frontend",
                    "private": True,
                    "version": "0.1.0",
                    "type": "module",
                    "scripts": {
                        "dev": "vite",
                        "build": "vite build",
                        "preview": "vite preview",
                        "test": "vitest run --passWithNoTests",
                        "test:watch": "vitest",
                    },
                    "dependencies": {
                        "react": "^18.3.1",
                        "react-dom": "^18.3.1",
                        "react-router-dom": "^6.22.0",
                        "lucide-react": "^0.344.0",
                        "clsx": "^2.1.0",
                        "tailwind-merge": "^2.2.1",
                    },
                    "devDependencies": {
                        "@types/react": "^18.3.1",
                        "@types/react-dom": "^18.3.1",
                        "@vitejs/plugin-react": "^4.2.1",
                        "typescript": "^5.2.2",
                        "vite": "^5.1.4",
                        "vitest": "^2.1.9",
                        "jsdom": "^25.0.0",
                        "@testing-library/react": "^16.0.0",
                        "@testing-library/jest-dom": "^6.4.0",
                        "@testing-library/user-event": "^14.5.2",
                        "tailwindcss": "^3.4.1",
                        "postcss": "^8.4.35",
                        "autoprefixer": "^10.4.18",
                    },
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    _ensure_frontend_quality_tooling(frontend_root)

    uses_tailwind_v4 = False
    with contextlib.suppress(Exception):
        pkg_data = json.loads(pkg_json.read_text(encoding="utf-8"))
        all_deps = {
            **(pkg_data.get("dependencies") or {}),
            **(pkg_data.get("devDependencies") or {}),
        }
        uses_tailwind_v4 = "@tailwindcss/vite" in all_deps
    if not uses_tailwind_v4:
        index_css = frontend_root / "src" / "index.css"
        if index_css.exists():
            with contextlib.suppress(OSError):
                css_text = index_css.read_text(encoding="utf-8", errors="ignore")
                if '@import "tailwindcss"' in css_text or "@import 'tailwindcss'" in css_text:
                    uses_tailwind_v4 = True

    if not uses_tailwind_v4:
        tailwind_config = frontend_root / "tailwind.config.js"
        if not tailwind_config.exists():
            tailwind_config.write_text(
                "/** @type {import('tailwindcss').Config} */\n"
                "export default {\n"
                "  content: [\n"
                "    './index.html',\n"
                "    './src/**/*.{js,ts,jsx,tsx}',\n"
                "  ],\n"
                "  theme: {\n"
                "    extend: {},\n"
                "  },\n"
                "  plugins: [],\n"
                "};\n",
                encoding="utf-8",
            )

        postcss_config = frontend_root / "postcss.config.js"
        if not postcss_config.exists():
            postcss_config.write_text(
                "export default {\n"
                "  plugins: {\n"
                "    tailwindcss: {},\n"
                "    autoprefixer: {},\n"
                "  },\n"
                "};\n",
                encoding="utf-8",
            )

    vite_config = frontend_root / "vite.config.ts"
    if not vite_config.exists():
        vite_config.write_text(
            "import { defineConfig } from 'vite';\n"
            "import react from '@vitejs/plugin-react';\n"
            "import { fileURLToPath, URL } from 'node:url';\n\n"
            "export default defineConfig({\n"
            "  plugins: [react()],\n"
            "  server: { proxy: { '/api': 'http://localhost:8000' } },\n"
            "  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },\n"
            "});\n",
            encoding="utf-8",
        )

    tsconfig = frontend_root / "tsconfig.json"
    if not tsconfig.exists():
        tsconfig.write_text(
            json.dumps(
                {
                    "compilerOptions": {
                        "target": "ES2020",
                        "useDefineForClassFields": True,
                        "lib": ["ES2020", "DOM", "DOM.Iterable"],
                        "module": "ESNext",
                        "skipLibCheck": True,
                        "moduleResolution": "bundler",
                        "resolveJsonModule": True,
                        "isolatedModules": True,
                        "noEmit": True,
                        "jsx": "react-jsx",
                        "strict": True,
                        "paths": {"@/*": ["./src/*"]},
                        "types": ["vite/client", "vitest/globals"],
                    },
                    "include": ["src"],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    vitest_config = frontend_root / "vitest.config.ts"
    if not vitest_config.exists():
        vitest_config.write_text(
            "import { defineConfig } from 'vitest/config';\n"
            "import react from '@vitejs/plugin-react';\n"
            "import { fileURLToPath, URL } from 'node:url';\n\n"
            "export default defineConfig({\n"
            "  plugins: [react()],\n"
            "  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },\n"
            "  test: { environment: 'jsdom', setupFiles: ['./src/test/setup.ts'], globals: true },\n"
            "});\n",
            encoding="utf-8",
        )

    test_setup = frontend_root / "src" / "test" / "setup.ts"
    test_setup.parent.mkdir(parents=True, exist_ok=True)
    if not test_setup.exists():
        test_setup.write_text(
            "import '@testing-library/jest-dom/vitest';\n",
            encoding="utf-8",
        )

    index_html = frontend_root / "index.html"
    if not index_html.exists():
        index_html.write_text(
            "<!DOCTYPE html>\n"
            '<html lang="es">\n'
            "  <head>\n"
            '    <meta charset="UTF-8" />\n'
            '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
            f"    <title>{html.escape(task.project_name)}</title>\n"
            "  </head>\n"
            "  <body>\n"
            '    <div id="root"></div>\n'
            '    <script type="module" src="/src/main.tsx"></script>\n'
            "  </body>\n"
            "</html>\n",
            encoding="utf-8",
        )

    frontend_src = frontend_root / "src"
    frontend_src.mkdir(parents=True, exist_ok=True)
    index_css = frontend_src / "index.css"
    if not index_css.exists():
        index_css.write_text(
            "@tailwind base;\n"
            "@tailwind components;\n"
            "@tailwind utilities;\n\n"
            "body {\n"
            "  margin: 0;\n"
            "  font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;\n"
            "  background-color: #f8fafc;\n"
            "  color: #0f172a;\n"
            "  -webkit-font-smoothing: antialiased;\n"
            "}\n",
            encoding="utf-8",
        )

    main_tsx = frontend_src / "main.tsx"
    if not main_tsx.exists():
        main_tsx.write_text(
            "import React from 'react';\n"
            "import ReactDOM from 'react-dom/client';\n"
            "import App from './App';\n"
            "import './index.css';\n\n"
            "ReactDOM.createRoot(document.getElementById('root')!).render(\n"
            "  <React.StrictMode>\n"
            "    <App />\n"
            "  </React.StrictMode>,\n"
            ");\n",
            encoding="utf-8",
        )

    app_tsx = frontend_src / "App.tsx"
    if not app_tsx.exists():
        app_title = html.escape(task.project_name).replace("{", "&#123;").replace("}", "&#125;")
        app_tsx.write_text(
            "import React from 'react';\n\n"
            "export default function App() {\n"
            "  return (\n"
            "    <div className=\"min-h-screen bg-slate-50 text-slate-900 p-8\">\n"
            "      <div className=\"max-w-4xl mx-auto bg-white rounded-xl shadow-sm border border-slate-200 p-6\">\n"
            f"        <h1 className=\"text-2xl font-bold text-slate-800\">{app_title}</h1>\n"
            "        <p className=\"text-slate-500 mt-2\">Módulos de la aplicación inicializados.</p>\n"
            "      </div>\n"
            "    </div>\n"
            "  );\n"
            "}\n",
            encoding="utf-8",
        )


def _write_real_e2e_script(workspace: Path) -> None:
    """Genera el orquestador E2E real: backend + migraciones + runner sin mocks de API."""
    e2e_dir = workspace / ".kosmo" / "e2e"
    e2e_dir.mkdir(parents=True, exist_ok=True)
    script = e2e_dir / "run-real.sh"
    if script.exists():
        return
    script.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        'ROOT="$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd)"\n'
        'BACKEND="$ROOT/src/backend"\n'
        'FRONTEND="$ROOT/src/frontend"\n'
        'py() {\n'
        '  if [ ! -x "$BACKEND/.venv/bin/python" ] && [ -f "$BACKEND/pyproject.toml" ]; then\n'
        '    (cd "$BACKEND" && uv venv --allow-existing --system-site-packages --python /usr/local/bin/python >/dev/null 2>&1) || true\n'
        '  fi\n'
        '  if [ ! -x "$BACKEND/.venv/bin/python" ]; then\n'
        '    echo "ERROR: el .venv del backend no tiene intérprete Python"; exit 1\n'
        '  fi\n'
        '  "$BACKEND/.venv/bin/python" "$@"\n'
        '}\n'
        'cd "$BACKEND"\n'
        'if [ "${KOSMO_E2E_RESET_DB:-1}" = "1" ]; then\n'
        '  py - <<\'PYRESET\'\n'
        'import os\n'
        'from pathlib import Path\n'
        'from sqlalchemy import create_engine, text\n'
        'from sqlalchemy.engine import make_url\n'
        'url = os.environ.get("DATABASE_URL", "").strip()\n'
        'if url.startswith("postgres://"):\n'
        '    url = "postgresql+psycopg://" + url[len("postgres://"):]\n'
        'elif url.startswith("postgresql://"):\n'
        '    url = "postgresql+psycopg://" + url[len("postgresql://"):]\n'
        'if url.startswith(("postgresql", "postgres")):\n'
        '    engine = create_engine(url)\n'
        '    with engine.begin() as conn:\n'
        '        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))\n'
        '        conn.execute(text("CREATE SCHEMA public"))\n'
        'elif url.startswith("sqlite"):\n'
        '    db_path_str = make_url(url).database or ""\n'
        '    if db_path_str and db_path_str != ":memory:":\n'
        '        db_path = Path(db_path_str)\n'
        '        db_path.parent.mkdir(parents=True, exist_ok=True)\n'
        '        for suffix in ("", "-wal", "-shm"):\n'
        '            Path(f"{db_path}{suffix}").unlink(missing_ok=True)\n'
        'PYRESET\n'
        'fi\n'
        'if [ -f alembic.ini ]; then py -m alembic -c alembic.ini upgrade head; fi\n'
        'LOG="${TMPDIR:-/tmp}/kosmo-e2e-api.log"\n'
        'ALLOW_DEV_SESSION=1 KOSMO_E2E=1 py -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 >"$LOG" 2>&1 &\n'
        'API_PID=$!\n'
        'cleanup() { kill "$API_PID" 2>/dev/null || true; wait "$API_PID" 2>/dev/null || true; }\n'
        'trap cleanup EXIT\n'
        'i=0\n'
        'while [ "$i" -lt 40 ]; do\n'
        '  if curl -sf --max-time 1 http://127.0.0.1:8000/health >/dev/null 2>&1; then break; fi\n'
        '  i=$((i + 1)); sleep 0.5\n'
        'done\n'
        'if [ "$i" -ge 40 ]; then echo "Backend no respondió para E2E"; cat "$LOG"; exit 1; fi\n'
        'cd "$FRONTEND"\n'
        'KOSMO_E2E_API_URL="http://127.0.0.1:8000" bun "$ROOT/.kosmo/e2e/runner.mjs"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)


def write_workspace_gitignore(workspace: Path) -> None:
    """Escribe el .gitignore canónico para evitar filtrar entornos, caché, .env o estado interno."""
    _remove_symlinks(workspace)
    (workspace / ".gitignore").write_text(
        "\n".join(
            [
                "node_modules/",
                ".venv/",
                "__pycache__/",
                "*.pyc",
                ".env",
                ".env.*",
                "*.env",
                "!.env.example",
                ".git/",
                "opencode.json",
                ".run.pid",
                ".pytest_cache/",
                ".ruff_cache/",
                ".mypy_cache/",
                "dist/",
                "build/",
                "*.db",
                "*.db-wal",
                "*.db-shm",
                "*.sqlite",
                "*.sqlite3",
                "*.egg-info/",
                ".opencode/",
                ".kosmo/",
                "",
            ]
        ),
        encoding="utf-8",
    )


def write_kosmo_verification_assets(
    workspace: Path,
    task: CodegenTask,
    docs: dict[str, Any] | None = None,
    *,
    overwrite_manifest: bool = True,
) -> None:
    """Reescribe de forma determinista los contratos y gates en `.kosmo/` antes de verificar."""
    docs_map = docs if docs is not None else task.documents
    stale_targets = [workspace / ".kosmo" / "e2e" / "run-real.sh"]
    if overwrite_manifest:
        stale_targets.append(workspace / ".kosmo" / "e2e" / "manifest.json")
    for stale_e2e in stale_targets:
        if stale_e2e.exists() or stale_e2e.is_symlink():
            stale_e2e.unlink(missing_ok=True)

    for spec in task.specs:
        spec_id = str(spec.get("id"))
        technical_raw = docs_map.get("specs", {}).get(spec_id, {}).get("technical_requirements")
        if not technical_raw:
            continue
        hidden_dir = workspace / ".kosmo" / "specs" / spec_id
        hidden_dir.mkdir(parents=True, exist_ok=True)
        if isinstance(technical_raw, (dict, list)):
            technical_raw = json.dumps(technical_raw, indent=2, ensure_ascii=False)
        (hidden_dir / "technical_requirements.json").write_text(
            str(technical_raw), encoding="utf-8"
        )
        with contextlib.suppress(TypeError, ValueError, json.JSONDecodeError):
            technical_value = json.loads(str(technical_raw))
            rendered_technical = render_technical_requirements(technical_value)
            (hidden_dir / "technical_requirements.md").write_text(
                rendered_technical,
                encoding="utf-8",
            )
            traceability = technical_value.get("traceability")
            if isinstance(traceability, dict):
                (hidden_dir / "traceability.json").write_text(
                    json.dumps(traceability, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
            quality = technical_value.get("quality")
            if isinstance(quality, dict):
                (hidden_dir / "quality.json").write_text(
                    json.dumps(quality, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                e2e = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
                if (
                    spec_id == str(task.spec_id or "")
                    and e2e.get("required")
                    and (workspace / "src" / "frontend" / "package.json").exists()
                ):
                    _write_real_e2e_script(workspace)
            ui = technical_value.get("ui") if isinstance(technical_value, dict) else None
            if spec_id == str(task.spec_id or "") and isinstance(ui, dict):
                e2e_dir = workspace / ".kosmo" / "e2e"
                e2e_dir.mkdir(parents=True, exist_ok=True)
                manifest_file = e2e_dir / "manifest.json"
                if overwrite_manifest or not manifest_file.exists() or manifest_file.stat().st_size == 0:
                    manifest_file.write_text(
                        json.dumps(ui, indent=2, ensure_ascii=False), encoding="utf-8"
                    )

    runner_src = Path(__file__).parent / "e2e_runner.mjs"
    if runner_src.exists():
        runner_dir = workspace / ".kosmo" / "e2e"
        runner_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(runner_src, runner_dir / "runner.mjs")

    gates_src = Path(__file__).parent / "static_gates.py"
    if gates_src.exists():
        kosmo_dir = workspace / ".kosmo"
        kosmo_dir.mkdir(parents=True, exist_ok=True)
        check_dst = kosmo_dir / "check.py"
        shutil.copy2(gates_src, check_dst)
        check_dst.chmod(0o755)
        (kosmo_dir / "spec_meta.json").write_text(
            json.dumps(
                {
                    "spec_id": task.spec_id,
                    "spec_name": task.spec_name,
                    "module_slug": ArchitectureContract.for_spec(task.spec_name, task.spec_id).module_slug,
                    "db_engine": get_db_target().engine_id,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    _remove_symlinks(workspace)


def write_large_prompt_to_file(workspace_dir: Path | None, prompt_text: str, threshold: int = 4000) -> str:
    """Guarda prompts extensos en `.kosmo/prompt.txt` cuando superan `threshold` para evitar límites de longitud CLI."""
    if workspace_dir is None or len(prompt_text) <= threshold:
        return prompt_text
    prompt_dir = workspace_dir / ".kosmo"
    prompt_dir.mkdir(parents=True, exist_ok=True)
    (prompt_dir / "prompt.txt").write_text(prompt_text, encoding="utf-8")
    return (
        "Lee el archivo .kosmo/prompt.txt en la raíz del workspace y ejecuta TODAS "
        "las instrucciones, reglas técnicas y criterios de aceptación que contiene paso a paso, "
        "implementando físicamente los cambios en src/."
    )


def write_workspace(workspace: Path, task: CodegenTask, docs: dict[str, Any]) -> None:
    _remove_symlinks(workspace)
    (workspace / "src").mkdir(parents=True, exist_ok=True)
    opencode_home = workspace / ".kosmo" / "opencode-home"
    opencode_home.mkdir(parents=True, exist_ok=True)
    # Sembrar la caché viva de models.dev para que OpenCode reconozca modelos recientes sin reconstruir la imagen.
    try:
        from app.core.pricing import PricingCatalogService

        opencode_cache_json = PricingCatalogService.get_opencode_models_cache_json()
        if opencode_cache_json:
            opencode_cache_dir = opencode_home / ".cache" / "opencode"
            opencode_cache_dir.mkdir(parents=True, exist_ok=True)
            (opencode_cache_dir / "models.json").write_text(opencode_cache_json, encoding="utf-8")
    except Exception:
        pass

    # Limpieza preventiva de subentornos y cachés efímeros residuales:
    # NUNCA se tocan archivos de código fuente (src/backend/backend, src/frontend/src, etc.),
    # asegurando que la generación incremental funcione sin interferencia de subentornos previos.
    for residual in (
        workspace / "src" / "backend" / ".venv",
        workspace / ".venv",
        workspace / ".pytest_cache",
        workspace / ".ruff_cache",
        workspace / "src" / "backend" / ".pytest_cache",
        workspace / "src" / "backend" / ".ruff_cache",
    ):
        if residual.exists():
            shutil.rmtree(residual, ignore_errors=True)

    write_base_scaffold(workspace, task)
    specs_dir = workspace / "specs"
    (specs_dir / "project").mkdir(parents=True, exist_ok=True)

    # opencode.json por nivel (se regenera en cada run)
    (workspace / "opencode.json").write_text(
        json.dumps(level_config(task.level), indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # .gitignore — excluye artefactos para que el push git nativo no suba basura
    write_workspace_gitignore(workspace)

    # Skills vendored (frontend/design/testing) → opencode las descubre desde el cwd.
    # Cada run regenera la copia (determinista; fuente: skills/NOTICE.md).
    skills_src = Path(__file__).parent / "skills"
    if skills_src.exists():
        shutil.rmtree(workspace / ".opencode", ignore_errors=True)
        for skill_dir in skills_src.iterdir():
            if not skill_dir.is_dir():
                continue
            dst_dir = workspace / ".opencode" / "skills" / skill_dir.name
            shutil.copytree(skill_dir, dst_dir, dirs_exist_ok=True)

    # README con comandos de verificación/ejecución
    (workspace / "README.md").write_text(project_readme(task), encoding="utf-8")

    # Despliegue (determinista, lo escribe KOSMO — nunca el agente): render.yaml + Dockerfile.
    # El módulo deployments sincroniza el render.yaml con la API de Render.
    write_deploy_files(workspace, task)

    # specs/project/*
    project_docs = docs.get("project", {})
    for key, repo_path in PROJECT_ROOT_SPEC_FILES.items():
        content = project_docs.get(key)
        if content:
            (workspace / repo_path).write_text(content, encoding="utf-8")
    write_manifest(workspace, task)

    visible_spec_ids: set[str] | None = None
    if task.spec_id is not None:
        visible_spec_ids = set(task.implemented_spec_ids)
        visible_spec_ids.add(task.spec_id)
        for changed_spec_id in getattr(task, "regeneration_changed_spec_ids", None) or []:
            if changed_spec_id:
                visible_spec_ids.add(changed_spec_id)

    # specs/{spec_id}/* (excluye borradores de specs posteriores aún sin código para aislar el run actual)
    for spec in task.specs:
        sid = str(spec.get("id") or "")
        if visible_spec_ids is not None and sid not in visible_spec_ids:
            stale_future_dir = specs_dir / sid
            if stale_future_dir.exists():
                shutil.rmtree(stale_future_dir, ignore_errors=True)
            continue
        spec_docs = docs.get("specs", {}).get(spec.get("id"), {})
        if not spec_docs:
            continue
        spec_dir = specs_dir / str(spec["id"])
        spec_dir.mkdir(parents=True, exist_ok=True)
        for doc_key, filename in SPEC_DIRECTORY_FILES.items():
            if doc_key == "tasks" and spec_docs.get("tasks_valid") is False:
                stale_tasks = spec_dir / filename
                if stale_tasks.exists():
                    stale_tasks.unlink(missing_ok=True)
                continue
            content = spec_docs.get(doc_key)
            if content:
                if isinstance(content, (list, dict)):
                    content = json.dumps(content, indent=2, ensure_ascii=False)
                (spec_dir / filename).write_text(str(content), encoding="utf-8")

    # Contrato técnico legible en specs/ para GitHub; artefactos internos en .kosmo/ via helper determinista.
    for spec in task.specs:
        spec_id = str(spec.get("id"))
        if visible_spec_ids is not None and spec_id not in visible_spec_ids:
            continue
        technical_raw = docs.get("specs", {}).get(spec_id, {}).get("technical_requirements")
        if not technical_raw:
            continue
        if isinstance(technical_raw, (dict, list)):
            technical_raw = json.dumps(technical_raw, indent=2, ensure_ascii=False)
        with contextlib.suppress(TypeError, ValueError, json.JSONDecodeError):
            technical_value = json.loads(str(technical_raw))
            rendered_technical = render_technical_requirements(technical_value)
            visible_spec_dir = workspace / "specs" / spec_id
            visible_spec_dir.mkdir(parents=True, exist_ok=True)
            (visible_spec_dir / "technical_requirements.md").write_text(
                rendered_technical,
                encoding="utf-8",
            )

    write_kosmo_verification_assets(workspace, task, docs)
    if getattr(task, "is_regeneration", False):
        from app.modules.codegen.regeneration_plan import write_regeneration_changes_brief

        write_regeneration_changes_brief(workspace, task, build_project_context(task, workspace))

    # AGENTS.md del workspace (reglas + DAG + steering + despliegue)
    dag_lines = "\n".join(
        f"- {spec_entry.get('name')}: {spec_entry.get('dependencies') or '—'}" for spec_entry in task.specs
    )
    (workspace / "AGENTS.md").write_text(
        "# Reglas del proyecto (generado por KOSMO)\n\n"
        "## Stack\n"
        "- Backend: FastAPI + uv (uv sync). Frontend: bun (bun install, bun run dev).\n"
        "- Prefiere bun/uv sobre npm/pip salvo que el proyecto lo exija.\n\n"
        "## DAG de módulos (specs)\n"
        f"{dag_lines or '- (sin specs)'}\n\n"
        "## Alcance por generación\n"
        f"Cada run implementa UNA área funcional (spec) (ver specs/{task.spec_id}/requirements.md) dentro de src/,\n"
        "consumiendo directamente los modelos de sus áreas upstream en 'src/backend/backend/<upstream_slug>/models.py'. No modificar módulos ajenos.\n"
        "- Arquitectura Canónica: Backend en src/backend/backend/<nombre_modulo>/ (se importa como `backend.<nombre_modulo>`).\n"
        "- Frontend en src/frontend/src/views/<nombre_modulo>/ y registro en App.tsx.\n"
        "- Configuración y Build: Si faltan archivos de configuración base (package.json, vite.config.ts, tsconfig.json, pyproject.toml) o dependencias para compilar y empaquetar, tienes autorización total para crearlos o ajustarlos antes de concluir.\n"
        f"{get_db_target().agents_db_rules}"
        "## Verificación incremental por capas (sin levantar servidores sueltos)\n"
        "Valida al terminar CADA capa (no esperes al final con todos los archivos sin probar):\n"
        "- Capa 1 (models + schemas): `uv run python -c \"import backend.<slug>.models, backend.<slug>.schemas\"` + `python3 .kosmo/check.py --stage schemas`\n"
        "- Capa 2 (backend + tests): `uv run python -m compileall backend` + `uv run python -c \"from backend.main import app\"` + `uv run ruff check .` + **solo los tests de esta spec** (`uv run pytest <archivos_test_del_modulo> -q`, y tests de otro módulo únicamente si modificaste su código) + `python3 .kosmo/check.py --stage backend`. NO corras toda la suite histórica acumulada dentro de OpenCode: KOSMO la ejecuta completa en Fase 4.\n"
        "- Capa 3 (frontend + build): usa alias prefijados al importar páginas en `App.tsx`, y valida con `bunx tsc --noEmit` + `bunx eslint .` (si existe config) + `bunx vitest run src/views/<modulo_slug>/` (o `bun run test` si es la spec inicial) + `bun run build` + `python3 .kosmo/check.py --stage frontend`\n"
        "- Cierre final: verifica `.kosmo/e2e/manifest.json` (BD vacía `/setup`, `@example.com`/`@empresa.com`, `expect_url` tras login/setup antes de `goto`) y ejecuta `python3 .kosmo/check.py --stage all` antes de emitir el resumen (sin ejecutar `--stage smoke`: lo corre SandboxVerifier).\n"
        "- Si el contrato técnico incluye UI, los tests de componentes son obligatorios; si incluye E2E, usa los flujos reales del manifiesto y prepara sus propios datos. Los flujos de solo lectura declaran `read_only: true`; el resto debe producir una mutación real. Nunca simules éxito ni conviertas 409/403/422 en éxito.\n"
        "- No agregues fallbacks caseros de JWT/hash/EmailStr para compensar un intérprete equivocado; corrige el entorno con uv.\n"
        "- PROHIBIDO levantar servidores manuales en segundo plano (`uvicorn &`, `vite dev`) ni correr `--stage smoke` o scripts ad-hoc de Playwright/Chromium/Alembic en bash: usa TestClient en pytest; KOSMO ejecuta migraciones, smoke y E2E real tras tu turno.\n\n"
        "## Skills disponibles (invócalas con la herramienta 'skill')\n"
        "- kosmo-self-review: protocolo obligatorio por micro-ciclos (schemas -> backend -> frontend -> all) con .kosmo/check.py.\n"
        "- frontend-design: directiva de diseño profesional adaptada al dominio con Tailwind CSS y Lucide Icons (evita monocromos y AI-slop).\n"
        "- test-driven-development: úsala para bugs y cambios pequeños; para el primer scaffold aplica tests contractuales positivos/negativos sin borrar código ya implementado.\n"
        "- backend-security: úsala si el contrato técnico tiene quality.has_auth=true; la autoridad debe ser el backend, nunca cabeceras X-Actor-* ni localStorage.\n"
        "- Portabilidad: usa rutas relativas y APIs multiplataforma; nada de `/tmp` fijo ni `NODE_ENV=...` en scripts.\n"
        "- verification-before-completion: muestra evidencia real (N passed, 0 errores) antes de declarar terminado.\n"
        "- systematic-debugging: úsala ante cualquier bug o test rojo.\n\n"
        "## Despliegue (Render)\n"
        f"{deploy_rules_for(task.stack)}\n\n"
        "## Convenciones (steering)\n"
        f"{project_docs.get('steering', '')}\n",
        encoding="utf-8",
    )
