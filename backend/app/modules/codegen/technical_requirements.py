"""Contrato técnico oculto que traduce requisitos de negocio a reglas de ingeniería.

El ciudadano ve requisitos funcionales en lenguaje claro (historia de usuario + Funcionalidades).
Este documento interno traduce esos requisitos a contratos API, invariantes, casos límite y
pruebas obligatorias. Nunca se expone en la UI.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.db_profiles import get_db_target, ui_language_policy
from app.modules.codegen.tasks_contract import requirement_ids_from_text

DOC_KEY = "technical_requirements"
_E2E_RULES_BLOCK = (
    "- E2E flows MUST use complete valid data, standard email domains (`@example.com` or `@company.com`, NEVER `.test`/`.invalid`/`.local`), "
    "passwords of at least 8 characters, `action: \"select\"` (NEVER `fill`) for `<select>`, concrete paths without literal `:id` placeholders, "
    "stable CSS selectors (`#id`, `[data-testid=...]`, `[name=...]`) or flat step keys (`\"testId\": \"...\"`, `\"label\": \"...\"` for inputs/selects, `\"role\": \"button\", \"name\": \"...\"` or `\"testId\": \"...\"` for clickable buttons — NEVER wrap them inside `\"selector\": {...}` and NEVER use `label` for button clicks), "
    "and STRICT SEQUENTIAL COHERENCE: all flows share browser session state sequentially "
    "(if a flow switches user from the previous flow, log out via an `api` step `POST /auth/logout` or logout button before visiting `/login`), "
    "every entity/code used by a later flow (e.g., source/target records) MUST be created earlier in the same manifest, "
    "and no flow may mutate or delete a record needed intact by a later flow.\n"
    "- FRESH E2E DATABASE (CRITICAL IN MULTI-MODULE APPS): real E2E ALWAYS resets the DB after `alembic upgrade head`. "
    "If the app implements initial `/setup` or upstream auth, the first E2E flow MUST complete `/setup` (via UI or `api` step) "
    "and/or create/log in with that real user BEFORE visiting `/login` or protected routes; after any submit `click` on `/login` or `/setup`, "
    "MUST include an `expect_visible` (on the authenticated shell) or `expect_url` matching that role's real post-login redirect BEFORE the next `goto`. "
    "NEVER invent magic credentials or static IDs (`/items/1`, `/orders/:id`) not created earlier in the manifest "
    "(use `\"expected_status\": 201` and `\"capture\": {\"createdItemId\": \"id\"}` — mapping `{variableName: responseJsonField}` — on `api` steps and `${createdItemId}` in subsequent steps).\n"
    "- In `ui.flows`, use ONLY supported actions: `goto`, `fill`, `click`, `select`, `check`, `uncheck`, `expect_text`, `expect_visible`, "
    "`expect_url`, `expect_path`, `wait`, `api` (every flow MUST include at least one `expect_visible` or `expect_text`).\n"
    "- Read-only flows MUST declare `\"read_only\": true`. All other flows MUST perform at least one real API mutation (POST/PATCH/PUT/DELETE).\n"
)

_SYSTEM_PROMPT_TEMPLATE = """You are a senior software architect. Translate business requirements and user-visible features into an exact, executable HIDDEN TECHNICAL CONTRACT for OpenCode.

Return ONLY a single valid JSON object — no markdown, no explanations, no code fences.

Required schema:
{
  "module": "module_slug",
  "requirements": [
    {
      "id": "REQ-01",
      "business_goal": "one-sentence business goal",
      "acceptance_criteria": ["AC-1 verbatim or split branch criterion"],
      "ui_obligations": ["View (/route): form/table/button consuming POST /route"],
      "api_contracts": ["METHOD /path -> behavior and HTTP status codes"],
      "data_rules": ["table/column, nullability, uniqueness, defaults"],
      "security_rules": ["required auth/role/validation rules"],
      "state_transitions": ["previous_state -> event -> next_state"],
      "error_cases": [{"case": "condition", "expected": "expected response"}],
      "required_tests": ["test_req_01_ac1_positive", "test_req_01_ac2_negative", "test_ui_req_01_flow"]
    }
  ],
  "cross_cutting": ["global security, audit, or consistency rules"],
  "quality": {
    "has_ui": true,
    "has_api": true,
    "has_database": true,
    "has_auth": true,
    "has_audit": true,
    "strict_typescript": true,
    "frontend_component_tests": true,
    "backend_integration_tests": true,
    "security": {
      "authority": "backend",
      "session": "signed_token_or_server_session",
      "forbid_client_authorization": true
    },
    "e2e": {"required": true, "flows": ["main-flow"]}
  },
  "ui": {
    "routes": ["/"],
    "api_mocks": [{"method": "GET", "path": "/api/resource", "status": 200, "body": {"items": [], "total": 0}}],
    "flows": [{"id": "main-flow", "requirement_id": "REQ-01", "steps": [{"action": "goto", "path": "/"}, {"action": "expect_visible", "selector": "#root"}]}]
  }
}

