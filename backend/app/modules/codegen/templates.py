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

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.modules.codegen.schemas import CodegenTask

LINT_ALLOWLIST = [
    "bun install",
    "npm install",
    "uv sync",
    "pip install",
    "tsc --noEmit",
    "eslint .",
    "ruff check .",
    "pyright",
]

LEVELS = ("static-pure", "static-lint", "full")


def _slugify(name: str) -> str:
    """Slug determinista para nombres de servicios/URLs de Render ([a-z0-9-])."""
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:40]
    return s or "app"


DEPLOY_RULES_FASTAPI_REACT = (
    "REGLAS DE DESPLIEGUE (código deployable en Render):\n"
    "1. backend/database.py: si existe la variable de entorno DATABASE_URL, úsala tal cual con "
    "SQLAlchemy (sqlite:///... → driver sqlite; postgresql://... → psycopg2). Si NO existe, "
    "SQLite local en ./app.db (esto deja preparado migrar a Postgres sin tocar código).\n"
    "2. backend/main.py: orígenes CORS desde la variable BACKEND_CORS_ORIGINS (CSV) si existe; "
    "si no, localhost (http://localhost:5173, http://localhost:3000).\n"
    "3. backend/main.py: endpoint GET /health que devuelva {\"status\": \"ok\"} (health check de Render).\n"
    "4. frontend/src/api/client.ts: usa EXACTAMENTE este snippet (VITE_API_URL en Render INCLUYE el\n"
    "   prefijo /api, p.ej. https://{slug}-api.onrender.com/api):\n"
    "       const API_BASE = import.meta.env.VITE_API_URL ?? '/api'\n"
    "5. El paquete Python del backend DEBE importarse como `backend.main` (carpeta\n"
    "   src/backend/backend/ con __init__.py y main.py) — el Dockerfile canónico ejecuta\n"
    "   `uvicorn backend.main:app`. NO uses otros nombres de paquete.\n"
    "6. El build del frontend debe generar dist/ con `bun run build` (coincide con staticPublishPath).\n"
    "7. Toda navegación del frontend usa Link/useNavigate de react-router: PROHIBIDO <a href>\n"
    "   o window.location (el static site solo sirve /).\n"
    "8. SECRET_KEY (si el backend firma tokens/cifra): léela del env SECRET_KEY; sin default débil\n"
    "   hardcodeado en producción.\n"
    "9. El título/nombre visible de la app usa el NOMBRE DEL PROYECTO (no el dominio de la spec).\n"
    "10. PROHIBIDO modificar render.yaml o Dockerfile (los escribe KOSMO; se validan antes del push).\n"
)


def _dockerfile_fastapi_react() -> str:
    return (
        "FROM python:3.12-slim\n\n"
        "WORKDIR /app\n\n"
        "# Dependencias del backend generado (pyproject.toml en src/backend)\n"
        "COPY src/backend/pyproject.toml ./backend/pyproject.toml\n"
        "COPY src/backend ./backend\n\n"
        "RUN pip install --no-cache-dir ./backend\n\n"
        "EXPOSE 8000\n"
        'CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]\n'
    )


