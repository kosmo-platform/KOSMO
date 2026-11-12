"""Contrato técnico oculto que traduce requisitos de negocio a reglas de ingeniería.

El ciudadano ve requisitos EARS. Este documento interno añade contratos API,
invariantes, casos límite y pruebas obligatorias. Nunca se expone en la UI.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.tasks_contract import requirement_ids_from_text

DOC_KEY = "technical_requirements"
SYSTEM_PROMPT = """Eres un arquitecto de software senior. Traduce requisitos de negocio EARS a un CONTRATO TÉCNICO OCULTO, preciso y ejecutable para OpenCode.

Devuelve ÚNICAMENTE un objeto JSON válido, sin markdown, sin explicaciones y sin bloques de código.

Formato obligatorio:
{
  "module": "slug del módulo",
  "requirements": [
    {
      "id": "REQ-01",
      "business_goal": "objetivo de negocio en una frase",
      "api_contracts": ["método ruta -> comportamiento y códigos"],
      "data_rules": ["tabla/campo, nulabilidad, unicidad, defaults"],
      "security_rules": ["autenticación/autorización/validación requerida"],
      "state_transitions": ["estado anterior -> evento -> estado nuevo"],
      "error_cases": [{"case": "condición", "expected": "respuesta esperada"}],
      "required_tests": ["nombre de test o comportamiento que debe probarse"]
    }
  ],
  "cross_cutting": ["reglas globales de seguridad, auditoría o consistencia"],
  "quality": {
    "has_ui": true,
    "has_api": true,
    "has_database": true,
    "has_auth": true,
    "has_audit": true,
    "strict_typescript": true,
    "frontend_component_tests": true,
    "backend_integration_tests": true,
    "e2e": {"required": true, "flows": ["flujo-principal"]}
  },
  "ui": {
    "routes": ["/"],
    "api_mocks": [{"method": "GET", "path": "/api/recurso", "status": 200, "body": {"items": [], "total": 0}}],
    "flows": [{"id": "flujo-principal", "requirement_id": "REQ-01", "steps": [{"action": "goto", "path": "/"}, {"action": "expect_visible", "selector": "#root"}]}]
  }
}