Rules:
- Include EVERY REQ-XX from the requirements document without inventing or omitting IDs.
- Include ALL real acceptance criteria in `acceptance_criteria`. If a criterion mentions multiple subjects or states ("if source or target account is inactive", "if suspended or deactivated"), split them into explicit separate criteria.
- If two requirements describe an immediate transition after creation/registration (e.g. initial status and activation), define a single coherent state machine and keep completeness/uniqueness invariants symmetric between `POST` and `PATCH`/`PUT`.
- If `quality.has_ui` is true, declare in `ui_obligations` which React view, table, form, or button implements each requirement and which `api_contracts` endpoints it calls (including batch `/sync`, role change, `/auth/token`, profile, and query endpoints). Use `["backend_only"]` ONLY when the requirement has no UI interaction.
- Every `acceptance_criteria` item and critical `error_cases` branch MUST have a matching executable test in `required_tests` named `test_...`. If a requirement has real `ui_obligations` (not `backend_only`), include at least one frontend test (`test_ui_req_XX_...`).
- CRITICAL CONCISENESS (output token limit): use telegraphic phrases (max 12 words per item) in `acceptance_criteria`, `ui_obligations`, `api_contracts`, `data_rules`, `security_rules`, and `state_transitions`. In `ui.flows`, define 2 to 4 compact representative E2E flows without repeating setup/create steps unnecessarily so the JSON never truncates.
- Positive test: execute the main operation against the real endpoint/service with valid data and assert HTTP status, response body/persisted state, and observable side effects. Never settle for `assert response.status_code == 200`.
- Negative/edge test: cover every error branch (`401`, `403`, `404`, `409`, `422`, `423`, both sides of active/inactive relations, protection of privileged accounts against role/status changes) asserting status code and NO persistent mutation. Do not expect `404` when an unauthorized user queries another user's ID (must return `403` before existence lookup).
- Never generate empty or trivial framework tests (`405`, type checks); every test in `required_tests` must verify a concrete criterion or invariant (role isolation, idempotency, concurrency, audit trail, batch resilience).
- Every test must be independent and deterministic; use shared fixtures, `@example.com` or `@company.com` for test emails (NEVER `.test`, `.invalid`, `.local`, or `.localhost` — `EmailStr` rejects them with 422), and `tmp_path`/`tempfile` for files.
- Explicitly declare edge cases: null, empty, duplicate, unauthorized, not found, invalid transition.
- Every required test must contain meaningful assertions; empty tests or status-only tests are invalid.
{db_rules}- Do not design manual migrations: KOSMO runs `alembic revision --autogenerate` after the agent and validates with `alembic check`.
- Use the provided architecture contract. Never invent compatibility routes outside it.
- Never include real secrets, tokens, passwords, or personal data.
- Business requirements take precedence if any conflict arises with the contract.
- `quality` must match real capabilities: do not enable UI/E2E if the module has no UI; when UI exists, define complete E2E flows covering setup/login/CRUD/key errors and list frontend component test names in `quality.frontend_component_tests`.
- E2E flows MUST use complete valid data, standard email domains (`@example.com` or `@company.com`), stable selectors (`#id`, `[data-testid=...]`, `[name=...]`) or `{"testId": "..."}` / `{"label": "..."}`, and strict sequential session/entity coherence (logout before switching users; create referenced entities first; do not mutate records needed later). Include ALL required form fields. Never rely on self-API mocks or static UUIDs in paths.
- Every page, list, form, empty state, and success message MUST expose a stable `data-testid` (if a flow expects `*-list`, keep that container mounted even when empty). Use ONLY supported `ui.flows` actions: `goto`, `fill`, `click`, `select`, `check`, `uncheck`, `expect_text`, `expect_visible`, `expect_url`, `expect_path`, `wait`, `api` (at least one `expect_visible` or `expect_text` per flow).
- FRESH E2E DATABASE: E2E resets the DB after `alembic upgrade head`. Complete `/setup` and/or login with a real created user BEFORE visiting protected routes, and wait for authenticated shell (`expect_visible` / `expect_url`) after `/login` or `/setup` submit BEFORE the next `goto`. Never invent magic credentials or uncreated IDs (use `"capture": {"idVar": "id"}` and `${idVar}`).
- Prepare real prerequisite state for each E2E flow; use `api` steps only as preconditions/seeds, never to simulate the UI operation under test.
- Never turn an expected `409`/`403`/`422` into a success; duplicates/errors must be tested negatively and verified in persisted state.
- Read-only flows must set `"read_only": true`; others must trigger at least one real API mutation.
- Do not invent management endpoints just for E2E setup. If a passwordless module exposes `/auth/dev-session` for E2E, gate it behind `ALLOW_DEV_SESSION=1` / `ENVIRONMENT != "production"` and never seed demo data in production; if real password login (`POST /auth/login`) exists, NEVER use `/auth/dev-session` as an automatic frontend fallback.
- Identity & destructive operations: use only declared identity keys (email, phone, ISBN, etc.), never fuzzy names; validate group ownership before delete/purge and include false-positive / foreign-ID tests.
- Adaptive auth: if `quality.has_auth` is false, do not add artificial login, roles, sessions, or passwords.
- External services/AI: third-party API keys live only in backend env vars, never in frontend, logs, fixtures, or HTTP responses. Add timeouts, error handling, and fake/double tests.
- Quote `data-testid` values containing spaces or `@` in selectors; prefer clean IDs without emails. Login must wait for session/token persistence before navigating.
- When `quality.has_auth` is true, authorization MUST live in the backend: hashed passwords, signed tokens or server-side sessions, and per-request session/role validation (`401`/`403` before `404`). NEVER trust `X-Actor-Rol`, `X-Actor-Id`, `localStorage`, or UI role selectors for authorization. Include `401`, `403`, and header/localStorage privilege-escalation tests.
- If scope is only single-admin initial setup without secondary users/login, issue session/token on admin creation. However, if the module manages multiple accounts/roles or requires re-login, NEVER declare passwordless auth: require password on setup, initial/activation password support for all roles, `POST /auth/login`, `POST /auth/logout`, `/login` with role-based redirect, and valid/invalid (`401`) + multi-role login tests without `/auth/dev-session`.
- When passwords exist, enforce min 8 chars in backend and frontend and test weak password -> `422`. Avoid `localStorage` tokens when secure session is required; prefer memory/`sessionStorage` + `HttpOnly` cookie.
- When using `EmailStr`, ensure `email-validator` is in the generated `.venv`; never remove email validation or add homegrown JWT/hash fallbacks.
- Never modify `pyproject.toml` or `uv.lock` to bypass network/cache, vendor wheels, use `--no-index`, or drop `ruff`/`pytest`/`httpx` from dev dependencies.
- LANGUAGE PRESERVATION: preserve strictly the configured project language for `business_goal`, literal error messages, UI labels, and acceptance criteria without mixing Spanish and English.
"""


def get_technical_requirements_system_prompt(
    db_engine: str | None = None,
    content_language: str = "es",
) -> str:
    base = _SYSTEM_PROMPT_TEMPLATE.replace("{db_rules}", get_db_target(db_engine).technical_requirements_db_rules)
    policy = ui_language_policy(content_language)
    return f"{policy}\n\n{base}\n\n{policy}"


def content_hash(value: str | None) -> str:
    """Hash estable del contenido que invalida el contrato y las tareas."""
    normalized = (value or "").replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


GENERATION_STATE_KEYS = {
    "requirements_hash",
    "spec_inputs_hash",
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
    has_database = bool(
        raw.get(
            "has_database",
            any(
                isinstance(item, dict) and item.get("data_rules")
                for item in value.get("requirements", [])
            )
            or any(word in text for word in ("sqlite", "postgresql", "sqlalchemy", "alembic", "base de datos")),
        )
    )
    has_ui_obligations = any(
        isinstance(item, dict) and item.get("ui_obligations")
        for item in value.get("requirements", [])
    )
    has_ui = bool(raw.get("has_ui", bool(ui.get("routes") or ui.get("flows") or has_ui_obligations)))
    e2e_raw = raw.get("e2e") if isinstance(raw.get("e2e"), dict) else {}
    raw_flows = e2e_raw.get("flows") or flows
    e2e_flows = [
        str(flow.get("id")) if isinstance(flow, dict) and flow.get("id") else str(flow)
        for flow in raw_flows
        if flow
    ]
    e2e_required = bool(e2e_raw.get("required", has_ui and bool(e2e_flows)))
    has_auth = bool(raw.get("has_auth", any(word in text for word in ("auth", "login", "sesión", "sesion", "permiso", "rol", "role"))))
    security_raw = raw.get("security") if isinstance(raw.get("security"), dict) else {}
    quality = {
        "profile": str(raw.get("profile") or ("high" if has_ui else "standard")),
        "has_ui": has_ui,
        "has_api": has_api,
        "has_database": has_database,
        "has_auth": has_auth,
        "has_audit": bool(raw.get("has_audit", "audit" in text or "auditor" in text)),
        "strict_typescript": bool(raw.get("strict_typescript", True)),
        "frontend_component_tests": bool(raw.get("frontend_component_tests", has_ui)),
        "backend_integration_tests": bool(raw.get("backend_integration_tests", has_database)),
        "security": {
            "enabled": has_auth,
            "authority": "backend" if has_auth else "not_applicable",
            "session": str(security_raw.get("session") or ("signed_token_or_server_session" if has_auth else "not_applicable")),
            "forbid_client_authorization": bool(security_raw.get("forbid_client_authorization", has_auth)),
            "forbid_role_headers": True,
        },
        "e2e": {"required": e2e_required, "flows": e2e_flows},
    }
    return quality



def with_generation_state(
    value: dict[str, Any],
    *,
    requirements_text: str,
    tasks_text: str | None = None,
    spec_inputs_text: str | None = None,
) -> dict[str, Any]:
    updated = dict(value)
    updated["requirements_hash"] = content_hash(requirements_text)
    if spec_inputs_text is not None:
        updated["spec_inputs_hash"] = content_hash(spec_inputs_text)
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


_REQ_SECTION_RE = re.compile(
    r"(?mi)^###\s+(?:Requisito|Requirement)\s+(\d+)\b[^\n]*"
)


def split_requirement_sections(requirements_text: str) -> tuple[str, list[tuple[str, str]]]:
    """Divide `requirements.md` en (preámbulo, [(REQ-XX, sección), ...])."""
    text = requirements_text or ""
    matches = list(_REQ_SECTION_RE.finditer(text))
    if not matches:
        return text, []
    preamble = text[: matches[0].start()].strip()
    sections: list[tuple[str, str]] = []
    seen: set[str] = set()
    for section_idx, match in enumerate(matches):
        req_id = f"REQ-{int(match.group(1)):02d}"
        section_end = matches[section_idx + 1].start() if section_idx + 1 < len(matches) else len(text)
        section_text = text[match.start() : section_end].strip()
        if req_id in seen:
            continue
        seen.add(req_id)
        sections.append((req_id, section_text))
    return preamble, sections


def chunk_requirement_sections(
    sections: list[tuple[str, str]],
    *,
    batch_size: int = 4,
) -> list[list[tuple[str, str]]]:
    size = max(1, batch_size)
    return [sections[start_idx : start_idx + size] for start_idx in range(0, len(sections), size)]


def _shared_context_text(
    *,
    spec_name: str | None,
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    contract: ArchitectureContract,
    incremental_context: str = "",
) -> str:
    return (
        f"Módulo: {spec_name or 'Módulo'}\n"
        f"Slug canónico: {contract.module_slug}\n"
        f"Prefijo API: {contract.api_prefix}\n\n"
        f"=== CONTRATO DE ARQUITECTURA ===\n{contract.render_for_prompt()}\n"
        f"=== OVERVIEW ===\n{overview_text}\n\n"
        f"=== DISEÑO / ARCHIVOS ===\n{design_files}\n\n"
        f"=== CLASES / DIAGRAMA ===\n{design_classes}\n\n"
        f"=== STEERING ===\n{steering_text}\n\n"
        f"{incremental_context}\n"
    )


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
    content_language: str = "es",
) -> list[BaseMessage]:
    shared = _shared_context_text(
        spec_name=spec_name,
        overview_text=overview_text,
        design_files=design_files,
        design_classes=design_classes,
        steering_text=steering_text,
        contract=contract,
        incremental_context=incremental_context,
    )
    human = (
        f"{shared}"
        f"=== VISIBLE FUNCTIONAL REQUIREMENTS ===\n{requirements_text}\n\n"
        "Generate the complete technical contract. Do not omit any REQ-XX."
    )
    return [
        SystemMessage(content=get_technical_requirements_system_prompt(content_language=content_language)),
        HumanMessage(content=human),
    ]


def build_global_metadata_messages(
    *,
    spec_name: str | None,
    requirements_text: str,
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    contract: ArchitectureContract,
    incremental_context: str = "",
    content_language: str = "es",
) -> list[BaseMessage]:
    """Compact prompt that generates only global metadata (`quality`, `ui`, `cross_cutting`)."""
    policy = ui_language_policy(content_language)
    system = (
        f"{policy}\n\n"
        "You are a senior software architect. Return ONLY a valid JSON object (no markdown or ```), "
        "with ONLY the global structure of the technical contract (WITHOUT the 'requirements' array):\n"
        "{\n"
        '  "module": "module_slug",\n'
        '  "cross_cutting": ["global security/audit/persistence rules <=12 words"],\n'
        '  "quality": {"has_ui": true, "has_api": true, "has_database": true, "has_auth": true, "has_audit": true, '
        '"strict_typescript": true, "frontend_component_tests": true, "backend_integration_tests": true, '
        '"security": {"authority": "backend", "session": "signed_token_or_server_session", "forbid_client_authorization": true}, '
        '"e2e": {"required": true, "flows": ["flow-1"]}},\n'
        '  "ui": {"routes": ["/"], "api_mocks": [], "flows": [{"id": "flow-1", "requirement_id": "REQ-01", "steps": [{"action": "goto", "path": "/"}]}]}\n'
        "}\n"
        "Rules: define 2 to 4 compact E2E flows covering login/CRUD/main errors without fake data; "
        "if the spec has no UI, set has_ui=false and ui.routes=[].\n"
        + _E2E_RULES_BLOCK
        + f"\n{policy}"
    )
    shared = _shared_context_text(
        spec_name=spec_name,
        overview_text=overview_text,
        design_files=design_files,
        design_classes=design_classes,
        steering_text=steering_text,
        contract=contract,
        incremental_context=incremental_context,
    )
    human = (
        f"{shared}"
        f"=== VISIBLE FUNCTIONAL REQUIREMENTS ===\n{requirements_text}\n\n"
        "Return ONLY the global JSON object (`module`, `cross_cutting`, `quality`, `ui`), WITHOUT `requirements`."
    )
    return [SystemMessage(content=system), HumanMessage(content=human)]


def build_batch_messages(
    *,
    spec_name: str | None,
    preamble: str,
    batch_sections: list[tuple[str, str]],
    overview_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str,
    contract: ArchitectureContract,
    incremental_context: str = "",
    has_ui: bool = True,
    content_language: str = "es",
) -> list[BaseMessage]:
    """Scoped prompt to generate the technical contract for a small batch of requirements."""
    target_ids = [req_id for req_id, _ in batch_sections]
    batch_text = "\n\n".join(section_text for _, section_text in batch_sections)
    if preamble:
        batch_text = f"{preamble}\n\n{batch_text}"
    shared = _shared_context_text(
        spec_name=spec_name,
        overview_text=overview_text,
        design_files=design_files,
        design_classes=design_classes,
        steering_text=steering_text,
        contract=contract,
        incremental_context=incremental_context,
    )
    ui_note = (
        "This module HAS UI (`has_ui=true`): every requirement with endpoints/interaction MUST declare real `ui_obligations` (or `['backend_only']` if none)."
        if has_ui
        else "This module has NO UI (`has_ui=false`): use `ui_obligations: ['backend_only']`."
    )
    human = (
        f"{shared}"
        f"=== CURRENT BATCH REQUIREMENTS ({', '.join(target_ids)}) ===\n{batch_text}\n\n"
        f"{ui_note}\n"
        f"Return ONLY this JSON (do NOT return 'ui' or 'quality', only 'module' and 'requirements' with exactly {', '.join(target_ids)}):\n"
        '{"module": "' + contract.module_slug + '", "requirements": [...]}'
    )
    return [
        SystemMessage(content=get_technical_requirements_system_prompt(content_language=content_language)),
        HumanMessage(content=human),
    ]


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


def _validate_requirement_items(
    requirements: Any,
    expected: set[str],
    *,
    has_ui_flag: bool,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    if not isinstance(requirements, list) or not requirements:
        return {}, ["Debe existir una lista 'requirements' no vacía."]
    issues: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in requirements:
        if not isinstance(item, dict):
            issues.append("Cada elemento de 'requirements' debe ser un objeto.")
            continue
        req_id = str(item.get("id") or "").strip().upper()
        if not re.fullmatch(r"REQ-\d{2,3}", req_id):
            issues.append(f"ID de requisito inválido: {req_id or '(vacío)'}.")
            continue
        if req_id in by_id:
            issues.append(f"{req_id}: requisito duplicado.")
            continue
        normalized_item = dict(item)
        normalized_item["id"] = req_id
        by_id[req_id] = normalized_item
        technical_fields = (
            normalized_item.get("api_contracts"),
            normalized_item.get("data_rules"),
            normalized_item.get("security_rules"),
            normalized_item.get("state_transitions"),
            normalized_item.get("error_cases"),
        )
        if not any(isinstance(field, list) and field for field in technical_fields):
            issues.append(f"{req_id}: falta al menos una regla técnica.")
        tests = normalized_item.get("required_tests")
        test_names = (
            {name for raw in tests for name in TEST_NAME_RE.findall(str(raw))}
            if isinstance(tests, list)
            else set()
        )
        if not isinstance(tests, list) or not tests:
            issues.append(f"{req_id}: falta 'required_tests'.")
        elif not test_names:
            issues.append(f"{req_id}: 'required_tests' no declara nombres test_...")
        elif len(test_names) < 2:
            issues.append(
                f"{req_id}: debe declarar al menos dos tests: uno positivo y uno negativo."
            )
        criteria = normalized_item.get("acceptance_criteria")
        if isinstance(criteria, list):
            clean_criteria = [str(criterion).strip() for criterion in criteria if str(criterion).strip()]
            if clean_criteria and len(test_names) < max(2, len(clean_criteria)):
                issues.append(
                    f"{req_id}: declara {len(clean_criteria)} criterios en 'acceptance_criteria' "
                    f"pero solo {len(test_names)} tests en 'required_tests'; agrega un test por cada criterio/rama."
                )
            ui_obs = normalized_item.get("ui_obligations")
            if (
                has_ui_flag
                and normalized_item.get("api_contracts")
                and (not isinstance(ui_obs, list) or not [obligation for obligation in ui_obs if str(obligation).strip()])
            ):
                issues.append(
                    f"{req_id}: falta 'ui_obligations' para garantizar cobertura Frontend (o ['backend_only'] si no aplica UI)."
                )
    missing = sorted(expected - set(by_id))
    if missing:
        issues.append("Requisitos sin contrato técnico: " + ", ".join(missing))
    return by_id, issues


def validate_requirements_batch(
    text: str,
    expected_ids: set[str],
    *,
    has_ui: bool,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Valida el JSON parcial de un lote de requisitos sin exigir los del resto del módulo."""
    value = _extract_json(text)
    if value is None:
        return {}, ["La respuesta del lote no es un objeto JSON válido."]
    return _validate_requirement_items(
        value.get("requirements"),
        expected_ids,
        has_ui_flag=has_ui,
    )


