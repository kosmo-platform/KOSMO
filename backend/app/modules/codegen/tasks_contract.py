"""Parseo y validación determinista del plan de tareas Markdown."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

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
    target_paths: list[str]
    acceptance: str
    description: str
    depends_on: str

    def as_dict(self) -> dict:
        return asdict(self)


def parse_task_plan(text: str) -> list[ParsedTask]:
    matches = list(TASK_HEADING.finditer(text or ""))
    tasks: list[ParsedTask] = []
    for index, match in enumerate(matches):
        block_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        task_id = match.group(1).strip()
        block = text[match.end():block_end]
        fields = {key.strip(): value.strip() for key, value in FIELD.findall(block)}
        raw_reqs = " ".join(
            [
                fields.get("Requisito Satisfecho", ""),
                fields.get("Requisitos", ""),
                block,
            ]
        )
        req_ids = sorted({f"REQ-{int(req_num):02d}" for req_num in REQ.findall(raw_reqs)})
        paths = sorted({path_token.rstrip(".,;:)") for path_token in PATH.findall(block)})
        archivo = fields.get("Archivo", "") or fields.get("Archivos", "")
        target_paths = sorted({path_token.rstrip(".,;:)") for path_token in PATH.findall(archivo)}) or paths
        tasks.append(
            ParsedTask(
                task_id=task_id,
                title=task_id.split(":", 1)[1].strip() if ":" in task_id else "",
                requirement_ids=req_ids,
                paths=paths,
                target_paths=target_paths,
                acceptance=fields.get("Criterio de Aceptación", ""),
                description=fields.get("Descripción", ""),
                depends_on=fields.get("Dependencias", ""),
            )
        )
    return tasks


def requirement_ids_from_text(requirements_text: str) -> set[str]:
    return {
        f"REQ-{int(req_num):02d}"
        for req_num in re.findall(r"###\s+(?:Requisito|Requirement)\s+(\d+)", requirements_text or "", re.IGNORECASE)
    }


LEGACY_PATH_PATTERNS = (
    (re.compile(r"src/backend/models/[^\s`,\)]+\.py"), "{backend}/models.py"),
    (re.compile(r"src/backend/schemas/[^\s`,\)]+\.py"), "{backend}/schemas.py"),
    (re.compile(r"src/backend/services/[^\s`,\)]+\.py"), "{backend}/services.py"),
    (re.compile(r"src/backend/routers/[^\s`,\)]+\.py"), "{backend}/routes.py"),
)


def normalize_task_plan(tasks_text: str, contract: ArchitectureContract) -> str:
    """Normaliza rutas heredadas en el plan sin alterar sus requisitos ni criterios."""
    normalized = tasks_text or ""
    normalized = normalized.replace("src/backend/database.py", "src/backend/backend/database.py")
    normalized = normalized.replace("src/backend/main.py", "src/backend/backend/main.py")
    for pattern, replacement in LEGACY_PATH_PATTERNS:
        normalized = pattern.sub(replacement.format(backend=contract.backend_dir), normalized)
    normalized = normalized.replace(
        "src/frontend/src/pages/", f"{contract.frontend_dir}/"
    ).replace(
        "src/frontend/src/components/", f"{contract.frontend_dir}/components/"
    )
    return normalized


def validate_task_plan(
    tasks_text: str,
    requirements_text: str,
    contract: ArchitectureContract,
    *,
    required_requirement_ids: set[str] | None = None,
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
        if not task.requirement_ids and required_requirement_ids is None:
            issues.append(f"{task.task_id}: no declara ningún REQ-XX.")
        covered.update(task.requirement_ids)
        if not task.acceptance:
            issues.append(f"{task.task_id}: falta 'Criterio de Aceptación'.")
        if not task.target_paths:
            issues.append(f"{task.task_id}: falta 'Archivo' o una ruta src/ verificable.")
        for path in task.target_paths:
            if contract.is_legacy_path(path):
                issues.append(f"{task.task_id}: ruta de compatibilidad prohibida '{path}'.")
            elif not contract.is_allowed_path(path):
                issues.append(f"{task.task_id}: ruta fuera del contrato '{path}'.")
        if task.depends_on and task.depends_on.lower() != "ninguna":
            for dependency_id in re.findall(r"TASK-[\w.-]+", task.depends_on):
                if dependency_id == task.task_id:
                    issues.append(f"{task.task_id}: no puede depender de sí misma.")

    expected_reqs = (
        required_requirement_ids
        if required_requirement_ids is not None
        else requirement_ids_from_text(requirements_text)
    )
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
) -> list[str]:
    """Comprueba que las rutas declaradas por tareas existan tras generar código."""
    workspace_dir = Path(workspace)
    issues: list[str] = []
    for task in parse_task_plan(tasks_text):
        for path in task.target_paths:
            candidate = workspace_dir / path.rstrip("/")
            if path.endswith("/"):
                if not candidate.is_dir():
                    issues.append(f"{task.task_id}: falta el directorio '{path}'.")
            elif not candidate.exists():
                issues.append(f"{task.task_id}: falta el archivo declarado '{path}'.")
    return issues
