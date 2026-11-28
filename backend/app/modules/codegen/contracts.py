"""Contrato canónico de arquitectura compartido por tareas, codegen y verificación.

Una sola fuente de verdad evita que el planificador invente rutas de una
arquitectura anterior y que el agente resuelva el conflicto creando wrappers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


def module_slug(name: str) -> str:
    """Convierte el nombre visible de una spec en el slug canónico del módulo."""
    raw = re.sub(r"[^a-z0-9]+", "-", (name or "modulo").strip().lower()).strip("-")
    slug = raw.replace("-", "_") or "modulo"
    if slug[0].isdigit():
        slug = f"m_{slug}"
    return slug[:60]


@dataclass(frozen=True)
class ArchitectureContract:
    module_slug: str
    spec_id: str | None = None

    @classmethod
    def for_spec(cls, spec_name: str | None, spec_id: str | None = None) -> ArchitectureContract:
        return cls(module_slug=module_slug(spec_name or "modulo"), spec_id=spec_id)

    @property
    def backend_dir(self) -> str:
        return f"src/backend/backend/{self.module_slug}"

    @property
    def frontend_dir(self) -> str:
        return f"src/frontend/src/views/{self.module_slug}"

    @property
    def api_prefix(self) -> str:
        return f"/api/{self.module_slug}"

    @property
    def tests_dir(self) -> str:
        return "src/backend/tests"

    def allowed_paths(self) -> tuple[str, ...]:
        """Prefijos canónicos permitidos para tareas y cambios de código."""
        return (
            f"{self.backend_dir}/",
            "src/backend/backend/main.py",
            "src/backend/backend/database.py",
            "src/backend/backend/__init__.py",
            "src/backend/alembic.ini",
            "src/backend/migrations/",
            f"{self.tests_dir}/",
            "src/backend/pyproject.toml",
            "src/backend/uv.lock",
            f"{self.frontend_dir}/",
            "src/frontend/src/api/",
            "src/frontend/src/App.tsx",
            "src/frontend/src/main.tsx",
            "src/frontend/src/index.css",
            "src/frontend/src/vite-env.d.ts",
            "src/frontend/index.html",
            "src/frontend/.env.example",
            "src/frontend/package.json",
            "src/frontend/bun.lock",
            "src/frontend/tsconfig.json",
            "src/frontend/vite.config.ts",
        )

    def direct_task_paths(self) -> tuple[str, ...]:
        """Archivos que una tarea puede declarar como destino principal."""
        return (
            f"{self.backend_dir}/models.py",
            f"{self.backend_dir}/schemas.py",
            f"{self.backend_dir}/services.py",
            f"{self.backend_dir}/routes.py",
            f"{self.backend_dir}/__init__.py",
            "src/backend/backend/main.py",
            "src/backend/backend/database.py",
            "src/backend/migrations/versions/",
            f"{self.frontend_dir}/",
            "src/frontend/src/api/",
            "src/frontend/src/App.tsx",
            f"{self.tests_dir}/",
        )

    def is_allowed_path(self, path: str) -> bool:
        normalized = path.replace("\\", "/").strip()
        if not normalized.startswith("src/"):
            return False
        if ".." in normalized.split("/"):
            return False
        if self.is_legacy_path(normalized):
            return False
        if normalized in {"src/backend/", "src/frontend/", "src/frontend/src/"}:
            return True
        return any(
            normalized == allowed.rstrip("/") or normalized.startswith(allowed)
            for allowed in self.allowed_paths()
        )

    def is_legacy_path(self, path: str) -> bool:
        """Rutas que pertenecen a la arquitectura antigua y no deben generarse."""
        legacy = (
            "src/backend/app/",
            "src/backend/main.py",
            "src/backend/database.py",
            "src/backend/models/",
            "src/backend/routers/",
            "src/backend/schemas/",
            "src/backend/services/",
            "src/frontend/src/pages/",
            "src/frontend/src/components/",
        )
        normalized = path.replace("\\", "/").strip()
        return any(normalized == item.rstrip("/") or normalized.startswith(item) for item in legacy)

    def render_for_prompt(self) -> str:
        allowed = "\n".join(f"- `{path}`" for path in self.allowed_paths())
        return (
            "=== CONTRATO DE ARQUITECTURA KOSMO (OBLIGATORIO) ===\n"
            f"Módulo: `{self.module_slug}`\n"
            f"Backend del módulo: `{self.backend_dir}/`\n"
            f"Frontend del módulo: `{self.frontend_dir}/`\n"
            f"Prefijo API: `{self.api_prefix}`\n"
            "Solo se permiten estas rutas:\n"
            f"{allowed}\n"
            "PROHIBIDO crear rutas de compatibilidad como "
            "`src/backend/database.py`, `src/backend/models/`, `src/backend/routers/`, "
            "`src/backend/schemas/`, `src/backend/services/`, `src/frontend/src/pages/` "
            "o `src/frontend/src/components/`.\n"
            "No dupliques routers ni montes el mismo router con dos prefijos.\n"
            "La persistencia de producción usa PostgreSQL y migraciones Alembic; "
            "SQLite solo se permite en pruebas locales aisladas; PostgreSQL es producción y verificación. No uses create_all como "
            "estrategia de producción.\n"
        )

    def render_existing_context(self, specs: list[dict], implemented_spec_ids: set[str]) -> str:
        implemented = [
            f"- {s.get('name')} (`{self.for_spec(str(s.get('name') or 'modulo')).module_slug}`)"
            for s in specs
            if str(s.get("id")) in implemented_spec_ids
        ]
        deps = [
            f"- {s.get('name')} -> {s.get('dependencies') or 'ninguna'}"
            for s in specs
        ]
        return (
            "=== CONTEXTO INCREMENTAL ===\n"
            "Specs implementadas (no modificar salvo tarea explícita):\n"
            f"{chr(10).join(implemented) or '- ninguna'}\n"
            "DAG de dependencias:\n"
            f"{chr(10).join(deps) or '- ninguna'}\n"
        )


def workspace_file_summary(workspace: Path, contract: ArchitectureContract, limit: int = 260) -> str:
    """Resumen acotado de archivos existentes para el planificador incremental."""
    if not workspace.exists():
        return ""
    files: list[str] = []
    for root in ("src/backend/backend", "src/frontend/src"):
        base = workspace / root
        if not base.exists():
            continue
        candidates = [
            p
            for p in base.rglob("*")
            if not p.is_symlink()
            and p.is_file()
            and not any(part in {".venv", "node_modules", "__pycache__", "dist", ".git"} for part in p.parts)
        ]
        # Priorizar archivos clave del backend y rutas principales antes de tests o módulos secundarios.
        candidates.sort(
            key=lambda p: (
                1 if (".test." in p.name or ".spec." in p.name) else 0,
                0 if p.name in {"main.py", "models.py", "routes.py", "security.py", "App.tsx", "client.ts"} else 1,
                p.as_posix(),
            )
        )
        for path in candidates:
            if len(files) >= limit:
                break
            files.append(path.relative_to(workspace).as_posix())
    if not files:
        return ""
    return "=== ARCHIVOS EXISTENTES ===\n" + "\n".join(f"- `{f}`" for f in files[:limit])