def is_recovery_contract(value: dict[str, Any] | None) -> bool:
    """True si el contrato técnico provino de recuperación determinista sin LLM válido."""
    if not isinstance(value, dict):
        return True
    if value.get("fallback"):
        return True
    cross = " ".join(str(item) for item in (value.get("cross_cutting") or [])).lower()
    if "modo de recuperación" in cross:
        return True
    reqs = [item for item in (value.get("requirements") or []) if isinstance(item, dict)]
    return bool(
        not value.get("ui")
        and reqs
        and all(
            any("Implementar el comportamiento de REQ-" in str(contract_entry) for contract_entry in (item.get("api_contracts") or []))
            for item in reqs
        )
    )


def merge_technical_contract_parts(
    global_doc: dict[str, Any] | None,
    req_by_id: dict[str, dict[str, Any]],
    ordered_ids: list[str],
    contract: ArchitectureContract,
    *,
    is_recovery: bool = False,
) -> dict[str, Any]:
    """Ensambla en Python el contrato técnico global con los lotes de requisitos validados."""
    base = dict(global_doc) if isinstance(global_doc, dict) else {}
    ordered_reqs = [req_by_id[req_id] for req_id in ordered_ids if req_id in req_by_id]
    for req_id, item in sorted(req_by_id.items()):
        if req_id not in ordered_ids:
            ordered_reqs.append(item)
    merged: dict[str, Any] = {
        "module": str(base.get("module") or contract.module_slug),
        "requirements": ordered_reqs,
        "cross_cutting": base.get("cross_cutting") if isinstance(base.get("cross_cutting"), list) else [],
    }
    if isinstance(base.get("ui"), dict):
        merged["ui"] = base["ui"]
    if isinstance(base.get("quality"), dict):
        merged["quality"] = base["quality"]
    merged["quality"] = normalize_quality(merged)
    if is_recovery or base.get("fallback"):
        merged["fallback"] = True
    return merged


