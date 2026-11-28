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

from app.modules.codegen.alembic_templates import (
    ALEMBIC_ENV,
    ALEMBIC_INI,
    DATABASE_PY,
    SCRIPT_PY_MAKO,
)
from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.project_context import build_project_context
from app.modules.codegen.schemas import CodegenTask
from app.modules.codegen.technical_requirements import (
    render_markdown as render_technical_requirements,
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


def _slugify(name: str, salt: str | None = None) -> str:
    """Slug determinista para nombres de servicios/URLs de Render ([a-z0-9-])."""
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    if salt:
        clean_salt = re.sub(r"[^a-z0-9]+", "", str(salt).strip().lower())[:6]
        if clean_salt and not s.endswith(clean_salt):
            s = f"{s[:25]}-{clean_salt}".strip("-") if s else clean_salt
    s = s[:40].strip("-")
    return s or "app"


DEPLOY_RULES_FASTAPI_REACT = (
    "REGLAS DE DESPLIEGUE (código deployable en Render):\n"
    "1. backend/database.py: usa DATABASE_URL del entorno. En producción Render usa PostgreSQL; "
    "SQLite solo se usa en pruebas locales aisladas; PostgreSQL es el motor de producción y verificación. Todos los modelos SQLAlchemy del módulo deben heredar de backend.database.Base.\n"
    "2. backend/main.py: CORSMiddleware es OBLIGATORIO. Conserva allow_origins desde BACKEND_CORS_ORIGINS y allow_credentials=True (nunca uses allow_origin_regex wildcard como https://.*\\.onrender\\.com con allow_credentials=True). "
    "NUNCA elimines ni comentes el middleware de CORS al registrar los routers.\n"
    "3. backend/main.py: endpoint GET /health que devuelva {\"status\": \"ok\"} (health check de Render).\n"
    "4. frontend: ESTÁ ESTRICTAMENTE PROHIBIDO usar 'http://localhost' o 'http://127.0.0.1' en componentes, hooks o páginas. "
    "En producción (Render) el frontend corre en el navegador del usuario y no puede alcanzar localhost.\n"
    "5. frontend/src/api/client.ts: TODO request al backend DEBE importar y usar `apiRequest` de `src/api/client.ts` "
    "(o `@/api/client`). apiRequest ya normaliza URLs, maneja VITE_API_URL y absorbe arranques en frío de Render.\n"
    "6. backend: Todos los routers de módulos funcionales se registran en main.py con prefijo `/api/{modulo}`.\n"
    "7. El paquete Python del backend DEBE importarse como `backend.main` (carpeta src/backend/backend/ con __init__.py y main.py) — "
    "el Dockerfile canónico ejecuta migraciones y `uvicorn backend.main:app`. NO uses otros nombres de paquete.\n"
    "8. El build del frontend debe generar dist/ con `bun run build` (coincide con staticPublishPath).\n"
    "9. Toda navegación del frontend usa Link/useNavigate de react-router: PROHIBIDO <a href> o window.location.\n"
    "10. SECRET_KEY (si el backend firma tokens/cifra): léela del env SECRET_KEY; sin default débil hardcodeado en producción.\n"
    "11. El título/nombre visible de la app usa el NOMBRE DEL PROYECTO (no el dominio de la spec).\n"
    "12. PROHIBIDO modificar render.yaml o Dockerfile (los escribe KOSMO; se validan antes del push).\n"
    "13. PROHIBIDO usar Base.metadata.create_all como mecanismo de producción. El esquema se crea y evoluciona "
    "con migraciones Alembic versionadas.\n"
    "14. El proyecto generado incluye `src/backend/alembic.ini` y `src/backend/migrations/`. No los elimines ni "
    "modifiques migraciones anteriores; KOSMO ejecuta `alembic revision --autogenerate` después del agente.\n"
    "15. SQLite solo se usa para pruebas locales aisladas. La verificación y Render usan PostgreSQL.\n"
    "16. No ejecutes migraciones contra SQLite ni crees `app.db` como base de verificación. KOSMO usa un PostgreSQL efímero.\n"
)


def _dockerfile_fastapi_react() -> str:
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
        'CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head && uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]\n'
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


def _render_yaml_fastapi_react(slug: str) -> str:
    return (
        "# Blueprint de Render generado por KOSMO (NO modificar manualmente).\n"
        "# Los nombres de servicio son deterministas: {slug}-api / {slug}-web\n"
        "# -> URLs https://{slug}-api.onrender.com y https://{slug}-web.onrender.com\n"
        "# PostgreSQL Free persiste los datos, pero Render lo elimina 30 días después\n"
        "# de su creación. Para producción real: plan pago o PostgreSQL externo.\n"
        "databases:\n"
        f"  - name: {slug}-db\n"
        "    plan: free\n"
        f"    databaseName: {slug.replace('-', '_')}\n"
        "services:\n"
        "  - type: web\n"
        f"    name: {slug}-api\n"
        "    runtime: docker\n"
        "    dockerfilePath: ./Dockerfile\n"
        "    plan: free\n"
        "    healthCheckPath: /health\n"
        "    envVars:\n"
        "      - key: DATABASE_URL\n"
        "        fromDatabase:\n"
        f"          name: {slug}-db\n"
        "          property: connectionString\n"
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
        "    rootDir: src/frontend\n"
        "    buildCommand: bun install && bun run build\n"
        "    staticPublishPath: ./dist\n"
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
        "deploy_rules": DEPLOY_RULES_FASTAPI_REACT,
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


def render_yaml_for(stack: str, slug: str) -> str:
    fn: Callable[[str], str] = stack_config(stack)["render_yaml"]
    return fn(slug)


def dockerfile_for(stack: str) -> str:
    fn: Callable[[], str] = stack_config(stack)["dockerfile"]
    return fn()


def deploy_rules_for(stack: str) -> str:
    return str(stack_config(stack)["deploy_rules"])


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
    implemented = implemented_spec_ids or set()
    return {
        "specs": [
            {
                "id": s.get("id"),
                "name": s.get("name"),
                "position": s.get("position", i),
                "dependencies": s.get("dependencies") or [],
                "implemented": (s.get("id") in implemented),
            }
            for i, s in enumerate(specs)
        ]
    }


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
    """Instrucciones de verificación del código generado por nivel (sin levantar servidores)."""
    if level == "static-pure":
        return (
            "VERIFICACIÓN (static-pure):\n"
            "No ejecutes comandos. Revisa tu código con razonamiento: errores de sintaxis obvios, "
            "imports rotos y consistencia con los contratos de la spec."
        )

    if level == "static-lint":
        return (
            "VERIFICACIÓN (static-lint):\n"
            "1. Solo están permitidos linters/compilación estática en bash: `cd src/backend && ruff check .`, "
            "`cd src/frontend && bunx tsc --noEmit`, `python3 -m py_compile ...` / `python3 -m compileall src/backend`.\n"
            "2. NO ejecutes `uv sync`, `pytest`, `bun run build` ni levantes servidores.\n"
            "3. Revisa contratos e imports y corrige cualquier error de lint o tipos."
        )

    rules = [
        "VERIFICACIÓN INCREMENTAL Y RÁPIDA (capa por capa, sin lecturas ni re-ejecuciones redundantes):",
        "0. PROHIBIDO leer `.kosmo/check.py`, `.kosmo/e2e/runner.mjs`, `.kosmo/e2e/run-real.sh` o archivos base (`database.py`, `alembic.ini`, `migrations/env.py`, `pyproject.toml`, `vite.config.ts`, `tsconfig.json`, `vitest.config.ts`, `package.json`, `render.yaml`, `Dockerfile`) salvo que falle un build; NUNCA ejecutes `find` sin excluir `.kosmo`/`.venv`/`node_modules`, ni escribas scripts manuales de Playwright/Chromium/proxy o inspección `alembic`/`Base.metadata` en bash (KOSMO ya corre migraciones, smoke y E2E real al terminar). Lee una sola vez `specs/` y `.kosmo/e2e/manifest.json` y empieza a escribir código agrupando archivos independientes en lotes paralelos por turno.",
        "   - Resumen de `.kosmo/check.py`: `--stage schemas` valida `min_length>=8` en password, `String(N)` >= max regex y rutas canónicas; `--stage backend` valida `/health`, CORS, `Depends` de auth simétrico en rutas hermanas, cero `X-Actor-*`, no auto-llamar `/auth/dev-session` en frontend si hay login real y trazabilidad; `--stage frontend` valida `VITE_API_URL`, cero `localhost`, paridad API-UI y `data-testid`/`name=` del manifiesto E2E.",
        "   - Agrupa los tests backend en **2 a 4 archivos** (p. ej. por área o bloque) usando `@pytest.mark.parametrize` y los tests frontend en **1 a 2 archivos** `*.test.tsx` (evita crear 7+ micro-archivos de tests ni partir servicios sin necesidad). NO crees un `e2e-manifest.json` duplicado dentro de `src/frontend/`; el único manifiesto E2E ejecutado es `.kosmo/e2e/manifest.json`.",
        "   - Capa 1 (models.py + schemas.py): `cd src/backend && uv sync && uv run python -c \"import backend.<slug>.models, backend.<slug>.schemas\"` y luego `python3 .kosmo/check.py --stage schemas` desde la raíz.",
        "   - Capa 2 (services.py + routes.py + tests): corre `uv run ruff check . && uv run python -m compileall backend && uv run python -c \"from backend.main import app\"` y SOLO los tests nuevos de esta spec (`uv run pytest <archivos_test_del_modulo> -q`, p. ej. `tests/test_<modulo>*.py`, más tests de otro módulo únicamente si modificaste su código), y luego `python3 .kosmo/check.py --stage backend` desde la raíz. NO desperdicies turnos corriendo toda la suite histórica acumulada en OpenCode: Fase 4 de KOSMO ejecuta la regresión completa en PostgreSQL justo después de tu turno.\n"
        "   - Capa 3 (views React + App.tsx + tests): `cd src/frontend && bun install && bunx tsc --noEmit && bunx vitest run src/views/<modulo_slug>/ && bun run build` (en la primera spec o si tocaste vistas previas usa `bun run test`; `bunx eslint .` SOLO si existe config de eslint) y luego `python3 .kosmo/check.py --stage frontend` desde la raíz.\n"
        "   - Capa 4 (cierre único sin repetir suites completas ni simular E2E por script): ejecuta `python3 .kosmo/check.py --stage all` desde la raíz; solo vuelve a correr `ruff`/tests del módulo/`tsc`/`build` si modificaste archivos después de Capa 2 o 3.",
        "1. Instala dependencias: uv sync (backend) y bun install (frontend, si aplica).",
        "2. Verificación estática (siempre con el entorno del proyecto, no con el Python del sistema):",
        '   - backend: uv run python -m compileall backend && uv run python -c "from backend.main import app"',
        "   - backend: uv run ruff check .",
        "   - frontend: bunx tsc --noEmit (y bunx eslint . solo si existe eslint config).",
    ]
    if level == "full":
        rules += [
            "3. Tests dinámicos (sin servidor): ejecuta solo los tests del módulo actual en `uv run pytest <archivos_test_del_modulo> -q` y `bunx vitest run src/views/<modulo_slug>/` (o `bun run test` si es la spec inicial); KOSMO ejecutará toda la regresión incremental en Fase 4. "
            "Usa `@pytest.mark.parametrize` para casos equivalentes (ej. cuenta suspendida vs desactivada) manteniendo "
            "todos los nombres `test_...` obligatorios del contrato sin repetir boilerplate innecesario.",
            "4. Build de producción: bun run build (valida el empaquetado sin dev server).",
            "5. PROHIBIDO TERMINANTEMENTE levantar servidores sueltos o en segundo plano (uvicorn &, vite dev,"
            "   fastapi dev, python -m http.server): para validar endpoints usa TestClient/httpx en pytest. "
            "NO necesitas correr `--stage smoke`: KOSMO ejecuta smoke, migraciones PostgreSQL y E2E real en contenedor aislado al terminar tu turno.",
            "6. SKILLS: si `skill` falla por permisos (`tar`), NO reintentes ni pierdas turnos leyéndolas todas; las reglas clave de `kosmo-self-review`, `backend-security`, `frontend-design` y `systematic-debugging` ya están integradas arriba.",
        ]
    else:
        rules.append("3. PROHIBIDO levantar servidores o ejecutar la aplicación.")
    rules.append(
        "7. MIGRACIONES Y BD: no escribas migraciones manualmente ni modifiques "
        "migraciones existentes; tampoco ejecutes `alembic revision/upgrade/downgrade` temporales ni loops largos "
        "sobre Postgres durante tu turno. KOSMO ejecuta `alembic` y verificación PostgreSQL completa al finalizar. "
        "En `src/backend/tests/conftest.py`, lee `TEST_DATABASE_URL` o `KOSMO_POSTGRES_DEV_URL` del entorno "
        "(usa SQLite solo como fallback si no están definidas), fija `os.environ.setdefault('TESTING', '1')` antes de importar la app "
        "(para que el hashing `scrypt` use `N=2**10` solo en tests manteniendo `N=2**14` en producción), incluye un fixture "
        "`@pytest.fixture(scope='session', autouse=True)` que si faltan tablas en `engine` ejecute `Base.metadata.create_all(bind=engine)` "
        "al iniciar y `Base.metadata.drop_all(bind=engine)` al finalizar la sesión de tests (la prohibición de `create_all` es solo para "
        "código de producción en `src/backend/backend/`, nunca para `tests/conftest.py`), y en la limpieza entre tests "
        "limpia PostgreSQL con un solo `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` (dejando el bucle `DELETE` solo para SQLite)."
    )
    rules.append(
        "8. BASE DE DATOS: no ejecutes migraciones contra SQLite ni crees "
        "`app.db` como base de verificación."
    )
    rules.append(
        "9. COHERENCIA MULTI-MÓDULO (`shared/`): en backend reutiliza la tabla única de auditoría/accesos denegados y "
        "extiende permisos en el RBAC base (`roles.permisos` / `requerir_permiso`) en lugar de duplicar tablas por módulo; "
        "en operaciones compuestas entre módulos haz `db.flush()` en sub-servicios y un solo `db.commit()` en el orquestador "
        "con orden canónico de locks `with_for_update()`; nunca uses `assert` en `services.py` (usa validación explícita + `HTTPException`). "
        "En frontend centraliza `errores.ts` y `guardas.tsx` (`data-testid=\"acceso-bloqueado\"` + enlace `\"/\"`) en `src/frontend/src/shared/`, "
        "nunca dejes `bloqueado=true` permanente ante `409`/`422`, protege llamadas secundarias por rol en paneles compartidos "
        "y conserva enlaces visibles en la navegación global para TODOS los módulos registrados en `App.tsx`."
    )
    rules.append("Corrige TODOS los errores reportados antes de terminar.")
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
        module_name = _slugify(task.spec_name).replace("-", "_")
    return module_name or "modulo", new_files


def _format_tasks_execution_rule(task: CodegenTask) -> str:
    spec_docs = task.documents.get("specs", {}).get(task.spec_id, {})
    spec_tasks = spec_docs.get("tasks")
    if not spec_tasks or spec_docs.get("tasks_valid") is False:
        return ""
    return (
        f"0. PLAN DE TAREAS PRESCRIPTIVO Y SECUENCIAL (specs/{task.spec_id}/tasks.md):\n"
        f"Tu guía de ingeniería obligatoria es el plan de tareas detallado en `specs/{task.spec_id}/tasks.md` "
        f"y su contrato estructurado en `specs/{task.spec_id}/tasks.json`. "
        "Ejecuta de forma secuencial y estricta cada una de las tareas: "
        "primero modelos de persistencia (Fase 1), luego rutas y lógica API (Fase 2), "
        "después vistas e interfaz de usuario (Fase 3), y finalmente verificación automatizada (Fase 4). "
        "Cada tarea declara explícitamente el requisito EARS que satisface y los archivos específicos a tocar.\n\n"
    )


def build_prompt(task: CodegenTask) -> str:
    if not task.spec_id:
        return (
            "Genera el scaffold base del proyecto en src/ siguiendo el steering de "
            "specs/project/steering.md, el roadmap y las convenciones (stack: bun/uv). "
            "Crea la estructura backend+frontend y un README con las instrucciones de "
            "verificación y ejecución.\n"
            "REUTILIZACIÓN: si src/ ya contiene archivos de una ejecución anterior de este "
            "scaffold (p.ej. una ejecución interrumpida), reutilízalos y corrige SOLO lo que "
            "falte o falle — no reescribas todo desde cero.\n\n"
            f"{verification_rules(task.level)}\n\n"
            f"{deploy_rules_for(task.stack)}"
        )

    deps = next((s for s in task.specs if s.get("id") == task.spec_id), {})
    spec_names = {s.get("id"): (s.get("name") or s.get("id")) for s in task.specs if s.get("id")}
    dep_ids = [d for d in (deps.get("dependencies") or []) if isinstance(d, str)]
    dep_pairs = [(d, str(spec_names.get(d) or d)) for d in dep_ids]
    dep_lines = "\n".join(
        f"- El área funcional previa '{n}' ya está implementada en "
        f"'src/backend/backend/{ArchitectureContract.for_spec(n, d).module_slug}/'. "
        f"Inspecciona directamente sus archivos 'models.py' y 'routes.py' en disco para importar sus modelos o usar sus ForeignKeys."
        for d, n in dep_pairs
    )

    implemented_names = [
        s.get("name") for s in task.specs
        if s.get("id") in task.implemented_spec_ids and s.get("id") != task.spec_id
    ]
    implemented_line = (
        f"Módulos ya implementados en src/ (NO modificar su código): {', '.join(implemented_names)}."
        if implemented_names else ""
    )

    contract = ArchitectureContract.for_spec(task.spec_name, task.spec_id)
    module_name, new_files = _extract_module_hints(task, contract)
    files_hint = "\n".join(f"   - {f}" for f in new_files[:15]) if new_files else ""
    files_section = (
        f"\nArchivos clave definidos en la especificación:\n{files_hint}\n"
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
                "OBSERVACIONES E2E PREVIAS DEL CONTRATO (corregir en `.kosmo/e2e/manifest.json` durante esta pasada):\n"
                + "\n".join(f"- {note}" for note in e2e_notes)
                + "\n\n"
                if e2e_notes
                else ""
            )
            rendered_tech = render_technical_requirements(parsed_tech)
            if len(rendered_tech) > 10_000 and task.spec_id:
                req_index_lines: list[str] = []
                for req in parsed_tech.get("requirements") or []:
                    if not isinstance(req, dict):
                        continue
                    rid = str(req.get("id") or "REQ")
                    goal = str(req.get("business_goal") or "").strip()
                    apis = ", ".join(str(a) for a in (req.get("api_contracts") or [])[:4])
                    n_tests = len(req.get("required_tests") or [])
                    req_index_lines.append(
                        f"- {rid}: {goal}"
                        + (f" | API: {apis}" if apis else "")
                        + (f" | tests obligatorios: {n_tests}" if n_tests else "")
                    )
                ui_routes = ", ".join(str(r) for r in ((parsed_tech.get("ui") or {}).get("routes") or [])[:16])
                body_tech = (
                    f"Contrato técnico completo en disco: lee `specs/{task.spec_id}/technical_requirements.md` "
                    "(contiene TODOS los criterios AC, contratos API/datos/seguridad y nombres exactos `test_...` obligatorios).\n"
                    + (f"Rutas UI declaradas: {ui_routes}\n" if ui_routes else "")
                    + "Índice de requisitos:\n"
                    + "\n".join(req_index_lines)
                )
            else:
                body_tech = rendered_tech
            technical_section = (
                "=== CONTRATO TÉCNICO OCULTO (OBLIGATORIO) ===\n"
                + notes_block
                + body_tech
                + "\n"
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            technical_section = (
                "=== CONTRATO TÉCNICO OCULTO (OBLIGATORIO) ===\n"
                f"{technical_raw}\n"
            )
    planning_rule = (
        "8. EJECUCIÓN ESTRICTA DEL PLAN DE TAREAS: La Regla 0 es prescriptiva. "
        "Implementa cada tarea en orden, respeta los archivos indicados y mapea cada cambio "
        "al requisito EARS que declara. No improvises un plan alternativo ni omitas tareas. "
        "Si una tarea declara un archivo concreto y tu implementación vive en otro archivo canónico, "
        "crea también el archivo declarado como re-export mínimo para que la trazabilidad no falle; "
        "nunca dejes una tarea sin su path declarado.\n"
        if tasks_rule
        else (
            "8. AUTO-PLANIFICACIÓN Y CONVENCIONES: Sigue specs/project/steering.md (stack bun/uv). "
            "Traza mentalmente tu plan de construcción (1. Modelos SQLAlchemy y esquemas Pydantic -> "
            "2. Servicios de negocio y routers FastAPI -> 3. Vistas React completas con Tailwind -> "
            "4. Registro en main.py y App.tsx -> 5. Build y Tests). No requieres listas de tareas "
            "externas: tú planificas y ejecutas de inmediato.\n"
        )
    )

    return (
        f"Implementa el módulo funcional '{task.spec_name}' del proyecto.\n\n"
        "REGLAS ESTRICTAS:\n"
        f"{technical_section}"
        f"{project_context}\n"
        f"{tasks_rule}"
        "1. PROHIBICIÓN TERMINANTE DE SALIDA PREMATURA O RESPUESTAS DE SOLO TEXTO:\n"
        "Está TERMINANTEMENTE PROHIBIDO terminar tu turno emitiendo únicamente explicaciones, resúmenes, lecturas "
        "o planes de acción sin haber invocado herramientas de creación o edición de código (`write` / `edit`). "
        "Tu tarea NO es responder con un resumen de lo que leíste; tu tarea es IMPLEMENTAR FÍSICAMENTE "
        "todo el código funcional en el disco. No te detengas hasta haber escrito los modelos, esquemas, servicios, "
        "rutas y vistas correspondientes.\n\n"
        "2. INFRAESTRUCTURA BASE YA CONFIGURADA E INTEGRACIÓN:\n"
        "El esqueleto base ya viene listo y NO necesitas perder turnos inspeccionando su boilerplate: "
        "`src/backend/backend/database.py` exporta `Base`, `SessionLocal` y `get_db`; "
        "`src/backend/backend/main.py` crea `app = FastAPI(...)`, configura CORS y `GET /health`; "
        "`src/frontend/src/api/client.ts` exporta `apiRequest` (con `credentials: 'include'` y `VITE_API_URL || '/api'`); "
        "`src/frontend/vite.config.ts` configura alias `@ -> ./src` y proxy `/api -> localhost:8000`; "
        "`src/frontend/vitest.config.ts` configura `jsdom`, `globals: true` y `setupFiles: ['./src/test/setup.ts']`; "
        "`src/frontend/src/App.tsx` monta el router React raíz. "
        "Si existen módulos upstream declarados abajo (spec incremental), lee únicamente sus `models.py`/`routes.py` y `App.tsx` para integrarte.\n\n"
        "3. REGLA DE REUTILIZACIÓN:\n"
        f"Reutiliza la infraestructura base existente (`database.py`, configuración de CORS, scripts de `package.json`), pero "
        f"NO omitas la implementación de este módulo. Si los archivos funcionales propios de '{task.spec_name}' no existen o "
        "están vacíos, CRÉALOS inmediatamente con su lógica completa.\n\n"
        "4. RUTAS RELATIVAS OBLIGATORIAS: Usa SIEMPRE rutas de archivo relativas que inicien con src/ "
        "(por ejemplo: `src/backend/...` o `src/frontend/...`). PROHIBIDO usar rutas absolutas "
        "o que comiencen con `/workspaces/`.\n\n"
        f"{contract.render_for_prompt()}\n"
        f"5. ARQUITECTURA CANÓNICA DETERMINISTA Y FLEXIBILIDAD DOMINIAL:\n"
        f"Implementa físicamente el módulo en src/ respetando la arquitectura modular de KOSMO:\n"
        f"   - Backend: Crea el paquete del módulo en `src/backend/backend/{module_name}/` con sus componentes:\n"
        f"     * `src/backend/backend/{module_name}/__init__.py`\n"
        f"     * `src/backend/backend/{module_name}/models.py` (modelos SQLAlchemy vinculados a `backend.database.Base`)\n"
        f"     * `src/backend/backend/{module_name}/schemas.py` (esquemas Pydantic para request/response)\n"
        f"     * `src/backend/backend/{module_name}/services.py` (lógica y consultas a la base de datos)\n"
        f"     * `src/backend/backend/{module_name}/routes.py` (APIRouter con endpoints REST del módulo)\n"
        f"   - FLEXIBILIDAD ESTRUCTURAL: Si el dominio del proyecto o las tareas requieren módulos auxiliares, utilitarios de cálculo, exportación de reportes o clientes de servicios externos, crea esos archivos dentro de `{contract.backend_dir}/` o `{contract.frontend_dir}/`. PROHIBIDO crear rutas de compatibilidad fuera del contrato.\n"
        f"   - Integración en el Backend: Registra obligatoriamente el router en `src/backend/backend/main.py` mediante:\n"
        f"     `from backend.{module_name}.routes import router as {module_name}_router`\n"
        f"     `app.include_router({module_name}_router, prefix=\"/api/{module_name}\", tags=[\"{task.spec_name}\"])`\n"
        f"     Mantén siempre en `src/backend/backend/main.py` el endpoint GET /health devolviendo {{\"status\": \"ok\"}} y CORS.\n"
        f"   - Frontend e Integración en la UI (PARIDAD TOTAL CON BACKEND Y COBERTURA DE UI OBLIGATORIA):\n"
        f"     * UBICACIÓN CANÓNICA: Crea las vistas y componentes interactivos del módulo en `src/frontend/src/views/{module_name}/` y vincúlalos en `src/frontend/src/App.tsx` con su ruta correspondiente.\n"
        f"       Al importar páginas en `src/frontend/src/App.tsx`, usa SIEMPRE alias prefijados con el módulo (p. ej. `import ComprasOrdenesPage from './views/compras_y_abastecimiento/OrdenesPage'`) para evitar colisiones `TS2300` con páginas homónimas de módulos previos (`AlertasPage`, `OrdenesPage`, `FaltantesPage`, `AccesosDenegadosPage`, etc.).\n"
        f"       Si ya existe un shell/navbar/sidebar o `DashboardPage` compartido de un módulo anterior, AGREGA allí el enlace/tarjeta visible hacia la ruta principal de este módulo respetando roles/permisos Y CONSERVA/REPÓN los accesos visibles hacia TODOS los módulos previos registrados en `App.tsx` para que ninguno quede huérfano. PROHIBIDO alterar la redirección post-login de módulos previos (`destinoPorPermisos`) solo para favorecer un E2E: el flujo E2E debe navegar explícitamente a la ruta deseada.\n"
        f"     * PAGINACIÓN E INTEGRIDAD: si un listado consume un endpoint paginado (`total`, `page`/`page_size` o `limite`/`desplazamiento`), renderiza controles reales de paginación o buscador server-side cuando `total` supere el tamaño de página. En relaciones jerárquicas (p. ej. BOM o categorías padre-hijo), valida unicidad case-insensitive de códigos y ciclos transitivos (`A -> B -> A`), no solo autoinclusión directa.\n"
        f"     * DISTRIBUCIÓN DE ESFUERZO 50/50: Distribuye tu tiempo equitativamente: 50% Backend y 50% Frontend. Un backend con decenas de endpoints no tiene valor si el frontend solo tiene una pantalla de bienvenida o un dashboard vacío. Los verificadores de KOSMO rechazarán la entrega si los endpoints de la API no tienen vista en React.\n"
        f"     * COBERTURA TOTAL DE RECURSOS EN UI: Por cada entidad o recurso gestionado en el backend de este módulo (ej. {module_name}, usuarios, etc.):\n"
        f"       1. Crea componentes de tabla o listado completos que consuman `GET /api/{module_name}` con datos reales, columnas claras, badges de estado y botones de acción.\n"
        f"       2. Crea formularios o modales de alta y edición que consuman `POST` y `PUT` con validación de campos.\n"
        f"       3. Conecta botones de acción (eliminar, cambiar estado, renovar, cambio de rol, sincronización masiva `/sync`, login o selector `/auth/token` si existe) hacia TODOS los endpoints de `routes.py` usando `apiRequest`. Prohibido dejar endpoints del backend sin interfaz, funciones exportadas en `src/frontend/src/api/` sin uso ni rutas en `App.tsx` sin enlace visible.\n"
        f"       4. Cubre todas las transiciones de estado equivalentes en la UI (p. ej. reactivar tanto suspendida como desactivada, aprobar/rechazar/cerrar), deshabilita botones/selects durante peticiones async, oculta/bloquea acciones incompatibles con registros protegidos o inmutables, envía explícitamente `null`/`\"\"` en `PUT`/`PATCH` al vaciar campos opcionales y resincroniza los inputs tras guardar (y reinícialos al cambiar `:id`), usa `<form noValidate>` para mostrar errores `422` del servidor, usa el parámetro `:id` de `useParams()` llamando al endpoint por ID real (`GET /.../{{id}}`) en vistas parametrizadas (NO `/me` ni llames a endpoints exclusivos de admin como `GET /users` desde vistas de otros roles; resuelve la identidad actual vía `GET /auth/me`), separa en bloques `try/catch` independientes la carga del recurso propio/principal (ej. perfil propio) de consultas secundarias relacionadas (ej. tutor o detalle asociado) para que un `403` secundario no oculte ni bloquee la vista principal, mapea las claves exactas de errores `422` del backend con `extractFieldErrors` (nunca JSON crudo), mantiene montados los `data-testid` aunque esté guardando (y si pasas `data-testid` a un componente wrapper compartido de un módulo previo como `Tarjeta`, verifica que propague `...props` o coloca `data-testid` sobre un `<div>`/`<table>` nativo), prohíbe fabricar datos dummy al enviar formularios vacíos y NUNCA renderices estados vacíos (`*-empty`) ni `.catch(() => null)` mientras exista un error HTTP activo.\n"
        f"       5. Prohibido terminantemente dejar 'dashboards vacíos' o solo mensajes de texto estático. Si creas un Dashboard o Home, debe incluir la navegación y tarjetas interactivas hacia las vistas funcionales de este módulo.\n"
        f"     * ESTILO PROFESIONAL CON TAILWIND CSS Y LUCIDE: Usa la skill `frontend-design`. El proyecto ya cuenta con Tailwind CSS v3, PostCSS y `lucide-react` preconfigurados en `package.json`, `tailwind.config.js` y `src/index.css`.\n"
        f"       PROHIBIDO usar estilos inline `style={{ ... }}`. Usa clases de Tailwind (`bg-white`, `rounded-xl`, `shadow-sm`, `border`, `border-slate-200`, `text-slate-800`).\n"
        f"       Adapta la paleta sobria al dominio del proyecto (salud/veterinaria: acentos esmeralda/teal; biblioteca/educación: índigo/azul pizarra; inventario/logística: azul acero/ámbar; finanzas: cobalto/verde).\n"
        f"     * IMPORTANTE PARA LLAMADAS AL BACKEND: Importa SIEMPRE `apiRequest` desde `@/api/client` o `./api/client` / `../api/client`.\n"
        f"       ESTÁ TERMINANTEMENTE PROHIBIDO usar fetch directo con 'http://localhost' o 'http://127.0.0.1' en ninguna parte del frontend.\n"
        f"       Usa siempre `apiRequest('/api/{module_name}/...')` o `apiRequest('/{module_name}/...')` (apiRequest normaliza y absorbe reintentos de cold start de Render).\n"
        f"     * CALIDAD FRONTEND OBLIGATORIA: si el contrato técnico indica UI, crea tests de componentes en `src/frontend/src/**/*.test.tsx` con Vitest + Testing Library (importados desde `vitest.config.ts`). Cubre formularios, guards por rol, estados loading/empty/error, acciones principales y al menos casos negativos (`422` por campo, `403`, `409`). Añade `data-testid` estables también en estados vacíos iniciales (p. ej. si E2E espera `*-list`, ese `data-testid` debe existir incluso con 0 registros). No uses mocks de la API propia en E2E.\n"
        f"     * E2E REAL (ALINEADO DESDE ESTA PASADA): revisa `.kosmo/e2e/manifest.json` antes de terminar y estás AUTORIZADO desde esta pasada inicial a ajustarlo (manteniendo los `id` de flujos de `quality.json`) para que sea 100% ejecutable sobre una BD recién migrada vacía: (a) completa `/setup` y crea usuarios/datos base vía UI o pasos `api` (`capture` + `${{var}}`) antes de `/login`; (b) usa emails con dominio estándar (`@example.com` o `@empresa.com`, NUNCA `.test`/`.invalid`/`.local` porque `EmailStr` los rechaza con 422); (c) si un flujo cambia de usuario respecto al flujo anterior, cierra sesión (`api` `POST /auth/logout` o logout UI) antes de ir a `/login`; (d) tras cualquier `click` de submit en `/login` o `/setup`, pon `expect_visible` sobre un selector autenticado común (p. ej. botón logout / usuario en sesión) o `expect_url` coincidente con la ruta real `destinoPorPermisos` de ese rol (NO asumas que un rol transversal como gerencia aterriza directo en el módulo nuevo) ANTES del siguiente `goto`; y (e) verifica que toda entidad/código usado en flujos posteriores haya sido creado antes en el mismo manifiesto. Marca los flujos de solo lectura con `read_only: true`; los demás deben producir una mutación real (POST/PATCH/PUT/DELETE). PROHIBIDO usar placeholders o convertir 409/403/422 esperados en éxito. Cita testids con espacios/@ y usa `api` solo para precondiciones, nunca para simular la operación bajo prueba.\n"
        f"     * PORTABILIDAD WINDOWS/MAC/LINUX: los scripts de `package.json` y archivos de test/setup (`setup.ts`, `vitest.config.ts`) NO deben asignar `NODE_ENV=...` ni usar `process.env.NODE_ENV = 'test'`. En pytest usa `tmp_path`/`tempfile`, nunca rutas fijas `/tmp`.\n"
        f"     * SEGURIDAD, INTEGRIDAD DE DATOS Y CONCURRENCIA: si `quality.has_auth=true` y no existe ya autenticación en un módulo upstream (si ya existe en `src/`, reutiliza sus dependencias `get_current_user` / `/auth/login` / `AuthContext` sin duplicar `/setup` ni `/auth/login`), implementa autenticación real (`password_hash`, `POST /auth/login`, `POST /auth/logout`, vista `/login` que redirija según el rol del usuario, contraseña obligatoria en `/setup` y soporte de contraseña inicial o activación al crear/importar usuarios si existen múltiples cuentas/roles) y valida setup (`423`), rol y estado activo simétricamente en TODOS los endpoints hermanos de `routes.py` (autorizando `403` antes de buscar `404`), y en ambos extremos de cualquier relación o consulta entre entidades. `AuthContext`/`SessionProvider` debe validar la sesión con el backend al iniciar aunque `localStorage` esté vacío (cookies `HttpOnly`) y limpiar tanto usuario como token almacenado ante `401`. PROHIBIDO autorizar con X-Actor-Rol/X-Actor-Id, localStorage o selector de rol. Si existe login real con contraseña (`POST /auth/login`), NO crees `/auth/dev-session` ni lo autollames nunca desde el frontend ante `401` o `403` (ante `401` deja `user=null` / redirige a `/login`; ante `403` muestra estado bloqueado). Solo en apps sin contraseñas que expongan `/auth/dev-session` para E2E, bloquéalo salvo `ALLOW_DEV_SESSION == '1'` o `ENVIRONMENT != 'production'`. Replica `samesite`/`secure` (`none`/`True` bajo HTTPS/Render, `lax`/`False` local) tanto al emitir como al borrar cookies (`delete_cookie`). En `PATCH` usa `payload.model_fields_set`; expón `GET .../me/...` junto a `PATCH .../me/...` si aplica. En `models.py`/`schemas.py` usa `lambda: datetime.now(UTC)` (nunca `datetime.utcnow`), usa `joinedload`/`selectinload` en listados con relaciones para evitar `N+1`, si existen FKs mutuas/circulares o múltiples FKs entre dos tablas asigna un `name=\"fk_...\"` explícito (y `use_alter=True` si hay ciclo) para que `Base.metadata.drop_all` y Alembic en PostgreSQL funcionen sin errores de constraint sin nombre, sincroniza `String(N)` ORM con la longitud máxima TOTAL del regex Pydantic (incluyendo prefijos como `\\+?` / dígitos fijos), aplica `BeforeValidator(strip)` antes de `EmailStr` y rechaza strings con solo espacios o teléfonos/códigos sin dígitos, normaliza emails (`.strip().lower()`) e IDs/códigos (`.strip()`), y define `Index(..., unique=True, postgresql_nulls_not_distinct=True)` si hay columnas nullable. Usa lock transaccional / constraint singleton en `/setup`, captura `IntegrityError` -> `409` (incluido `get_or_create` bajo `GET`), valida que el registro siga activo (`is_active`) antes de cerrarlo/reasignarlo/cancelarlo, y en procesos lote/sync protege banderas del sistema (`is_primary_admin`/`is_system`/`is_protected`) registrando auditoría y capturando `DataError`/`IntegrityError` por fila con `db.begin_nested()`. En `tests/*.py`, envuelve strings UUID JSON en `uuid.UUID(...)` al llamar `db.get(...)` sobre columnas `Uuid(as_uuid=True)`.\n"
        f"     * SERVICIOS EXTERNOS/IA: si la spec usa APIs de terceros o modelos de IA, las claves viven solo en backend/.env; nunca en frontend, logs, fixtures reales ni respuestas. Añade timeout, manejo de errores y tests con fakes. No inventes integraciones que la spec no pida.\n"
        f"     * IDENTIDAD/OPERACIONES DESTRUCTIVAS: usa solo las claves de identidad declaradas (email, teléfono, ISBN, etc.). No uses aproximaciones como primer nombre. Toda consolidación/borrado/purga debe validar pertenencia al grupo detectado, conservar vínculos y tener tests de falsos positivos e IDs ajenos.\n"
        f"     * ENTORNO BACKEND: verifica siempre con `uv run ...` dentro de `src/backend`; no uses el Python del sistema ni agregues fallbacks caseros de JWT/hash/EmailStr. PROHIBIDO modificar pyproject/uv.lock para sortear red/caché, guardar wheels en vendor/, usar no-index o quitar ruff/pytest/httpx del grupo dev.\n"
        f"{files_section}\n"
        f"6. Cumple con máxima rigurosidad TODOS los criterios de aceptación Dado/Cuando/Entonces de specs/{task.spec_id}/requirements.md y cada punto de `Criterios de aceptación (obligatorios)` + `Cobertura UI obligatoria` del Contrato Técnico. Si un criterio menciona dos actores o estados (p. ej. 'si la cuenta del tutor o del estudiante está suspendida'), valida ambos extremos en backend y escribe tests dedicados para cada uno.\n"
        f"7. Dependencias upstream (interfaces que debes consumir, NO reimplementar):\n{dep_lines or '   (ninguna)'}\n"
        "8. No modifiques ni reescribas la lógica interna de otros módulos ya implementados; únicamente debes actualizar archivos compartidos cuando haga falta integrar este módulo (rutas en `App.tsx`, enlaces/tarjetas del shell/navbar/Dashboard hacia el módulo nuevo, modelos en `tests/conftest.py`).\n"
        f"{planning_rule}"
        f"10. {implemented_line}\n"
        f"11. {verification_rules(task.level)}\n"
        "12. REGLAS DE DESPLIEGUE (Render): cumple estrictamente la sección 'Despliegue (Render)' de `AGENTS.md` "
        "(PostgreSQL vía `DATABASE_URL`, `CORSMiddleware` con `BACKEND_CORS_ORIGINS`, `GET /health`, `apiRequest` sin `localhost`, "
        "paquete `backend.main`, `bun run build` -> `dist/`, Alembic sin `create_all`, y PROHIBIDO editar `render.yaml` o `Dockerfile`).\n"
        "13. AUTONOMÍA DE CONFIGURACIÓN Y BUILD:\n"
        + (
            "Si para que los comandos de verificación (`bun run build`, `tsc --noEmit`, `ruff check .`, `pytest`) tengan éxito "
            "es necesario crear, ajustar o instalar dependencias en `src/frontend/package.json` o `src/backend/pyproject.toml`, "
            "TIENES AUTORIZACIÓN TOTAL para hacerlo. Asegúrate de que `package.json` contenga scripts válidos (`\"build\": \"vite build\"`, `\"dev\": \"vite\"`), "
            "que `src/frontend/src/api/client.ts` esté conectado y que `bun run build` compile sin errores.\n"
            "NUNCA concluyas tu turno si un comando de build o verificación reporta error en la terminal: analiza la salida de error "
            "y solventa los archivos necesarios antes de terminar.\n"
            if task.level == "full"
            else "Asegúrate de que `package.json` y `pyproject.toml` declaren dependencias/scripts válidos sin ejecutar builds ni servidores prohibidos por tu nivel de verificación.\n"
        )
        + "Al terminar, responde con un resumen de lo implementado."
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
        "El Blueprint crea PostgreSQL Free y conecta `DATABASE_URL` automáticamente.\n"
        "ATENCIÓN: PostgreSQL Free de Render expira a los 30 días. Para producción real,\n"
        "usa un plan pago o un PostgreSQL externo. El contenedor ejecuta\n"
        "`alembic upgrade head` al arrancar.\n"
    )


def write_deploy_files(workspace: Path, task: CodegenTask) -> None:
    """Escribe render.yaml + Dockerfile + .dockerignore canónicos (determinista; KOSMO, nunca el agente).

    Se invoca ANTES del agente (write_workspace) y DESPUÉS (pipeline, antes del push)
    para garantizar que el commit SIEMPRE lleve el deploy config correcto aunque el
    agente los haya tocado.
    """
    _remove_symlinks(workspace)
    slug = _slugify((task.repo_name or task.project_name).split("/")[-1], salt=task.project_id)
    (workspace / "render.yaml").write_text(render_yaml_for(task.stack, slug), encoding="utf-8")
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
    dev = package.setdefault("devDependencies", {})
    required = {
        "vitest": "^2.1.9",
        "@testing-library/react": "^16.0.0",
        "@testing-library/jest-dom": "^6.4.0",
        "@testing-library/user-event": "^14.5.2",
    }
    if isinstance(dev, dict):
        if "jsdom" not in dev and "happy-dom" not in dev:
            required["jsdom"] = "^25.0.0"
        for name, version in required.items():
            if name not in dev:
                dev[name] = version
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
            "import os\n"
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

    pyproject = workspace / "src" / "backend" / "pyproject.toml"
    if not pyproject.exists():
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
            '    "psycopg[binary]>=3.2.0",\n'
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
            "    services:\n"
            "      postgres:\n"
            "        image: postgres:16-alpine\n"
            "        env:\n"
            "          POSTGRES_USER: postgres\n"
            "          POSTGRES_PASSWORD: postgres\n"
            "          POSTGRES_DB: app_test\n"
            "        ports: ['5432:5432']\n"
            "        options: >-\n"
            "          --health-cmd pg_isready --health-interval 5s --health-timeout 5s --health-retries 10\n"
            "    env:\n"
            "      DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/app_test\n"
            "      TEST_DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/app_test\n"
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
        app_slug = _slugify((task.repo_name or task.project_name).split("/")[-1], salt=task.project_id)
        pkg_json.write_text(
            json.dumps(
                {
                    "name": f"{app_slug}-frontend",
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
        'from sqlalchemy import create_engine, text\n'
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
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    _remove_symlinks(workspace)


def materialize_cli_prompt(workspace_dir: Path | None, prompt_text: str, threshold: int = 4000) -> str:
    """Evita límites de longitud de argv (`ARG_MAX` / `cmd.exe`) guardando prompts extensos en `.kosmo/prompt.txt`."""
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
    for key, filename in (("brief", "brief.md"), ("roadmap", "roadmap.md"), ("steering", "steering.md")):
        content = project_docs.get(key)
        if content:
            (specs_dir / "project" / filename).write_text(content, encoding="utf-8")
    write_manifest(workspace, task)

    # specs/{spec_id}/*
    for spec in task.specs:
        spec_docs = docs.get("specs", {}).get(spec.get("id"), {})
        if not spec_docs:
            continue
        spec_dir = specs_dir / str(spec["id"])
        spec_dir.mkdir(parents=True, exist_ok=True)
        mapping = {
            "overview": "overview.md",
            "requirements": "requirements.md",
            "design": "design.json",
            "design_files": "design_files.md",
            "tasks": "tasks.md",
            "tasks_json": "tasks.json",
            "design_doc": "design_doc.md",
            "design_research": "design_research.md",
            "design_review": "design_review.md",
        }
        for doc_key, filename in mapping.items():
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

    # AGENTS.md del workspace (reglas + DAG + steering + despliegue)
    dag_lines = "\n".join(
        f"- {s.get('name')}: {s.get('dependencies') or '—'}" for s in task.specs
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
        "- Persistencia: PostgreSQL en Render; SQLite solo para pruebas locales aisladas. No uses `Base.metadata.create_all` en producción.\n"
        "- Migraciones: no escribas migraciones manualmente ni ejecutes `alembic revision/upgrade/downgrade` temporales en tu turno; KOSMO corre `alembic` determinísticamente al terminar.\n"
        "- En `src/backend/tests/conftest.py`, lee `TEST_DATABASE_URL` o `KOSMO_POSTGRES_DEV_URL` para ejecutar `pytest` contra PostgreSQL real (SQLite solo como fallback si no están definidas), y limpia PostgreSQL entre tests con un único `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` (dejando `DELETE` por tabla solo para SQLite).\n\n"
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
