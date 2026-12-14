"""Contrato canónico de arquitectura compartido por tareas, codegen y verificación.

Una sola fuente de verdad evita que el planificador invente rutas de una
arquitectura anterior y que el agente resuelva el conflicto creando wrappers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


def build_module_package_name(spec_name: str) -> str:
    """Convierte el nombre visible de una spec en el identificador Python/directorio canónico del módulo."""
    raw = re.sub(r"[^a-z0-9]+", "-", (spec_name or "modulo").strip().lower()).strip("-")
    package_name = raw.replace("-", "_") or "modulo"
    if package_name[0].isdigit():
        package_name = f"m_{package_name}"
    return package_name[:60]


@dataclass(frozen=True)
class ArchitectureContract:
    module_slug: str
    spec_id: str | None = None
    extra_module_slugs: tuple[str, ...] = ()

    @classmethod
    def for_spec(
        cls,
        spec_name: str | None,
        spec_id: str | None = None,
        *,
        extra_module_slugs: tuple[str, ...] = (),
    ) -> ArchitectureContract:
        normalized_extra = tuple(
            slug for slug in dict.fromkeys(extra_module_slugs) if slug and slug != build_module_package_name(spec_name or "modulo")
        )
        return cls(
            module_slug=build_module_package_name(spec_name or "modulo"),
            spec_id=spec_id,
            extra_module_slugs=normalized_extra,
        )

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
        extra_paths: list[str] = []
        for slug in self.extra_module_slugs:
            extra_paths.append(f"src/backend/backend/{slug}/")
            extra_paths.append(f"src/frontend/src/views/{slug}/")
        return (
            f"{self.backend_dir}/",
            *extra_paths,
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
            f"- {spec_entry.get('name')} (`{self.for_spec(str(spec_entry.get('name') or 'modulo')).module_slug}`)"
            for spec_entry in specs
            if str(spec_entry.get("id")) in implemented_spec_ids
        ]
        dependencies = [
            f"- {spec_entry.get('name')} -> {spec_entry.get('dependencies') or 'ninguna'}"
            for spec_entry in specs
        ]
        return (
            "=== CONTEXTO INCREMENTAL ===\n"
            "Specs implementadas (no modificar salvo tarea explícita):\n"
            f"{chr(10).join(implemented) or '- ninguna'}\n"
            "DAG de dependencias:\n"
            f"{chr(10).join(dependencies) or '- ninguna'}\n"
        )


def workspace_file_summary(workspace: Path, limit: int = 260) -> str:
    """Resumen acotado de archivos existentes para el planificador incremental."""
    if not workspace.exists():
        return ""
    files: list[str] = []
    for root in ("src/backend/backend", "src/frontend/src"):
        base = workspace / root
        if not base.exists():
            continue
        candidates = [
            candidate_path
            for candidate_path in base.rglob("*")
            if not candidate_path.is_symlink()
            and candidate_path.is_file()
            and not any(part in {".venv", "node_modules", "__pycache__", "dist", ".git"} for part in candidate_path.parts)
        ]
        # Priorizar archivos clave del backend y rutas principales antes de tests o módulos secundarios.
        candidates.sort(
            key=lambda candidate_path: (
                1 if (".test." in candidate_path.name or ".spec." in candidate_path.name) else 0,
                0 if candidate_path.name in {"main.py", "models.py", "routes.py", "security.py", "App.tsx", "client.ts"} else 1,
                candidate_path.as_posix(),
            )
        )
        for path in candidates:
            if len(files) >= limit:
                break
            files.append(path.relative_to(workspace).as_posix())
    if not files:
        return ""
    return "=== ARCHIVOS EXISTENTES ===\n" + "\n".join(f"- `{file_path}`" for file_path in files[:limit])