def validate_technical_requirements_document(
    text: str, requirements_text: str, contract: ArchitectureContract
) -> tuple[dict[str, Any] | None, list[str]]:
    value = _extract_json(text)
    if value is None:
        return None, ["La respuesta no es un objeto JSON válido."]
    expected = requirement_ids_from_text(requirements_text)
    has_ui_flag = bool((value.get("quality") or {}).get("has_ui") or (value.get("ui") or {}).get("routes"))
    _by_id, issues = _validate_requirement_items(
        value.get("requirements"),
        expected,
        has_ui_flag=has_ui_flag,
    )
    if isinstance(value.get("requirements"), list) and value.get("requirements"):
        value["quality"] = normalize_quality(value)
    return value, issues


_E2E_ALLOWED_ACTIONS = frozenset({
    "goto", "fill", "click", "select", "check", "uncheck",
    "expect_text", "expect_visible", "expect_url", "expect_path", "wait", "api",
})

_E2E_ACTION_ALIASES = {
    "expect_route": "expect_path",
    "assert_url": "expect_url",
    "verify_url": "expect_url",
    "check_url": "expect_url",
    "assert_path": "expect_path",
    "verify_path": "expect_path",
    "assert_text": "expect_text",
    "verify_text": "expect_text",
    "assert_visible": "expect_visible",
    "verify_visible": "expect_visible",
    "navigate": "goto",
    "visit": "goto",
}


