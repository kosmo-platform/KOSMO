"""Generación del workspace por proyecto: AGENTS.md, opencode.json, specs/, .gitignore, README.

TemplateWriter + Simple Factory de configuración por VerificationLevel:
  - static-pure: bash off (solo revisión con IA)
  - static-lint: bash con allowlist (install + linters/typecheckers)
  - full (default): bash libre (installs, tests, build) — SIN levantar servidores de larga duración
"""
from __future__ import annotations

import json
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
        '   - backend: python -m compileall app && python -c "from app.main import app"',
        "   - backend: ruff check .",
        "   - frontend: bunx tsc --noEmit && bunx eslint .",
    ]
    if level == "full":
        rules += [
            "3. Tests dinámicos (sin servidor): pytest (backend) y bun test (frontend).",
            "4. Build de producción: bun run build (valida el empaquetado sin dev server).",
            "5. PROHIBIDO levantar servidores de larga duración (uvicorn, vite dev).",
            "   Si necesitas un smoke test de servidor: usa puerto aleatorio + timeout corto",
            "   y TERMINA el proceso al finalizar.",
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
            "verificación y ejecución.\n\n"
            f"{verification_rules(task.level)}"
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
        f"1. Crea/modifica ÚNICAMENTE los archivos definidos en specs/{task.spec_id}/design_files.md, "
        "dentro de src/.\n"
        f"2. Cumple los requisitos EARS de specs/{task.spec_id}/requirements.md y el modelo de clases de "
        f"specs/{task.spec_id}/design.json.\n"
        f"3. Dependencias upstream (interfaces que debes consumir, NO reimplementar):\n{dep_lines or '   (ninguna)'}\n"
        "4. No modifiques archivos de otros módulos del proyecto.\n"
        "5. Sigue specs/project/steering.md (stack bun/uv y convenciones) y specs/{spec}/tasks.md.\n"
        f"6. {implemented_line}\n"
        f"7. {verification_rules(task.level)}\n"
        f"Al terminar, responde con un resumen de lo implementado."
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
        "pytest                                  # si hay tests\n"
        "```\n\n"
        "**Frontend:**\n"
        "```bash\n"
        "bun install\n"
        "bunx tsc --noEmit                        # typecheck\n"
        "bunx eslint .\n"
        "bun run build                           # build de producción (sin dev server)\n"
        "```\n\n"
        "## Ejecutar (manual, cuando quieras)\n\n"
        "```bash\n"
        "uv run uvicorn app.main:app --reload --port 8000\n"
        "bun run dev\n"
        "```\n"
    )


def write_workspace(workspace: Path, task: CodegenTask, docs: dict[str, Any]) -> None:
    (workspace / "src").mkdir(parents=True, exist_ok=True)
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
                "",
            ]
        ),
        encoding="utf-8",
    )

    # README con comandos de verificación/ejecución
    (workspace / "README.md").write_text(project_readme(task), encoding="utf-8")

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

    # AGENTS.md del workspace (reglas + DAG + steering)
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
        "consumiendo las interfaces de sus specs upstream. No modificar módulos ajenos.\n\n"
        "## Verificación (sin levantar servidores)\n"
        "La verificación del agente NO levanta servidores de larga duración:\n"
        "- Backend: python -m compileall app + python -c \"from app.main import app\" + ruff check . + pytest\n"
        "- Frontend: bunx tsc --noEmit + bunx eslint . + bun run build\n"
        "- Smoke test de servidor solo con puerto aleatorio, timeout corto y terminando el proceso.\n\n"
        "## Convenciones (steering)\n"
        f"{project_docs.get('steering', '')}\n",
        encoding="utf-8",
    )
