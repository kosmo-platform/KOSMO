"""Gestión determinista del brief de cambios y plan incremental (`.kosmo/regeneration_plan.md`) para regeneración agéntica."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.regeneration_changes import (
    SpecRegenerationChanges,
    format_regeneration_changes_for_prompt,
)
from app.modules.codegen.schemas import CodegenTask

REGENERATION_CHANGES_RELATIVE_PATH = ".kosmo/regeneration_changes.md"
REGENERATION_PLAN_RELATIVE_PATH = ".kosmo/regeneration_plan.md"
NO_CODE_IMPACT_MARKER = "NO_CODE_IMPACT"

ALLOWED_REGENERATION_ACTIONS = frozenset({"modify", "create", "delete", "migration", "verify"})

_ACTION_ALIASES = {
    "modify": "modify",
    "modificar": "modify",
    "update": "modify",
    "actualizar": "modify",
    "edit": "modify",
    "editar": "modify",
    "create": "create",
    "crear": "create",
    "add": "create",
    "agregar": "create",
    "delete": "delete",
    "eliminar": "delete",
    "remove": "delete",
    "borrar": "delete",
    "migration": "migration",
    "migracion": "migration",
    "migración": "migration",
    "alembic": "migration",
    "verify": "verify",
    "verificar": "verify",
    "test": "verify",
    "tests": "verify",
}

_REGEN_TASK_HEADING_RE = re.compile(r"(?m)^###\s+((?:REGEN-)?TASK-[^\n]+)\n")
_FIELD_RE = re.compile(r"^-\s+\*\*(.+?):\*\*\s*(.*)$", re.MULTILINE)
_PATH_RE = re.compile(r"(?<!\w)(src/[A-Za-z0-9_./{}@+\-]+)")
_REQ_RE = re.compile(r"\bREQ-(\d+)\b", re.IGNORECASE)

_SKIP_HASH_DIRS = {
    ".git",
    ".kosmo",
    ".venv",
    "node_modules",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}


@dataclass(frozen=True)
class RegenerationTask:
    task_id: str
    title: str
    spec_ref: str
    requirement_ids: list[str]
    action: str
    target_paths: list[str]
    description: str
    acceptance: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_action(raw_action: str) -> str:
    cleaned = re.sub(r"[`*_]+", "", (raw_action or "")).strip().lower()
    if cleaned in _ACTION_ALIASES:
        return _ACTION_ALIASES[cleaned]
    for token in re.split(r"[\s,|/]+", cleaned):
        if token in _ACTION_ALIASES:
            return _ACTION_ALIASES[token]
    return ""


def _sha256_file(path: Path) -> str | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def capture_workspace_file_hashes(workspace: Path) -> dict[str, str]:
    """Captura SHA-256 de todos los archivos actuales bajo `src/` antes de Fase 1."""
    src_root = workspace / "src"
    if not src_root.exists():
        return {}
    hashes: dict[str, str] = {}
    for walk_root, dirs, files in os.walk(src_root):
        dirs[:] = sorted(dir_name for dir_name in dirs if dir_name not in _SKIP_HASH_DIRS)
        for fname in sorted(files):
            fpath = Path(walk_root) / fname
            if fpath.is_symlink():
                continue
            digest = _sha256_file(fpath)
            if digest is None:
                continue
            rel_path = fpath.relative_to(workspace).as_posix()
            hashes[rel_path] = digest
    return hashes


def write_regeneration_changes_brief(
    workspace: Path,
    task: CodegenTask,
    project_context: str,
) -> Path:
    """Escribe `.kosmo/regeneration_changes.md` como fuente de verdad estable en disco."""
    spec_changes: list[SpecRegenerationChanges] = list(getattr(task, "regeneration_spec_changes", None) or [])
    changed_spec_ids = {
        getattr(entry, "spec_id", "") for entry in spec_changes if getattr(entry, "spec_id", "")
    }
    frozen_pairs = [
        (
            str(spec_entry.get("name") or spec_entry.get("id") or ""),
            ArchitectureContract.for_spec(spec_entry.get("name"), spec_entry.get("id")).module_slug,
        )
        for spec_entry in task.specs
        if spec_entry.get("id") in task.implemented_spec_ids
        and spec_entry.get("id") not in changed_spec_ids
    ]

    sections: list[str] = [
        "# Brief de Cambios para Regeneración Incremental",
        "",
        f"- **Proyecto:** {task.project_name}",
        f"- **Spec frontera activa:** {task.spec_name or task.spec_id or 'N/A'} (`{task.spec_id or ''}`)",
        "- **Specs con cambios documentales:** "
        + (
            ", ".join(f"{entry.spec_name} (`{entry.module_slug}`)" for entry in spec_changes)
            if spec_changes
            else "(ninguna detectada)"
        ),
        "",
        "## Mapa de Módulos del Proyecto (`specs/project/manifest.json`)",
    ]
    for spec_entry in task.specs:
        sid = str(spec_entry.get("id") or "")
        sname = str(spec_entry.get("name") or sid)
        slug = ArchitectureContract.for_spec(sname, sid).module_slug
        is_impl = sid in task.implemented_spec_ids
        is_changed = sid in changed_spec_ids
        status_label = "MODIFICADA" if is_changed else ("IMPLEMENTADA (sin cambios doc)" if is_impl else "PENDIENTE")
        sections.append(f"- `{slug}` — {sname} (`{sid}`): **{status_label}**")

    if spec_changes:
        sections.append("")
        sections.append(
            format_regeneration_changes_for_prompt(
                spec_changes,
                frozen_specs=frozen_pairs,
                max_chars=24000,
            )
        )

    if project_context.strip():
        sections.append("")
        sections.append("## Contexto Actual del Código y Contratos")
        sections.append(project_context.strip())

    target_path = workspace / REGENERATION_CHANGES_RELATIVE_PATH
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text("\n".join(sections).strip() + "\n", encoding="utf-8")
    return target_path


def parse_regeneration_plan(plan_text: str) -> tuple[dict[str, str], list[RegenerationTask]]:
    """Extrae la sección de Análisis de Impacto y la lista ordenada de `REGEN-TASK-XX`."""
    text = plan_text or ""
    first_task_match = _REGEN_TASK_HEADING_RE.search(text)
    header_block = text[: first_task_match.start()] if first_task_match else text
    impact_fields = {
        key.strip().lower(): value.strip()
        for key, value in _FIELD_RE.findall(header_block)
    }

    matches = list(_REGEN_TASK_HEADING_RE.finditer(text))
    tasks: list[RegenerationTask] = []
    for idx, match in enumerate(matches):
        block_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        raw_heading = match.group(1).strip()
        task_id = raw_heading.split(":", 1)[0].strip()
        title = raw_heading.split(":", 1)[1].strip() if ":" in raw_heading else ""
        block = text[match.end() : block_end]
        fields = {key.strip().lower(): value.strip() for key, value in _FIELD_RE.findall(block)}

        req_raw = " ".join(
            [
                fields.get("requisito", ""),
                fields.get("requisitos", ""),
                fields.get("requisito satisfecho", ""),
                block,
            ]
        )
        req_ids = sorted({f"REQ-{int(req_num):02d}" for req_num in _REQ_RE.findall(req_raw)})

        archivo_raw = fields.get("archivo", "") or fields.get("archivos", "")
        target_paths = sorted(
            {path_token.rstrip(".,;:)`") for path_token in _PATH_RE.findall(archivo_raw)}
        ) or sorted(
            {path_token.rstrip(".,;:)`") for path_token in _PATH_RE.findall(block)}
        )

        action = _normalize_action(fields.get("acción", "") or fields.get("accion", "") or fields.get("action", ""))
        tasks.append(
            RegenerationTask(
                task_id=task_id,
                title=title,
                spec_ref=fields.get("spec", "") or fields.get("módulo", "") or fields.get("modulo", ""),
                requirement_ids=req_ids,
                action=action,
                target_paths=target_paths,
                description=fields.get("descripción", "") or fields.get("descripcion", "") or fields.get("description", ""),
                acceptance=fields.get("criterio de aceptación", "") or fields.get("criterio de aceptacion", "") or fields.get("acceptance", ""),
            )
        )
    return impact_fields, tasks


def validate_regeneration_plan(
    plan_text: str,
    task: CodegenTask,
    workspace: Path,
) -> list[str]:
    """Valida determinísticamente `.kosmo/regeneration_plan.md` generado por OpenCode Fase 1."""
    if not (plan_text or "").strip():
        return [f"{REGENERATION_PLAN_RELATIVE_PATH} está vacío."]

    impact_fields, regen_tasks = parse_regeneration_plan(plan_text)
    issues: list[str] = []

    has_impact_header = bool(
        re.search(r"(?im)^##\s+(?:análisis|analisis)\s+de\s+impacto|^##\s+impact\s+analysis", plan_text)
    )
    if not has_impact_header:
        issues.append("Falta la sección '## Análisis de Impacto'.")

    has_consumers_field = any("consumidor" in k or "consumer" in k for k in impact_fields)
    if not has_consumers_field:
        issues.append("Falta el campo '- **Consumidores cruzados detectados:** ...' en Análisis de Impacto.")

    declared_no_code_impact = NO_CODE_IMPACT_MARKER in plan_text
    if declared_no_code_impact and not regen_tasks:
        return issues

    if not regen_tasks:
        issues.append(
            f"No se encontró ninguna tarea '### REGEN-TASK-01: ...' en {REGENERATION_PLAN_RELATIVE_PATH}."
        )
        return issues

    contract = ArchitectureContract.for_spec(task.spec_name, task.spec_id)
    seen_ids: set[str] = set()
    covered_reqs: set[str] = set()
    workspace_resolved = workspace.resolve()

    for item in regen_tasks:
        if item.task_id in seen_ids:
            issues.append(f"{item.task_id}: identificador duplicado.")
        seen_ids.add(item.task_id)
        if item.action not in ALLOWED_REGENERATION_ACTIONS:
            issues.append(
                f"{item.task_id}: 'Acción' inválida o ausente (usa modify, create, delete, migration o verify)."
            )
        if not item.acceptance:
            issues.append(f"{item.task_id}: falta '- **Criterio de Aceptación:** ...'.")
        if not item.target_paths:
            issues.append(f"{item.task_id}: falta '- **Archivo:** src/...' verificable.")
        for rel_path in item.target_paths:
            if ".." in Path(rel_path).parts:
                issues.append(f"{item.task_id}: ruta insegura '{rel_path}'.")
                continue
            if contract.is_legacy_path(rel_path):
                issues.append(f"{item.task_id}: ruta legacy prohibida '{rel_path}'.")
                continue
            candidate = (workspace / rel_path.rstrip("/")).resolve()
            with contextlib.suppress(ValueError):
                candidate.relative_to(workspace_resolved)
            if not str(candidate).startswith(str(workspace_resolved)):
                issues.append(f"{item.task_id}: ruta fuera del workspace '{rel_path}'.")
                continue
            if (
                item.action in ("modify", "delete")
                and not rel_path.endswith("/")
                and not (workspace / rel_path).exists()
            ):
                issues.append(
                    f"{item.task_id}: Acción '{item.action}' pero '{rel_path}' no existe en disco; verifica la ruta real."
                )
        covered_reqs.update(item.requirement_ids)

    expected_changed_reqs: set[str] = set()
    for change_entry in getattr(task, "regeneration_spec_changes", None) or []:
        for req_id, _ in getattr(change_entry, "added_requirements", []) or []:
            expected_changed_reqs.add(str(req_id).upper())
        for req_id, _, _ in getattr(change_entry, "modified_requirements", []) or []:
            expected_changed_reqs.add(str(req_id).upper())
        for req_id, _ in getattr(change_entry, "removed_requirements", []) or []:
            expected_changed_reqs.add(str(req_id).upper())

    missing_reqs = sorted(expected_changed_reqs - covered_reqs)
    if missing_reqs:
        issues.append(
            "Requisitos modificados/añadidos/eliminados sin tarea REGEN-TASK asociada: "
            + ", ".join(missing_reqs)
        )
    return issues


def pending_regeneration_tasks(
    workspace: Path,
    plan_text: str,
    baseline_hashes: dict[str, str],
    baseline_migrations: set[str],
) -> list[str]:
    """Determina qué tareas `REGEN-TASK-XX` siguen pendientes comparando disco vs línea base previa a Fase 1."""
    if not (plan_text or "").strip() or NO_CODE_IMPACT_MARKER in plan_text:
        return []
    _, regen_tasks = parse_regeneration_plan(plan_text)
    if not regen_tasks:
        return []

    versions_dir = workspace / "src" / "backend" / "migrations" / "versions"
    current_migrations = {p.name for p in versions_dir.glob("*.py")} if versions_dir.exists() else set()
    new_migrations = current_migrations - baseline_migrations

    current_hashes = capture_workspace_file_hashes(workspace)
    any_code_changed = current_hashes != baseline_hashes or bool(new_migrations)
    pending: list[str] = []

    for item in regen_tasks:
        title_suffix = f" ({item.title})" if item.title else ""
        if item.action == "migration":
            # KOSMO genera la migración Alembic determinista en Fase 4; solo falta si ningún archivo cambió todavía.
            if not any_code_changed and not new_migrations:
                pending.append(
                    f"{item.task_id}{title_suffix}: los cambios previos de esquema aún no se reflejan en disco."
                )
        elif item.action == "create":
            missing = [p for p in item.target_paths if not (workspace / p.rstrip("/")).exists()]
            if missing:
                pending.append(f"{item.task_id}{title_suffix}: falta crear {', '.join(missing)}.")
        elif item.action == "delete":
            still_present = [p for p in item.target_paths if (workspace / p.rstrip("/")).exists()]
            if still_present:
                pending.append(f"{item.task_id}{title_suffix}: aún existe {', '.join(still_present)}.")
        elif item.action == "modify":
            # La tarea queda satisfecha si alguno de sus archivos concretos cambió respecto a la línea base.
            concrete_paths = [p for p in item.target_paths if not p.endswith("/")]
            if concrete_paths:
                changed_any = any(
                    current_hashes.get(p) != baseline_hashes.get(p) for p in concrete_paths
                )
                if not changed_any:
                    pending.append(
                        f"{item.task_id}{title_suffix}: sin modificaciones aplicadas en {', '.join(concrete_paths)}."
                    )
        elif item.action == "verify" and not any_code_changed:
            pending.append(
                f"{item.task_id}{title_suffix}: verificación pendiente tras editar el código."
            )

    return pending