_RESERVED_E2E_EMAIL_RE = re.compile(
    r"([^\s\"'<>@]+)@([A-Za-z0-9.-]+)\.(?:test|invalid|local|localhost|arpa)\b",
    re.IGNORECASE,
)
_LITERAL_PARAM_PATH_RE = re.compile(r"/:[A-Za-z_]\w*(?:/|$)")
_SELECT_SELECTOR_RE = re.compile(r"^\s*select(?:\b|\[|#|\.)", re.IGNORECASE)


def _replace_reserved_email_in_value(value: Any) -> tuple[Any, bool]:
    if isinstance(value, str):
        replaced, replacements_count = _RESERVED_E2E_EMAIL_RE.subn(r"\1@example.com", value)
        return replaced, replacements_count > 0
    if isinstance(value, dict):
        changed = False
        sanitized_dict: dict[str, Any] = {}
        for dict_key, dict_value in value.items():
            updated_value, value_changed = _replace_reserved_email_in_value(dict_value)
            sanitized_dict[dict_key] = updated_value
            changed = changed or value_changed
        return sanitized_dict, changed
    if isinstance(value, list):
        changed = False
        sanitized_list: list[Any] = []
        for item in value:
            updated_value, value_changed = _replace_reserved_email_in_value(item)
            sanitized_list.append(updated_value)
            changed = changed or value_changed
        return sanitized_list, changed
    return value, False


