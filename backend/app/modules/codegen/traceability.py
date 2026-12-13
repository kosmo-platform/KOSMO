"""Matriz determinista requisito → tarea → test → archivos generados."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from app.modules.codegen.static_gates import _find_test, read_generated_text
from app.modules.codegen.tasks_contract import parse_task_plan
from app.modules.codegen.technical_requirements import TEST_NAME_RE, required_test_names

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
            content = read_generated_text(path)
            if content:
                texts[path.as_posix()] = content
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

    for req_id, req_trace in report.requirements.items():
        if not req_trace.tasks:
            report.issues.append(f"{req_id}: sin tarea asociada")
        if not req_trace.tests or not check_artifacts:
            continue
        for test_name in req_trace.tests:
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


_XML_DOCTYPE_OR_ENTITY_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)


class _SafeJUnitXMLParser(HTMLParser):
    """Parser de reportes JUnit XML sin DTD/entidades externas (previene XXE/Billion Laughs)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.passed: set[str] = set()
        self.failed: set[str] = set()
        self.has_pytest = False
        self._current_case: dict[str, Any] | None = None

    def _record_case(self, raw_attr_name: str, *, failed: bool, skipped: bool) -> None:
        raw_name = raw_attr_name.split("[", 1)[0].strip()
        if not raw_name:
            return
        if failed:
            self.failed.add(raw_name)
        elif not skipped:
            self.passed.add(raw_name)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_low = tag.lower()
        if tag_low == "testcase":
            if self._current_case is not None:
                self._record_case(
                    self._current_case["name"],
                    failed=self._current_case["failed"],
                    skipped=self._current_case["skipped"],
                )
            self.has_pytest = True
            attr_name = str(dict(attrs).get("name") or "")
            self._current_case = {"name": attr_name, "failed": False, "skipped": False}
        elif self._current_case is not None and tag_low in ("failure", "error"):
            self._current_case["failed"] = True
        elif self._current_case is not None and tag_low == "skipped":
            self._current_case["skipped"] = True

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_low = tag.lower()
        if tag_low == "testcase":
            self.has_pytest = True
            attr_name = str(dict(attrs).get("name") or "")
            self._record_case(attr_name, failed=False, skipped=False)
        elif self._current_case is not None and tag_low in ("failure", "error"):
            self._current_case["failed"] = True
        elif self._current_case is not None and tag_low == "skipped":
            self._current_case["skipped"] = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "testcase" and self._current_case is not None:
            self._record_case(
                self._current_case["name"],
                failed=self._current_case["failed"],
                skipped=self._current_case["skipped"],
            )
            self._current_case = None

    def close(self) -> None:
        if self._current_case is not None:
            self._record_case(
                self._current_case["name"],
                failed=self._current_case["failed"],
                skipped=self._current_case["skipped"],
            )
            self._current_case = None
        super().close()


def parse_executed_tests(workspace: Path) -> tuple[set[str], set[str], bool, bool]:
    """Lee reportes reales de pytest (JUnit XML) y vitest (JSON) si existen en `.kosmo/`."""
    passed: set[str] = set()
    failed: set[str] = set()
    has_pytest = False
    has_vitest = False

    junit_path = workspace / ".kosmo" / "pytest-report.xml"
    if junit_path.is_file():
        try:
            raw_xml = read_generated_text(junit_path)
            if not _XML_DOCTYPE_OR_ENTITY_RE.search(raw_xml):
                parser = _SafeJUnitXMLParser()
                parser.feed(raw_xml)
                parser.close()
                has_pytest = parser.has_pytest
                passed.update(parser.passed)
                failed.update(parser.failed)
        except OSError:
            pass

    vitest_path = workspace / ".kosmo" / "vitest-report.json"
    if vitest_path.is_file():
        try:
            data = json.loads(read_generated_text(vitest_path))
            for suite in data.get("testResults", []) if isinstance(data, dict) else []:
                if not isinstance(suite, dict):
                    continue
                for assertion_result in suite.get("assertionResults", []) or []:
                    if not isinstance(assertion_result, dict):
                        continue
                    has_vitest = True
                    status = str(assertion_result.get("status") or "").lower()
                    blob = f"{assertion_result.get('title') or ''} {assertion_result.get('fullName') or ''}"
                    for name in TEST_NAME_RE.findall(blob):
                        if status == "passed":
                            passed.add(name)
                        elif status == "failed":
                            failed.add(name)
        except (OSError, ValueError, TypeError):
            pass

    return passed, failed, has_pytest, has_vitest


def verify_executed_tests(workspace: Path, technical_value: dict[str, Any] | None) -> list[str]:
    """Valida que los `required_tests` realmente se ejecutaron y aprobaron en SandboxVerifier."""
    expected = required_test_names(technical_value)
    if not expected:
        return []
    passed, failed, has_pytest, has_vitest = parse_executed_tests(workspace)
    if not has_pytest and not has_vitest:
        return []
    unpassed: list[str] = []
    for name in sorted(expected):
        if name in failed:
            unpassed.append(name)
        elif name.startswith("test_ui_"):
            if has_vitest and name not in passed:
                unpassed.append(name)
        elif has_pytest and name not in passed:
            unpassed.append(name)
    if unpassed:
        return [
            "Tests obligatorios de contrato no ejecutados o fallidos en SandboxVerifier: "
            + ", ".join(unpassed[:10])
        ]
    return []
