"""Matriz determinista requisito → tarea → test → archivos generados."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.modules.codegen.static_gates import _find_test
from app.modules.codegen.tasks_contract import parse_task_plan
from app.modules.codegen.technical_requirements import TEST_NAME_RE

_TEST_FILE_SUFFIXES = {".py", ".ts", ".tsx"}


@dataclass
class RequirementTrace:
    tasks: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)


@dataclass
class TraceabilityReport:
    spec_id: str | None = None
    requirements: dict[str, RequirementTrace] = field(default_factory=dict)
    tasks: dict[str, dict[str, Any]] = field(default_factory=dict)
    tests: dict[str, dict[str, Any]] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "spec_id": self.spec_id,
            "requirements": {
                key: asdict(value) for key, value in self.requirements.items()
            },
            "tasks": self.tasks,
            "tests": self.tests,
            "issues": self.issues,
        }


def _technical_requirements(value: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in value.get("requirements", []):
        if isinstance(item, dict) and item.get("id"):
            result[str(item["id"]).upper()] = item
    return result


def _test_texts(workspace: Path | None) -> dict[str, str]:
    if workspace is None or not workspace.exists():
        return {}
    texts: dict[str, str] = {}
    roots = (
        workspace / "src" / "backend" / "tests",
        workspace / "src" / "backend" / "backend" / "tests",
        workspace / "src" / "frontend" / "src",
        workspace / "src" / "frontend" / "tests",
    )
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in _TEST_FILE_SUFFIXES:
                continue
            if any(part in {"node_modules", ".venv", "dist"} for part in path.parts):
                continue
            try:
                texts[path.as_posix()] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    return texts


def build_traceability(
    workspace: Path | None,
    technical_value: dict[str, Any],
    tasks_text: str,
    *,
    check_artifacts: bool = True,
) -> TraceabilityReport:
    report = TraceabilityReport(spec_id=str(technical_value.get("spec_id") or "") or None)
    technical = _technical_requirements(technical_value)
    tasks = parse_task_plan(tasks_text)
    texts = _test_texts(workspace) if check_artifacts else {}

    for req_id, item in technical.items():
        report.requirements[req_id] = RequirementTrace()
        tests = sorted(
            {
                name
                for raw in item.get("required_tests") or []
                for name in TEST_NAME_RE.findall(str(raw))
            }
        )
        report.requirements[req_id].tests = tests
        if not tests:
            report.issues.append(f"{req_id}: no declara tests ejecutables test_...")

    for task in tasks:
        report.tasks.setdefault(
            task.task_id,
            {"requirements": task.requirement_ids, "files": task.target_paths},
        )
        if not task.requirement_ids:
            report.issues.append(f"{task.task_id}: no declara requisito técnico")
        if not task.target_paths:
            report.issues.append(f"{task.task_id}: no declara archivos objetivo")
        for req_id in task.requirement_ids:
            if req_id not in technical:
                report.issues.append(f"{task.task_id}: requisito inexistente {req_id}")
                continue
            report.requirements[req_id].tasks.append(task.task_id)
            report.requirements[req_id].files.extend(task.target_paths)
            if check_artifacts:
                for path in task.target_paths:
                    if workspace is not None and not (workspace / path.rstrip("/")).exists():
                        report.issues.append(
                            f"{task.task_id}: no existe el archivo declarado {path}"
                        )

    for req_id, req in report.requirements.items():
        if not req.tasks:
            report.issues.append(f"{req_id}: sin tarea asociada")
        if not req.tests or not check_artifacts:
            continue
        for test_name in req.tests:
            exists, assertive = _find_test(test_name, texts)
            report.tests[test_name] = {
                "requirements": [req_id],
                "found": exists,
                "assertive": assertive,
            }
            if not exists:
                report.issues.append(f"{test_name}: test requerido no encontrado")
            elif not assertive:
                report.issues.append(
                    f"{test_name}: el test no contiene una assertion verificable"
                )

    return report