def _step_has_reserved_email(step: dict[str, Any], *, autofix: bool = False) -> bool:
    found = False
    for key in ("value", "body", "text", "expected"):
        raw = step.get(key)
        if raw is None:
            continue
        if autofix:
            new_val, changed = _replace_reserved_email_in_value(raw)
            if changed:
                step[key] = new_val
                found = True
        else:
            haystack = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            if _RESERVED_E2E_EMAIL_RE.search(haystack):
                found = True
    return found


def _step_has_short_password(step: dict[str, Any]) -> bool:
    action = str(step.get("action") or "").strip().lower()
    if action == "fill":
        target = " ".join(
            str(step.get(field_name) or "") for field_name in ("selector", "testId", "name", "label")
        ).lower()
        step_value = step.get("value")
        if isinstance(step_value, str) and not step_value.startswith("${") and any(
            keyword in target for keyword in ("password", "contrasena", "contraseña", "clave")
        ):
            return 0 < len(step_value) < 8
    elif action == "api" and isinstance(step.get("body"), dict):
        for body_key, body_value in step["body"].items():
            if (
                any(keyword in str(body_key).lower() for keyword in ("password", "contrasena", "contraseña"))
                and isinstance(body_value, str)
                and not body_value.startswith("${")
                and 0 < len(body_value) < 8
            ):
                return True
    return False


def _is_mutating_e2e_step(step: dict[str, Any]) -> bool:
    action = str(step.get("action") or "").strip().lower()
    if action in {"fill", "click", "select", "check", "uncheck"}:
        return True
    if action == "api":
        method = str(step.get("method") or "GET").strip().upper()
        return method in {"POST", "PUT", "PATCH", "DELETE"}
    return False


def _is_auth_submit_click(step: dict[str, Any], in_auth_route: bool) -> bool:
    if str(step.get("action") or "").strip().lower() != "click":
        return False
    target = " ".join(
        str(step.get(field_name) or "") for field_name in ("selector", "testId", "name", "text", "label")
    ).lower()
    if in_auth_route and any(
        keyword in target
        for keyword in (
            "submit",
            "login",
            "ingres",
            "iniciar",
            "entrar",
            "acced",
            "setup",
            "continuar",
            "guardar",
            "registrar",
            "boton",
            "button",
        )
    ):
        return True
    return "login-submit" in target or "setup-submit" in target