def _render_yaml_fastapi_react(slug: str) -> str:
    return (
        "# Blueprint de Render generado por KOSMO (NO modificar manualmente).\n"
        "# Los nombres de servicio son deterministas: {slug}-api / {slug}-web\n"
        "# -> URLs https://{slug}-api.onrender.com y https://{slug}-web.onrender.com\n"
        "# Nota free tier: sin disco persistente; SQLite es efímero (se pierde al\n"
        "# redeployar/spin-down). Para datos persistentes: Postgres o plan pago.\n"
        "services:\n"
        "  - type: web\n"
        f"    name: {slug}-api\n"
        "    runtime: docker\n"
        "    dockerfilePath: ./Dockerfile\n"
        "    plan: free\n"
        "    healthCheckPath: /health\n"
        "    envVars:\n"
        "      - key: DATABASE_URL\n"
        "        value: sqlite:///./app.db\n"
        "      - key: BACKEND_CORS_ORIGINS\n"
        f"        value: https://{slug}-web.onrender.com,http://localhost:5173,http://localhost:3000\n"
        "      - key: PYTHON_VERSION\n"
        "        value: 3.12.0\n"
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
        "        source: /*\n"
        "        destination: /index.html\n"
        "    envVars:\n"
        "      - key: VITE_API_URL\n"
        f"        value: https://{slug}-api.onrender.com/api\n"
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


def verification_rules(level: str) -> str:
    """Instrucciones de verificación del código generado por nivel (sin levantar servidores)."""
    if level == "static-pure":
        return (
            "VERIFICACIÓN (static-pure):\n"
            "No ejecutes comandos. Revisa tu código con razonamiento: errores de sintaxis obvios, "
            "imports rotos y consistencia con los contratos de la spec."
        )

    rules = [
        "VERIFICACIÓN DE TU TRABAJO (sin levantar servidores):",
        "1. Instala dependencias: uv sync (backend) y bun install (frontend, si aplica).",
        "2. Verificación estática:",
        '   - backend: python -m compileall app && python -c "from backend.main import app"',
        "   - backend: ruff check .",
        "   - frontend: bunx tsc --noEmit && bunx eslint .",
    ]
    if level == "full":
        rules += [
            "3. Tests dinámicos (sin servidor): pytest (backend) y bun test (frontend).",
            "4. Build de producción: bun run build (valida el empaquetado sin dev server).",
            "5. PROHIBIDO TERMINANTEMENTE levantar servidores de CUALQUIER tipo (uvicorn, vite dev,"
            "   fastapi dev, python -m http.server, etc.), incluso como 'smoke test' o en segundo"
            "   plano: en Windows los procesos en segundo plano heredan los pipes del tool y"
            "   cuelgan la generación para siempre. Para validar endpoints usa el TestClient de"
            "   FastAPI/httpx DENTRO de pytest (sin abrir ningún puerto).",
            "6. SKILLS (cárgalas con la herramienta 'skill' cuando aplique):",
            "   - Antes de construir la UI, invoca 'minimalist-ui' o 'high-end-visual-design'"
            "     (elige UNA estética por proyecto y sé consistente).",
            "   - Al implementar funcionalidad, invoca 'test-driven-development' (RED-GREEN-REFACTOR:"
            "     pytest en backend, bun test con Vitest + Testing Library en frontend).",
            "   - Antes de declarar el trabajo terminado, invoca 'verification-before-completion'"
            "     y corre de nuevo: ruff + pytest + tsc --noEmit + eslint + bun run build,"
            "     mostrando la evidencia real (N passed, 0 errores).",
            "   - Ante cualquier bug o test rojo, invoca 'systematic-debugging'.",
        ]
    else:
        rules.append("3. PROHIBIDO levantar servidores o ejecutar la aplicación.")
    rules.append("Corrige TODOS los errores reportados antes de terminar.")
    return "\n".join(rules)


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
    dep_ids = [d for d in (deps.get("dependencies") or []) if isinstance(d, str)]
    dep_names = [
        (s.get("name") or d) for d in dep_ids for s in task.specs if s.get("id") == d
    ] or dep_ids
    dep_lines = "\n".join(f"- specs/{d}/design.json define las interfaces del módulo {n}" for d, n in zip(dep_ids, dep_names, strict=True))

    implemented_names = [
        s.get("name") for s in task.specs
        if s.get("id") in task.implemented_spec_ids and s.get("id") != task.spec_id
    ]
    implemented_line = (
        f"Módulos ya implementados en src/ (NO modificar su código): {', '.join(implemented_names)}."
        if implemented_names else ""
    )

    return (
        f"Implementa el módulo funcional '{task.spec_name}' del proyecto.\n\n"
        "REGLAS ESTRICTAS:\n"
        "1. RUTAS RELATIVAS OBLIGATORIAS: Usa SIEMPRE rutas de archivo relativas que inicien con src/ "
        "(por ejemplo: `src/backend/...` o `src/frontend/...`). PROHIBIDO usar rutas absolutas "
        "o que comiencen con `/workspaces/`.\n"
        f"2. Árbol de archivos: Crea y modifica los archivos definidos en specs/{task.spec_id}/design_files.md "
        "dentro de src/ (la raíz del árbol es `src/`; las rutas del árbol coinciden exactamente con el repo).\n"
        "3. Integración en el Backend: El paquete Python es `backend.main` (src/backend/backend/). "
        "Debes registrar los routers y endpoints de este módulo en `src/backend/backend/main.py` mediante "
        "`app.include_router(...)`. Si algún archivo base no existe o está incompleto, créalo o actualízalo asegurando que "
        "`src/backend/backend/main.py` exponga GET /health devolviendo {\"status\": \"ok\"} y soporte CORS.\n"
        "4. Integración en el Frontend: Conecta las vistas creadas para consumir la API mediante el cliente en "
        "`src/frontend/src/api/client.ts` con `import.meta.env.VITE_API_URL ?? '/api'`.\n"
        f"5. Cumple los requisitos EARS de specs/{task.spec_id}/requirements.md y el modelo de clases de "
        f"specs/{task.spec_id}/design.json.\n"
        f"6. Dependencias upstream (interfaces que debes consumir, NO reimplementar):\n{dep_lines or '   (ninguna)'}\n"
        "7. No modifiques archivos de otros módulos ya implementados del proyecto.\n"
        "8. Sigue specs/project/steering.md (stack bun/uv y convenciones) y specs/{spec}/tasks.md.\n"
        f"9. {implemented_line}\n"
        f"10. REUTILIZACIÓN: si src/ ya contiene una implementación previa de ESTA spec "
        "(p.ej. una ejecución interrumpida), reutilízala y corrige SOLO lo que falte o "
        "falle según la verificación — no reescribas el módulo desde cero.\n"
        f"11. {verification_rules(task.level)}\n"
        f"12. {deploy_rules_for(task.stack)}\n"
        "Al terminar, responde con un resumen de lo implementado."
    )


def project_readme(task: CodegenTask) -> str:
    return (
        f"# {task.project_name}\n\n"
        "Proyecto generado por KOSMO (Spec-Driven Development).\n\n"
        "## Verificar sin levantar servidores\n\n"
        "**Backend:**\n"
        "```bash\n"
        "uv sync\n"
        "python -m compileall app\n"
        'python -c "from app.main import app"   # importa la app (valida cableado, sin HTTP)\n'
        "ruff check .\n"
        "pytest                                  # tests con TestClient/httpx (sin servidores)\n"
        "```\n\n"
        "**Frontend:**\n"
        "```bash\n"
        "bun install\n"
        "bunx tsc --noEmit                        # typecheck\n"
        "bunx eslint .\n"
        "bun test                                # tests de componentes (Vitest + Testing Library)\n"
        "bun run build                           # build de producción (sin dev server)\n"
        "```\n\n"
        "## Ejecutar (manual, cuando quieras)\n\n"
        "```bash\n"
        "uv run uvicorn app.main:app --reload --port 8000\n"
        "bun run dev\n"
        "```\n\n"
        "## Despliegue (Render)\n\n"
        "El repo incluye `render.yaml` (Blueprint) y `Dockerfile` escritos por KOSMO.\n"
        "NO los modifiques: se re-escriben canónicamente y se validan antes de cada push.\n"
        "Render los usa tal cual: API en `/health`, CORS por `BACKEND_CORS_ORIGINS`, frontend\n"
        "estático en `dist/` con rewrite SPA (cualquier ruta sirve `index.html`) y\n"
        "`VITE_API_URL` apunta a `https://{slug}-api.onrender.com/api`.\n"
        "El nombre del Blueprint en Render es libre (solo es una etiqueta); los nombres de\n"
        "los servicios y sus URLs los define este `render.yaml`.\n"
        "ATENCIÓN free tier: SQLite es efímero — los datos se pierden al dormir/redeployar.\n"
        "Para persistencia usa Postgres (el backend ya soporta `DATABASE_URL` postgresql://)\n"
        "o un plan pago.\n"
    )


def write_deploy_files(workspace: Path, task: CodegenTask) -> None:
    """Escribe render.yaml + Dockerfile canónicos (determinista; KOSMO, nunca el agente).

    Se invoca ANTES del agente (write_workspace) y DESPUÉS (pipeline, antes del push)
    para garantizar que el commit SIEMPRE lleve el deploy config correcto aunque el
    agente los haya tocado.
    """
    slug = _slugify((task.repo_name or task.project_name).split("/")[-1])
    (workspace / "render.yaml").write_text(render_yaml_for(task.stack, slug), encoding="utf-8")
    (workspace / "Dockerfile").write_text(dockerfile_for(task.stack), encoding="utf-8")


def write_base_scaffold(workspace: Path, task: CodegenTask) -> None:
    """Pre-crea la estructura base canónica si aún no existe en el workspace.

    Garantiza que los archivos marcados como [Existente] en design_files.md
    (main.py, __init__.py, database.py, pyproject.toml, api/client.ts) existan físicamente,
    satisfaciendo el contrato de despliegue antes de que el agente implemente el módulo.
    """
    backend_pkg = workspace / "src" / "backend" / "backend"
    main_py = backend_pkg / "main.py"
    if not main_py.exists():
        backend_pkg.mkdir(parents=True, exist_ok=True)
        init_file = backend_pkg / "__init__.py"
        if not init_file.exists():
            init_file.write_text('"""Paquete backend principal."""\n', encoding="utf-8")

        db_file = backend_pkg / "database.py"
        if not db_file.exists():
            db_file.write_text(
                "import os\n"
                "from sqlalchemy import create_engine\n"
                "from sqlalchemy.orm import declarative_base, sessionmaker\n\n"
                'DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./app.db")\n'
                "connect_args = {'check_same_thread': False} if 'sqlite' in DATABASE_URL else {}\n"
                "engine = create_engine(DATABASE_URL, connect_args=connect_args)\n"
                "SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)\n"
                "Base = declarative_base()\n\n"
                "def get_db():\n"
                "    db = SessionLocal()\n"
                "    try:\n"
                "        yield db\n"
                "    finally:\n"
                "        db.close()\n",
                encoding="utf-8",
            )

        slug = _slugify((task.repo_name or task.project_name).split("/")[-1])
        main_py.write_text(
            "import os\n"
            "from fastapi import FastAPI\n"
            "from fastapi.middleware.cors import CORSMiddleware\n"
            "from backend.database import Base, engine\n\n"
            "Base.metadata.create_all(bind=engine)\n\n"
            f'app = FastAPI(title="{task.project_name}")\n\n'
            'origins = os.getenv("BACKEND_CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(",")\n'
            "app.add_middleware(\n"
            "    CORSMiddleware,\n"
            "    allow_origins=[o.strip() for o in origins if o.strip()],\n"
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
                '    "fastapi>=0.110.0",\n'
                '    "uvicorn>=0.28.0",\n'
                '    "sqlalchemy>=2.0.0",\n'
                '    "pydantic>=2.6.0",\n'
                ']\n\n'
                '[build-system]\n'
                'requires = ["setuptools>=61.0"]\n'
                'build-backend = "setuptools.build_meta"\n',
                encoding="utf-8",
            )

    api_dir = workspace / "src" / "frontend" / "src" / "api"
    client_ts = api_dir / "client.ts"
    if not client_ts.exists():
        api_dir.mkdir(parents=True, exist_ok=True)
        client_ts.write_text(
            "export const API_BASE = import.meta.env.VITE_API_URL ?? '/api';\n\n"
            "export async function apiRequest<T>(endpoint: string, options: RequestInit = {}): Promise<T> {\n"
            "  const res = await fetch(`${API_BASE}${endpoint}`, {\n"
            "    ...options,\n"
            "    headers: {\n"
            "      'Content-Type': 'application/json',\n"
            "      ...(options.headers || {}),\n"
            "    },\n"
            "  });\n"
            "  if (!res.ok) {\n"
            "    throw new Error(`API error: ${res.status} ${res.statusText}`);\n"
            "  }\n"
            "  return res.json();\n"
            "}\n",
            encoding="utf-8",
        )


def write_workspace(workspace: Path, task: CodegenTask, docs: dict[str, Any]) -> None:
    (workspace / "src").mkdir(parents=True, exist_ok=True)
    write_base_scaffold(workspace, task)
    specs_dir = workspace / "specs"
    (specs_dir / "project").mkdir(parents=True, exist_ok=True)

    # opencode.json por nivel (se regenera en cada run)
    (workspace / "opencode.json").write_text(
        json.dumps(level_config(task.level), indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # .gitignore — excluye artefactos para que el push git nativo no suba basura
    (workspace / ".gitignore").write_text(
        "\n".join(
            [
                "node_modules/",
                ".venv/",
                "__pycache__/",
                "*.pyc",
                ".env",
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
                ".opencode/",
                "",
            ]
        ),
        encoding="utf-8",
    )

    # Skills vendored (frontend/design/testing) → opencode las descubre desde el cwd.
    # Cada run regenera la copia (determinista; fuente: skills/NOTICE.md).
    skills_src = Path(__file__).parent / "skills"
    if skills_src.exists():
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
    (specs_dir / "project" / "manifest.json").write_text(
        json.dumps(_manifest(task.specs, task.implemented_spec_ids), indent=2, ensure_ascii=False), encoding="utf-8"
    )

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
            "design_doc": "design_doc.md",
            "design_research": "design_research.md",
            "design_review": "design_review.md",
        }
        for doc_key, filename in mapping.items():
            content = spec_docs.get(doc_key)
            if content:
                (spec_dir / filename).write_text(content, encoding="utf-8")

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
        "Cada run implementa UNA spec (ver specs/{spec_id}/design_files.md) dentro de src/,\n"
        "consumiendo las interfaces de sus specs upstream. No modificar módulos ajenos.\n"
        "- El árbol de design_files.md usa `src/` como raíz; sus rutas coinciden con el repo.\n"
        "- Paquete Python canónico: src/backend/backend/ (se importa como `backend.main`).\n\n"
        "## Verificación (sin levantar servidores)\n"
        "La verificación del agente NO levanta servidores de larga duración:\n"
        "- Backend: python -m compileall app + python -c \"from app.main import app\" + ruff check . + pytest\n"
        "- Frontend: bunx tsc --noEmit + bunx eslint . + bun run build\n"
        "- PROHIBIDO levantar servidores (uvicorn/vite dev) incluso como smoke test: valida endpoints con el TestClient de FastAPI/httpx dentro de pytest (sin puertos).\n\n"
        "## Skills disponibles (invócalas con la herramienta 'skill')\n"
        "- minimalist-ui / high-end-visual-design: elige UNA estética para la UI del proyecto y sé consistente.\n"
        "- test-driven-development: RED-GREEN-REFACTOR antes de escribir funcionalidad (pytest / bun test).\n"
        "- verification-before-completion: muestra evidencia real (N passed, 0 errores) antes de declarar terminado.\n"
        "- systematic-debugging: úsala ante cualquier bug o test rojo.\n\n"
        "## Despliegue (Render)\n"
        f"{deploy_rules_for(task.stack)}\n\n"
        "## Convenciones (steering)\n"
        f"{project_docs.get('steering', '')}\n",
        encoding="utf-8",
    )
