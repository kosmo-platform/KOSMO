"""Parseo y validación determinista del plan de tareas Markdown."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from app.modules.codegen.contracts import ArchitectureContract

TASK_HEADING = re.compile(r"(?m)^###\s+(TASK-[^\n]+)\n")
FIELD = re.compile(r"^-\s+\*\*(.+?):\*\*\s*(.*)$", re.MULTILINE)
PATH = re.compile(r"(?<!\w)(src/[A-Za-z0-9_./{}@+\-]+)")
REQ = re.compile(r"\bREQ-(\d+)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedTask:
    task_id: str
    title: str
    requirement_ids: list[str]
    paths: list[str]
    acceptance: str
    description: str
    depends_on: str

    def as_dict(self) -> dict:
        return asdict(self)


def parse_task_plan(text: str) -> list[ParsedTask]:
    matches = list(TASK_HEADING.finditer(text or ""))
    tasks: list[ParsedTask] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        task_id = match.group(1).strip()
        block = text[match.end():end]
        fields = {key.strip(): value.strip() for key, value in FIELD.findall(block)}
        raw_reqs = " ".join(
            [fields.get("Requisito Satisfecho", ""), fields.get("Requisitos", "")]
        )
        req_ids = sorted({f"REQ-{int(n):02d}" for n in REQ.findall(raw_reqs)})
        paths = sorted({p.rstrip(".,;:)") for p in PATH.findall(block)})
        tasks.append(
            ParsedTask(
                task_id=task_id,
                title=task_id.split(":", 1)[1].strip() if ":" in task_id else "",
                requirement_ids=req_ids,
                paths=paths,
                acceptance=fields.get("Criterio de Aceptación", ""),
                description=fields.get("Descripción", ""),
                depends_on=fields.get("Dependencias", ""),
            )
        )
    return tasks


def requirement_ids_from_text(requirements_text: str) -> set[str]:
    return {f"REQ-{int(n):02d}" for n in re.findall(r"###\s+Requisito\s+(\d+)", requirements_text or "", re.IGNORECASE)}


def validate_task_plan(
    tasks_text: str,
    requirements_text: str,
    contract: ArchitectureContract,
) -> list[str]:
    tasks = parse_task_plan(tasks_text)
    issues: list[str] = []
    if not tasks:
        return ["El plan de tareas no contiene ninguna sección '### TASK-...'."]

    seen: set[str] = set()
    covered: set[str] = set()
    for task in tasks:
        if task.task_id in seen:
            issues.append(f"{task.task_id}: identificador duplicado.")
        seen.add(task.task_id)
        if not task.requirement_ids:
            issues.append(f"{task.task_id}: no declara ningún REQ-XX.")
        covered.update(task.requirement_ids)
        if not task.acceptance:
            issues.append(f"{task.task_id}: falta 'Criterio de Aceptación'.")
        if not task.paths:
            issues.append(f"{task.task_id}: falta 'Archivo' o una ruta src/ verificable.")
        for path in task.paths:
            if contract.is_legacy_path(path):
                issues.append(f"{task.task_id}: ruta de compatibilidad prohibida '{path}'.")
            elif not contract.is_allowed_path(path):
                issues.append(f"{task.task_id}: ruta fuera del contrato '{path}'.")
        if task.depends_on and task.depends_on.lower() != "ninguna":
            for dep in re.findall(r"TASK-[\w.-]+", task.depends_on):
                if dep == task.task_id:
                    issues.append(f"{task.task_id}: no puede depender de sí misma.")

    expected_reqs = requirement_ids_from_text(requirements_text)
    missing = sorted(expected_reqs - covered)
    if missing:
        issues.append(
            "Requisitos sin tarea: " + ", ".join(missing)
        )
    return issues


def tasks_as_json(tasks_text: str) -> list[dict]:
    return [task.as_dict() for task in parse_task_plan(tasks_text)]


def verify_task_files(
    workspace,
    tasks_text: str,
    contract: ArchitectureContract,
) -> list[str]:
    """Comprueba que las rutas declaradas por tareas existan tras generar código."""
    from pathlib import Path

    ws = Path(workspace)
    issues: list[str] = []
    for task in parse_task_plan(tasks_text):
        for path in task.paths:
            candidate = ws / path.rstrip("/")
            if path.endswith("/"):
                if not candidate.is_dir():
                    issues.append(f"{task.task_id}: falta el directorio '{path}'.")
            elif not candidate.exists():
                issues.append(f"{task.task_id}: falta el archivo declarado '{path}'.")
    return issues