_CAPTURE_GENERIC_PLACEHOLDER_KEYS = frozenset({"idVar", "varName", "var"})
_SIMPLE_VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TEMPLATE_REF_RE = re.compile(r"\$\{([A-Za-z0-9_.-]+)\}")


def _flatten_nested_selector(step: dict[str, Any]) -> None:
    nested = step.get("selector")
    while isinstance(nested, dict):
        step.pop("selector", None)
        for key in ("testId", "label", "role", "name", "text"):
            if nested.get(key) and key not in step:
                step[key] = nested[key]
        if isinstance(nested.get("css"), str) and nested["css"].strip():
            step["selector"] = nested["css"].strip()
            break
        inner = nested.get("selector")
        if isinstance(inner, str) and inner.strip():
            step["selector"] = inner.strip()
            break
        nested = inner if isinstance(inner, dict) else None


def _normalize_capture_mapping(capture: dict[str, Any], referenced_vars: set[str]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in capture.items():
        if isinstance(raw_key, str) and isinstance(raw_value, str):
            if raw_key in _CAPTURE_GENERIC_PLACEHOLDER_KEYS and _SIMPLE_VAR_NAME_RE.match(raw_value):
                normalized[raw_value] = "id"
                continue
            if (
                raw_key not in referenced_vars
                and raw_value in referenced_vars
                and _SIMPLE_VAR_NAME_RE.match(raw_value)
            ):
                normalized[raw_value] = raw_key
                continue
        normalized[raw_key] = raw_value
    return normalized


def _normalize_e2e_step(step: dict[str, Any], referenced_vars: set[str]) -> None:
    _flatten_nested_selector(step)
    if "expect_status" in step and "expected_status" not in step and "expectedStatus" not in step:
        step["expected_status"] = step.pop("expect_status")
    capture = step.get("capture")
    if isinstance(capture, dict) and capture:
        step["capture"] = _normalize_capture_mapping(capture, referenced_vars)


def sanitize_e2e_ui_flows(
    value: dict[str, Any] | None,
    *,
    incremental_context: str = "",
    autofix_emails: bool = False,
) -> list[str]:
    """Normaliza alias comunes en `ui.flows` y detecta incoherencias de arranque desde BD vacía."""
    if not isinstance(value, dict):
        return []
    ui = value.get("ui")
    if not isinstance(ui, dict):
        return []
    flows = ui.get("flows")
    if not isinstance(flows, list) or not flows:
        return []

    referenced_vars = set(
        _TEMPLATE_REF_RE.findall(json.dumps(flows, ensure_ascii=False))
    )
    issues: list[str] = []
    project_has_setup = "/setup" in (incremental_context or "").lower() or any(
        str(r).startswith("/setup") for r in (ui.get("routes") or [])
    )
    saw_setup = False

    for flow in flows:
        if not isinstance(flow, dict):
            continue
        flow_id = str(flow.get("id") or "(sin id)")
        steps = flow.get("steps")
        if not isinstance(steps, list) or not steps:
            continue
        has_visible_check = False
        has_mutation_step = False
        in_auth_route = False
        pending_auth_submit = False
        for step in steps:
            if not isinstance(step, dict):
                continue
            _normalize_e2e_step(step, referenced_vars)
            raw_action = str(step.get("action") or "").strip().lower()
            mapped = _E2E_ACTION_ALIASES.get(raw_action, raw_action)
            if mapped == "fill" and _SELECT_SELECTOR_RE.match(str(step.get("selector") or "")):
                mapped = "select"
            if mapped != step.get("action"):
                step["action"] = mapped
            if mapped in {"expect_visible", "expect_text"}:
                has_visible_check = True
            elif mapped not in _E2E_ALLOWED_ACTIONS:
                issues.append(f"E2E '{flow_id}' usa acción no soportada '{raw_action}'.")
            if _is_mutating_e2e_step(step):
                has_mutation_step = True
            if _step_has_reserved_email(step, autofix=autofix_emails) and not autofix_emails:
                issues.append(
                    f"E2E '{flow_id}' usa correo con dominio reservado rechazado por EmailStr; "
                    "usa '@example.com' o '@empresa.com'."
                )
            if _step_has_short_password(step):
                issues.append(
                    f"E2E '{flow_id}' usa una contraseña de menos de 8 caracteres; usa al menos 8 caracteres."
                )
            raw_path = str(step.get("path") or step.get("url") or "").strip()
            path_val = raw_path.lower()
            if mapped == "goto":
                if _LITERAL_PARAM_PATH_RE.search(raw_path):
                    issues.append(
                        f"E2E '{flow_id}' navega a una ruta con placeholder literal '{raw_path}'; "
                        "usa una ruta concreta o una variable capturada (${id})."
                    )
                if pending_auth_submit:
                    issues.append(
                        f"E2E '{flow_id}' navega con 'goto' justo tras 'click' de autenticación/setup sin esperar "
                        "con 'expect_url' o 'expect_text'; añade 'expect_url' antes de navegar."
                    )
                    pending_auth_submit = False
                in_auth_route = path_val.startswith("/login") or path_val.startswith("/setup")
            elif mapped in {"expect_url", "expect_path", "expect_text", "expect_visible", "wait"}:
                pending_auth_submit = False
            elif _is_auth_submit_click(step, in_auth_route):
                pending_auth_submit = True
            if "/setup" in path_val:
                saw_setup = True
            elif project_has_setup and not saw_setup and path_val.startswith("/login"):
                issues.append(
                    f"E2E '{flow_id}' entra a /login antes de ejecutar /setup sobre BD vacía; "
                    "añade primero un paso 'api' POST /setup (o flujo de setup) antes de /login."
                )
        if not has_visible_check:
            issues.append(
                f"E2E '{flow_id}' debe incluir al menos un paso 'expect_visible' o 'expect_text'."
            )
        if not has_mutation_step and not flow.get("read_only"):
            issues.append(
                f"E2E '{flow_id}' no realiza mutaciones y no declara '\"read_only\": true'."
            )
    return list(dict.fromkeys(issues))


def render_markdown(value: dict[str, Any]) -> str:
    lines = [f"# Contrato técnico: {value.get('module', 'módulo')}", ""]
    for item in value.get("requirements", []):
        if not isinstance(item, dict):
            continue
        lines.append(f"## {item.get('id', 'REQ-?')}: {item.get('business_goal', '')}")
        for key, label in (
            ("acceptance_criteria", "Criterios de aceptación (obligatorios)"),
            ("ui_obligations", "Cobertura UI obligatoria"),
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
        security = quality.get("security") if isinstance(quality.get("security"), dict) else {}
        if security:
            lines.append(
                f"- Seguridad backend: {'sí' if security.get('enabled') else 'no'} "
                f"(autoridad: {security.get('authority', 'backend')})"
            )
        if e2e:
            flows = ", ".join(str(flow) for flow in (e2e.get("flows") or [])) or "sin flujos"
            lines.append(f"- E2E: {'sí' if e2e.get('required') else 'no'} ({flows})")
        lines.append("")
    ui = value.get("ui")
    if isinstance(ui, dict):
        routes = [str(route) for route in (ui.get("routes") or []) if route]
        flows = [flow_entry for flow_entry in (ui.get("flows") or []) if isinstance(flow_entry, dict)]
        if routes or flows:
            lines.append("## Interfaz y flujos E2E")
            if routes:
                lines.append(f"- Rutas UI: {', '.join(routes)}")
            for flow in flows:
                flow_id = flow.get("id") or "flujo"
                requirement_id = flow.get("requirement_id") or ""
                readonly_tag = " [read_only]" if flow.get("read_only") else ""
                req_tag = f" ({requirement_id})" if requirement_id else ""
                lines.append(f"- Flujo `{flow_id}`{req_tag}{readonly_tag}:")
                for step in flow.get("steps") or []:
                    if not isinstance(step, dict):
                        continue
                    action = step.get("action") or "step"
                    parts = [
                        f"{step_field}={json.dumps(step[step_field], ensure_ascii=False) if isinstance(step[step_field], (dict, list)) else step[step_field]}"
                        for step_field in (
                            "path", "selector", "testId", "role", "label", "name",
                            "value", "text", "expected", "method", "body", "headers",
                            "timeout", "ms",
                        )
                        if step.get(step_field) not in (None, "")
                    ]
                    detail = f" ({', '.join(parts)})" if parts else ""
                    lines.append(f"  - {action}{detail}")
            lines.append("")
    cross = value.get("cross_cutting") or []
    if cross:
        lines.append("## Reglas transversales")
        lines.extend(f"- {entry}" for entry in cross)
    return "\n".join(lines).strip() + "\n"


def build_recovery_contract(requirements_text: str, contract: ArchitectureContract) -> dict[str, Any]:
    """Contrato mínimo determinista: permite continuar si el modelo no responde."""
    chunks = re.split(
        r"(?mi)^###\s+(?:Requisito|Requirement)\s+(\d+)[^\n]*\n",
        requirements_text or "",
    )
    requirements: list[dict[str, Any]] = []
    if len(chunks) >= 3:
        for index in range(1, len(chunks), 2):
            number = int(chunks[index])
            body = chunks[index + 1].strip() if index + 1 < len(chunks) else ""
            ac_lines = [
                re.sub(r"^\s*\d+\.\s+", "", ac_line).strip()
                for ac_line in body.splitlines()
                if re.match(r"^\s*\d+\.\s+\S+", ac_line)
            ]
            req_tests = [
                f"test_req_{number:02d}_ac{test_idx}_{'positivo' if test_idx == 1 else 'caso'}"
                for test_idx in range(1, max(2, len(ac_lines)) + 1)
            ]
            requirements.append(
                {
                    "id": f"REQ-{number:02d}",
                    "business_goal": body.splitlines()[0][:300] if body else "Requisito de negocio",
                    "acceptance_criteria": ac_lines,
                    "ui_obligations": [f"Vista e interacción en React para REQ-{number:02d}"],
                    "api_contracts": [f"Implementar el comportamiento de REQ-{number:02d} en {contract.api_prefix}"],
                    "data_rules": [],
                    "security_rules": [],
                    "state_transitions": [],
                    "error_cases": [],
                    "required_tests": req_tests,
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
                "required_tests": ["test_req_01_positivo", "test_req_01_negativo"],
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