Reglas:
- Incluye TODOS los REQ-XX del documento de requisitos, sin inventar ni omitir IDs.
- Cada requisito debe tener al menos un contrato técnico y al menos un test obligatorio.
- Declara explícitamente casos límite: null, vacío, duplicado, no autorizado, no encontrado, transición inválida.
- Cada entrada de `required_tests` debe usar un nombre ejecutable `test_...`; no uses descripciones vagas.
- Cada test obligatorio debe contener al menos una assertion real; los tests vacíos o con solo `pass` son inválidos.
- Incluye al menos un test negativo por requisito cuando existan casos de error, duplicados, permisos o transiciones inválidas.
- La persistencia de producción y verificación es PostgreSQL. SQLite solo se usa en pruebas locales aisladas. El esquema se gestiona con migraciones Alembic; no uses `Base.metadata.create_all` como estrategia de producción.
- No ejecutes migraciones contra SQLite ni crees `app.db` como base de verificación.
- No diseñes migraciones manuales: KOSMO ejecuta `alembic revision --autogenerate` después del agente y valida con `alembic check`.
- Usa el contrato de arquitectura recibido. No inventes rutas de compatibilidad.
- No incluyas secretos, tokens, contraseñas reales ni datos personales.
- El contrato debe ser compatible con los requisitos de negocio; si hay conflicto, prevalece el requisito de negocio.
- `quality` debe ser coherente con las capacidades reales: no marques UI/E2E si el módulo no tiene interfaz; si hay UI, define flujos E2E completos que cubran setup/login/CRUD/errores relevantes. Incluye nombres de tests de componentes en `quality.frontend_component_tests` cuando aplique.
- Los flujos E2E deben tener datos completos y selectores estables (role/testId/label o IDs existentes). No dependas de mocks de la API propia.
"""


def content_hash(value: str | None) -> str:
    """Hash estable del contenido que invalida el contrato y las tareas."""
    normalized = (value or "").replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


GENERATION_STATE_KEYS = {
    "requirements_hash",
    "tasks_hash",
    "technical_hash",
    "traceability",
    "traceability_valid",
}


def technical_hash(value: dict[str, Any]) -> str:
    """Hash del contrato sin el estado mutable de generación."""
    payload = {
        key: item for key, item in value.items() if key not in GENERATION_STATE_KEYS
    }
    return content_hash(json.dumps(payload, ensure_ascii=False, sort_keys=True))

_QUALITY_TEXT_KEYS = ("api_contracts", "data_rules", "security_rules", "business_goal")


def _quality_strings(value: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in value.get("requirements", []):
        if not isinstance(item, dict):
            continue
        for key in _QUALITY_TEXT_KEYS:
            raw = item.get(key)
            if isinstance(raw, list):
                parts.extend(str(entry) for entry in raw)
            elif raw:
                parts.append(str(raw))
    cross = value.get("cross_cutting")
    if isinstance(cross, list):
        parts.extend(str(entry) for entry in cross)
    return " ".join(parts).lower()


def normalize_quality(value: dict[str, Any]) -> dict[str, Any]:
    """Deriva un contrato de calidad aunque el modelo omita el bloque `quality`.

    Es deliberadamente tolerante: la ausencia de datos no bloquea la generación,
    pero deja explícitas las capacidades que deben verificarse.
    """
    raw = value.get("quality") if isinstance(value.get("quality"), dict) else {}
    ui = value.get("ui") if isinstance(value.get("ui"), dict) else {}
    flows = [
        str(flow.get("id"))
        for flow in (ui.get("flows") or [])
        if isinstance(flow, dict) and flow.get("id")
    ]
    text = _quality_strings(value)
    has_api = bool(raw.get("has_api", any(
        isinstance(item, dict) and item.get("api_contracts")
        for item in value.get("requirements", [])
    )))
    has_database = bool(raw.get("has_database", any(
        isinstance(item, dict) and item.get("data_rules")
        for item in value.get("requirements", [])
    )))
    has_ui = bool(raw.get("has_ui", bool(ui.get("routes") or ui.get("flows"))))
    e2e_raw = raw.get("e2e") if isinstance(raw.get("e2e"), dict) else {}
    raw_flows = e2e_raw.get("flows") or flows
    e2e_flows = [
        str(flow.get("id")) if isinstance(flow, dict) and flow.get("id") else str(flow)
        for flow in raw_flows
        if flow
    ]
    e2e_required = bool(e2e_raw.get("required", has_ui and bool(e2e_flows)))
    quality = {
        "profile": str(raw.get("profile") or ("high" if has_ui else "standard")),
        "has_ui": has_ui,
        "has_api": has_api,
        "has_database": has_database,
        "has_auth": bool(raw.get("has_auth", any(word in text for word in ("auth", "login", "sesión", "sesion", "permiso", "rol", "role")))),
        "has_audit": bool(raw.get("has_audit", "audit" in text or "auditor" in text)),
        "strict_typescript": bool(raw.get("strict_typescript", True)),
        "frontend_component_tests": bool(raw.get("frontend_component_tests", has_ui)),
        "backend_integration_tests": bool(raw.get("backend_integration_tests", has_database)),
        "e2e": {"required": e2e_required, "flows": e2e_flows},
    }
    return quality



def with_generation_state(
    value: dict[str, Any],
    *,
    requirements_text: str,
    tasks_text: str | None = None,
) -> dict[str, Any]:
    updated = dict(value)
    updated["requirements_hash"] = content_hash(requirements_text)
    if tasks_text is not None:
        updated["tasks_hash"] = content_hash(tasks_text)
    updated["technical_hash"] = technical_hash(updated)
    return updated


TEST_NAME_RE = re.compile(r"\btest_[A-Za-z0-9_]+\b")


def required_test_names(value: dict[str, Any] | None) -> set[str]:
    names: set[str] = set()
    for item in (value or {}).get("requirements", []):
        if not isinstance(item, dict):
            continue
        for test in item.get("required_tests") or []:
            names.update(TEST_NAME_RE.findall(str(test)))
    return names


def verify_required_tests(workspace: Path, value: dict[str, Any] | None) -> list[str]:
    """Comprueba que los nombres de tests exigidos existan en el código generado."""
    names = required_test_names(value)
    if not names:
        return []
    roots = [
        workspace / "src" / "backend" / "tests",
        workspace / "src" / "backend" / "backend" / "tests",
        workspace / "src" / "frontend" / "src",
        workspace / "src" / "frontend" / "tests",
    ]
    bodies: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {".py", ".ts", ".tsx"}:
                continue
            if any(part in {"node_modules", ".venv", "dist"} for part in path.parts):
                continue
            try:
                bodies.append(path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    text = "\n".join(bodies)
    missing = []
    for name in sorted(names):
        back = re.search(rf"\bdef\s+{re.escape(name)}\s*\(", text)
        front = re.search(rf"\b{re.escape(name)}\b", text)
        if not (back or front):
            missing.append(name)
    return missing


def build_messages(
    *,
    spec_name: str | None,
    requirements_text: str,
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    contract: ArchitectureContract,
    incremental_context: str = "",
) -> list[BaseMessage]:
    human = (
        f"Módulo: {spec_name or 'Módulo'}\n"
        f"Slug canónico: {contract.module_slug}\n"
        f"Prefijo API: {contract.api_prefix}\n\n"
        f"=== CONTRATO DE ARQUITECTURA ===\n{contract.render_for_prompt()}\n"
        f"=== REQUISITOS EARS VISIBLES ===\n{requirements_text}\n\n"
        f"=== OVERVIEW ===\n{overview_text}\n\n"
        f"=== DISEÑO / ARCHIVOS ===\n{design_files}\n\n"
        f"=== CLASES / DIAGRAMA ===\n{design_classes}\n\n"
        f"=== STEERING ===\n{steering_text}\n\n"
        f"{incremental_context}\n"
        "Genera el contrato técnico completo. No omitas ningún REQ-XX."
    )
    return [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=human)]


def _extract_json(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(raw[start : end + 1])
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def validate(text: str, requirements_text: str, contract: ArchitectureContract) -> tuple[dict[str, Any] | None, list[str]]:
    value = _extract_json(text)
    if value is None:
        return None, ["La respuesta no es un objeto JSON válido."]
    issues: list[str] = []
    requirements = value.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        return value, ["Debe existir una lista 'requirements' no vacía."]
    expected = requirement_ids_from_text(requirements_text)
    seen: set[str] = set()
    for item in requirements:
        if not isinstance(item, dict):
            issues.append("Cada elemento de 'requirements' debe ser un objeto.")
            continue
        req_id = str(item.get("id") or "").strip().upper()
        if not re.fullmatch(r"REQ-\d{2,3}", req_id):
            issues.append(f"ID de requisito inválido: {req_id or '(vacío)'}.")
            continue
        if req_id in seen:
            issues.append(f"{req_id}: requisito duplicado.")
        seen.add(req_id)
        technical_fields = (
            item.get("api_contracts"),
            item.get("data_rules"),
            item.get("security_rules"),
            item.get("state_transitions"),
            item.get("error_cases"),
        )
        if not any(isinstance(field, list) and field for field in technical_fields):
            issues.append(f"{req_id}: falta al menos una regla técnica.")
        tests = item.get("required_tests")
        test_names = (
            {
                name
                for raw in tests
                for name in TEST_NAME_RE.findall(str(raw))
            }
            if isinstance(tests, list)
            else set()
        )
        if not isinstance(tests, list) or not tests:
            issues.append(f"{req_id}: falta 'required_tests'.")
        elif not test_names:
            issues.append(f"{req_id}: 'required_tests' no declara nombres test_...")
        elif item.get("error_cases") and len(test_names) < 2:
            issues.append(
                f"{req_id}: con casos de error debe declarar al menos un test positivo y uno negativo."
            )
    missing = sorted(expected - seen)
    if missing:
        issues.append("Requisitos sin contrato técnico: " + ", ".join(missing))
    value["quality"] = normalize_quality(value)
    return value, issues


def render_markdown(value: dict[str, Any]) -> str:
    lines = [f"# Contrato técnico: {value.get('module', 'módulo')}", ""]
    for item in value.get("requirements", []):
        if not isinstance(item, dict):
            continue
        lines.append(f"## {item.get('id', 'REQ-?')}: {item.get('business_goal', '')}")
        for key, label in (
            ("api_contracts", "API"),
            ("data_rules", "Datos"),
            ("security_rules", "Seguridad"),
            ("state_transitions", "Estados"),
            ("required_tests", "Tests obligatorios"),
        ):
            values = item.get(key) or []
            if values:
                lines.append(f"### {label}")
                lines.extend(f"- {entry}" for entry in values)
        errors = item.get("error_cases") or []
        if errors:
            lines.append("### Casos de error")
            for entry in errors:
                if isinstance(entry, dict):
                    lines.append(f"- {entry.get('case')}: {entry.get('expected')}")
        lines.append("")
    quality = value.get("quality")
    if isinstance(quality, dict):
        lines.append("## Contrato de calidad")
        lines.append(f"- Perfil: {quality.get('profile', 'standard')}")
        for key, label in (
            ("has_ui", "UI"),
            ("has_api", "API"),
            ("has_database", "Base de datos"),
            ("has_auth", "Autenticación/autorización"),
            ("has_audit", "Auditoría"),
            ("strict_typescript", "TypeScript estricto"),
            ("frontend_component_tests", "Tests de componentes"),
            ("backend_integration_tests", "Tests de integración backend"),
        ):
            lines.append(f"- {label}: {'sí' if quality.get(key) else 'no'}")
        e2e = quality.get("e2e") if isinstance(quality.get("e2e"), dict) else {}
        if e2e:
            flows = ", ".join(str(flow) for flow in (e2e.get("flows") or [])) or "sin flujos"
            lines.append(f"- E2E: {'sí' if e2e.get('required') else 'no'} ({flows})")
        lines.append("")
    cross = value.get("cross_cutting") or []
    if cross:
        lines.append("## Reglas transversales")
        lines.extend(f"- {entry}" for entry in cross)
    return "\n".join(lines).strip() + "\n"


def fallback(requirements_text: str, contract: ArchitectureContract) -> dict[str, Any]:
    """Contrato mínimo determinista: permite continuar si el modelo no responde."""
    chunks = re.split(r"(?m)^###\s+Requisito\s+(\d+)[^\n]*\n", requirements_text or "")
    requirements: list[dict[str, Any]] = []
    if len(chunks) >= 3:
        for index in range(1, len(chunks), 2):
            number = int(chunks[index])
            body = chunks[index + 1].strip() if index + 1 < len(chunks) else ""
            requirements.append(
                {
                    "id": f"REQ-{number:02d}",
                    "business_goal": body.splitlines()[0][:300] if body else "Requisito de negocio",
                    "api_contracts": [f"Implementar el comportamiento de REQ-{number:02d} en {contract.api_prefix}"],
                    "data_rules": [],
                    "security_rules": [],
                    "state_transitions": [],
                    "error_cases": [],
                    "required_tests": [f"test_req_{number:02d}_contract"],
                }
            )
    if not requirements:
        requirements.append(
            {
                "id": "REQ-01",
                "business_goal": "Implementar el requisito principal del módulo.",
                "api_contracts": [f"Implementar el contrato en {contract.api_prefix}"],
                "data_rules": [],
                "security_rules": [],
                "state_transitions": [],
                "error_cases": [],
                "required_tests": ["test_req_01_contract"],
            }
        )
    return {
        "module": contract.module_slug,
        "requirements": requirements,
        "cross_cutting": [
            "Contrato generado en modo de recuperación; validar contra requisitos EARS.",
            "PostgreSQL en producción y verificación; SQLite solo en pruebas locales aisladas; esquema gestionado por Alembic.",
        ],
        "quality": normalize_quality({"requirements": requirements}),
        "fallback": True,
    }
