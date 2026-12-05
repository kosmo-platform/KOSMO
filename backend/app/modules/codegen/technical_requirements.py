"""Contrato técnico oculto que traduce requisitos de negocio a reglas de ingeniería.

El ciudadano ve requisitos funcionales en lenguaje claro (historia de usuario + Funcionalidades).
Este documento interno traduce esos requisitos a contratos API, invariantes, casos límite y
pruebas obligatorias. Nunca se expone en la UI.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.codegen.contracts import ArchitectureContract
from app.modules.codegen.db_profiles import get_db_target
from app.modules.codegen.tasks_contract import requirement_ids_from_text

DOC_KEY = "technical_requirements"
_E2E_RULES_BLOCK = (
    "- Los flujos E2E deben tener datos completos, emails con dominio estándar (`@example.com` o `@empresa.com`, NUNCA `.test`/`.invalid`/`.local`), "
    "contraseñas de al menos 8 caracteres, `action: \"select\"` (NUNCA `fill`) para `<select>`, rutas concretas sin placeholders literales (`:id`), "
    "selectores CSS estables (`#id`, `[data-testid=...]`, `[name=...]`) o propiedades explícitas `{\"testId\": \"...\"}` / `{\"label\": \"...\"}` "
    "y ser ESTRICTAMENTE COHERENTES EN SECUENCIA: todos los flujos comparten sesión secuencialmente "
    "(si un flujo cambia de usuario respecto al anterior, cierra sesión con un paso `api` `POST /auth/logout` o botón salir antes de ir a `/login`), "
    "todo código o entidad usada por un flujo posterior (p. ej. ubicaciones/artículos origen y destino) DEBE haberse creado antes en el mismo manifiesto, "
    "y ningún flujo puede mutar o eliminar un registro que otro flujo posterior necesite intacto.\n"
    "- ENTORNO E2E DESDE CERO (CRÍTICO EN MÚLTIPLES MÓDULOS): el E2E real SIEMPRE resetea la BD tras migraciones (`alembic upgrade head`). "
    "Si la app ya implementa `/setup` inicial o autenticación de módulos previos, el primer flujo E2E debe completar `/setup` (vía UI o paso `api`) "
    "y/o crear/iniciar sesión con ese usuario real ANTES de visitar `/login` o rutas protegidas; y después de cualquier `click` de envío en `/login` o `/setup`, "
    "DEBE ir un paso `expect_visible` (del shell autenticado) o `expect_url` coincidente con la redirección real de ese rol ANTES del siguiente `goto`. "
    "PROHIBIDO inventar credenciales mágicas o IDs estáticos (`/articulos/1`, `/ordenes/:id`) que no hayan sido creados antes en el manifiesto "
    "(usa `\"capture\": {\"idVar\": \"id\"}` en pasos `api` y `${idVar}` en pasos posteriores).\n"
    "- En `ui.flows`, usa EXCLUSIVAMENTE acciones soportadas: `goto`, `fill`, `click`, `select`, `check`, `uncheck`, `expect_text`, `expect_visible`, "
    "`expect_url`, `expect_path`, `wait`, `api` (y todo flujo debe incluir al menos un `expect_visible` o `expect_text`).\n"
    "- Un flujo de solo lectura debe declarar `\"read_only\": true`. Los demás deben producir al menos una mutación real (POST/PATCH/PUT/DELETE) contra la API.\n"
)

_SYSTEM_PROMPT_TEMPLATE = """Eres un arquitecto de software senior. Traduce requisitos de negocio y funcionalidades visibles a un CONTRATO TÉCNICO OCULTO, preciso y ejecutable para OpenCode.

Devuelve ÚNICAMENTE un objeto JSON válido, sin markdown, sin explicaciones y sin bloques de código.

Formato obligatorio:
{
  "module": "slug del módulo",
  "requirements": [
    {
      "id": "REQ-01",
      "business_goal": "objetivo de negocio en una frase",
      "acceptance_criteria": ["criterio AC-1 literal o rama desglosada"],
      "ui_obligations": ["Vista (/ruta): formulario/tabla/botón que consume POST /ruta"],
      "api_contracts": ["método ruta -> comportamiento y códigos"],
      "data_rules": ["tabla/campo, nulabilidad, unicidad, defaults"],
      "security_rules": ["autenticación/autorización/validación requerida"],
      "state_transitions": ["estado anterior -> evento -> estado nuevo"],
      "error_cases": [{"case": "condición", "expected": "respuesta esperada"}],
      "required_tests": ["test_req_01_ac1_positivo", "test_req_01_ac2_negativo", "test_ui_req_01_flujo"]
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
    "security": {
      "authority": "backend",
      "session": "signed_token_or_server_session",
      "forbid_client_authorization": true
    },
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
- Incluye en `acceptance_criteria` TODOS los criterios de aceptación reales del requisito. Si un criterio menciona múltiples sujetos o condiciones ("si la cuenta de origen o de destino está inactiva", "si está suspendida o desactivada"), desdóblalo en criterios separados explícitos (uno por cada sujeto/estado).
- Si dos requisitos o incisos describen una transición inmediata tras crear/registrar un recurso (p. ej. estado inicial y activación), define una máquina de estados única y coherente en el contrato, y mantén simétricas las invariantes de completitud y unicidad entre creación (`POST`) y edición parcial (`PATCH`/`PUT`).
- Si `quality.has_ui` es true, declara en `ui_obligations` qué vista, tabla, formulario o botón de React debe implementar ese requisito y qué endpoints de `api_contracts` consume (incluidos endpoints de lote `/sync`, cambio de rol, selector/token `/auth/token`, perfil y consulta). Usa `["backend_only"]` únicamente si el requisito no tiene interacción de usuario.
- Cada criterio de `acceptance_criteria` y cada error crítico de `error_cases` debe tener su test ejecutable correspondiente en `required_tests` con nombre `test_...` (ya NO basta con 2 tests genéricos si hay 4 o 6 criterios). Además, si el requisito tiene `ui_obligations` reales (no `backend_only`), incluye al menos un test frontend (`test_ui_req_XX_...`).
- CONCISIÓN CRÍTICA (límite de salida por llamada): escribe frases telegráficas (máximo 12 palabras por ítem) en `acceptance_criteria`, `ui_obligations`, `api_contracts`, `data_rules`, `security_rules` y `state_transitions`. En `ui.flows`, define entre 2 y 4 flujos E2E representativos y compactos (sin repetir pasos de alta en todos los flujos) para que el JSON cierre completo sin truncarse.
- Test positivo: ejecuta la operación principal contra el endpoint/servicio real con datos válidos y aserta resultado HTTP, cuerpo/estado persistido y efecto observable. No basta `assert response.status_code == 200`.
- Test negativo / borde: cubre cada error o rama condicional (`401`, `403`, `404`, `409`, `422`, `423`, ambos extremos de una relación activos/inactivos, protección de cuentas privilegiadas ante cambios de rol o cualquier estado no operativo) asertando el código y la NO mutación persistente. No generes tests que esperen `404` cuando un usuario sin permisos consulta el ID de un tercero (debe responder `403` antes de consultar existencia).
- No generes tests vacíos ni redundantes de framework (`405`, tipos triviales); cada test en `required_tests` debe cubrir un criterio o invariante concreta (aislamiento por rol, idempotencia, concurrencia, auditoría, lote sin abortar por fallo individual).
- Cada test debe ser independiente y determinista; usa fixtures compartidos, `@example.com` o `@empresa.com` para emails de prueba (NUNCA `.test`, `.invalid`, `.local` ni `.localhost` porque `EmailStr` los rechaza con 422) y `tmp_path`/`tempfile` para archivos. No dependas del orden de ejecución.
- Declara explícitamente casos límite: null, vacío, duplicado, no autorizado, no encontrado, transición inválida.
- Cada test obligatorio debe contener assertions significativas; los tests vacíos, con solo `pass` o con solo un status son inválidos.
{db_rules}- No diseñes migraciones manuales: KOSMO ejecuta `alembic revision --autogenerate` después del agente y valida con `alembic check`.
- Usa el contrato de arquitectura recibido. No inventes rutas de compatibilidad.
- No incluyas secretos, tokens, contraseñas reales ni datos personales.
- El contrato debe ser compatible con los requisitos de negocio; si hay conflicto, prevalece el requisito de negocio.
- `quality` debe ser coherente con las capacidades reales: no marques UI/E2E si el módulo no tiene interfaz; si hay UI, define flujos E2E completos que cubran setup/login/CRUD/errores relevantes. Incluye nombres de tests de componentes en `quality.frontend_component_tests` cuando aplique.
- Los flujos E2E deben tener datos completos, emails con dominio estándar (`@example.com` o `@empresa.com`, NUNCA `.test`/`.invalid`/`.local`), selectores CSS estables (`#id`, `[data-testid=...]`, `[name=...]`) o propiedades `{"testId": "..."}` / `{"label": "..."}` y ser ESTRICTAMENTE COHERENTES EN SECUENCIA: todos los flujos comparten sesión secuencialmente (si un flujo cambia de usuario respecto al anterior, cierra sesión con un paso `api` `POST /auth/logout` o botón salir antes de ir a `/login`), todo código o entidad usada por un flujo posterior (p. ej. entidades de origen/destino) DEBE haberse creado antes en el mismo manifiesto, y ningún flujo puede mutar o eliminar un registro que otro flujo posterior necesite intacto. Incluye TODOS los campos obligatorios en formularios. No dependas de mocks de la API propia ni uses UUIDs estáticos en paths: navega desde listados o usa IDs creados por el propio flujo.
- Cada página, listado, formulario, estado vacío y mensaje de éxito debe exponer un `data-testid` estable; si un flujo espera un listado (`*-list`), el contenedor debe existir también cuando la lista esté vacía. En `ui.flows`, usa EXCLUSIVAMENTE acciones soportadas: `goto`, `fill`, `click`, `select`, `check`, `uncheck`, `expect_text`, `expect_visible`, `expect_url`, `expect_path`, `wait`, `api` (y todo flujo debe incluir al menos un `expect_visible` o `expect_text`). Un flujo debe crear sus propios datos y no asumir registros semilla mágicos salvo los que él mismo cree por UI o `api`.
- ENTORNO E2E DESDE CERO (CRÍTICO EN MÚLTIPLES MÓDULOS): el E2E real SIEMPRE resetea la BD tras migraciones (`alembic upgrade head`). Si la app ya implementa `/setup` inicial o autenticación de módulos previos, el primer flujo E2E debe completar `/setup` (vía UI o paso `api`) y/o crear/iniciar sesión con ese usuario real ANTES de visitar `/login` o rutas protegidas; y después de cualquier `click` de envío en `/login` o `/setup`, DEBE ir un paso `expect_visible` (del shell autenticado) o `expect_url` que respete la redirección real de ese rol ANTES del siguiente `goto` (para no cancelar la petición de sesión en vuelo ni asumir una ruta de inicio ajena al rol). PROHIBIDO inventar credenciales mágicas (`usuario@empresa.com`) o IDs estáticos (`/articulos/1`, `/items/2`) que no hayan sido creados antes en ese mismo manifiesto (puedes usar `"capture": {"idVar": "id"}` en pasos `api` y `${idVar}` en pasos posteriores).
- Cada flujo E2E debe preparar el estado real que necesita: para relaciones entre pares crea ambos registros reales; para validaciones de unicidad o limpieza crea registros duplicados o incompletos; para flujos por rol usa credenciales/sesión de ese rol. Prohibido usar placeholders, listas vacías o estados "sin datos" para simular un éxito. Usa pasos `api` solo como precondición/seed; la operación bajo prueba debe ejecutarse por la UI.
- Nunca conviertas en éxito un 409/403/422 esperado para que pase un flujo. Un duplicado debe mostrarse como error y cubrirse con un test negativo. Un flujo E2E debe verificar un efecto persistido o una respuesta real, no solo un mensaje de éxito.
- Un flujo de solo lectura debe declarar `"read_only": true`. Los demás deben producir al menos una mutación real (POST/PATCH/PUT/DELETE) contra la API; un mensaje de éxito sin llamada mutadora es un falso positivo.
- No inventes recursos ni endpoints (por ejemplo gestión de usuarios/roles) solo para preparar un E2E. Usa roles y datos que ya pertenezcan a la spec; si no existen, usa el administrador o elimina ese flujo. Si el módulo tiene únicamente roles sin contraseña ("Sin credenciales") y expones `/auth/dev-session` para E2E, protégelo SIEMPRE con `ALLOW_DEV_SESSION=1` / entorno no-productivo (`ENVIRONMENT != "production"`) y nunca siembres datos demo ficticios en producción; si existe login real con contraseña (`POST /auth/login`), PROHIBIDO usar `/auth/dev-session` como fallback automático en el frontend. La paridad API-Frontend exige que todo recurso nuevo tenga UI real.
- Identidad y operaciones destructivas: usa exclusivamente las claves de identidad declaradas (email, teléfono, ISBN, etc.). Prohibido inventar claves aproximadas como el primer nombre. Toda consolidación, borrado o purga debe validar que los IDs pertenecen al grupo detectado y conservar vínculos/invariantes; incluye tests de falsos positivos y de IDs ajenos.
- Autenticación adaptativa: si `quality.has_auth` es false, no agregues login, roles, sesiones ni contraseñas artificiales. Un CRUD de biblioteca, catálogo o tareas puede ser público o usar otro mecanismo indicado por la spec.
- Servicios externos/IA: si la spec usa APIs de terceros o modelos de IA, las API keys viven solo en el backend (variables de entorno), nunca en el frontend, logs, fixtures reales ni respuestas HTTP. Añade timeout, manejo de errores y tests con dobles/fakes; no inventes integraciones que la spec no pida.
- Cita los valores de `data-testid` que contengan espacios, `@` u otros caracteres especiales al usarlos en selectores; prefiere IDs estables sin emails. El login debe esperar a persistir el token antes de navegar.
- Si `quality.has_auth` es true, la autorización debe vivir en el backend: contraseña hasheada, token firmado o sesión server-side, y validación de sesión/rol en cada request (autorizando `401`/`403` antes de consultar si un recurso de otro usuario existe con `404`). Prohibido confiar en `X-Actor-Rol`, `X-Actor-Id`, localStorage o un selector de rol de la UI para autorizar. Incluye tests de acceso sin credenciales (401), rol o alcance insuficiente (403) e intento de elevación mediante cabeceras/localStorage. Si `has_auth` es false, no agregues autenticación artificial.
- Si el alcance solo cubre el setup inicial de una app single-admin sin usuarios secundarios ni login, emite el token/sesión al crear el administrador. PERO si el módulo gestiona múltiples cuentas, roles o requiere volver a ingresar tras la configuración inicial, está PROHIBIDO declarar `"Sin secretos ni contraseñas"` en el contrato: exige SIEMPRE contraseña obligatoria en setup, soporte de contraseña inicial o endpoint/UI de activación al crear/importar usuarios (para que TODOS los roles puedan autenticarse), `POST /auth/login`, `POST /auth/logout`, vista `/login` con redirección según rol y pruebas de login válido/inválido (`401`) y multi-rol sin depender de `/auth/dev-session`.
- Si hay contraseñas, exige mínimo 8 caracteres en backend y frontend, y prueba que una contraseña débil devuelve 422. No guardes tokens en localStorage si la spec exige sesión segura; prefiere memoria/sessionStorage y cookie httpOnly cuando aplique.
- Si usas EmailStr, garantiza que `email-validator` esté instalado en el `.venv` generado. No elimines validación de email ni agregues fallbacks caseros de JWT/hash.
- No modifiques `pyproject.toml` ni `uv.lock` para sortear fallos de caché/red, no guardes wheels en `vendor/`, no uses `no-index` y no elimines `ruff`, `pytest` o `httpx` del grupo dev. El verificador usa el `.venv` ya creado; los hacks de dependencias ocultan el problema y degradan el proyecto.
- IDIOMA DEL CONTRATO Y UI: conserva estrictamente el idioma del documento de requisitos recibido para `business_goal`, mensajes literales de error, etiquetas UI y criterios de aceptación (no traduzcas ni mezcles español/inglés si el requisito está en otro idioma).
"""


def get_technical_requirements_system_prompt(db_engine: str | None = None) -> str:
    return _SYSTEM_PROMPT_TEMPLATE.replace("{db_rules}", get_db_target(db_engine).technical_requirements_db_rules)


SYSTEM_PROMPT = get_technical_requirements_system_prompt()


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
    for idx, match in enumerate(matches):
        req_id = f"REQ-{int(match.group(1)):02d}"
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        section_text = text[match.start() : end].strip()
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
    return [sections[i : i + size] for i in range(0, len(sections), size)]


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
        f"=== REQUISITOS FUNCIONALES VISIBLES ===\n{requirements_text}\n\n"
        "Genera el contrato técnico completo. No omitas ningún REQ-XX."
    )
    return [SystemMessage(content=get_technical_requirements_system_prompt()), HumanMessage(content=human)]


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
) -> list[BaseMessage]:
    """Prompt compacto que genera solo metadatos globales (`quality`, `ui`, `cross_cutting`)."""
    system = (
        "Eres un arquitecto de software senior. Devuelve ÚNICAMENTE un JSON válido (sin markdown ni ```), "
        "solo con la estructura global del contrato técnico (SIN el arreglo 'requirements'):\n"
        "{\n"
        '  "module": "slug del módulo",\n'
        '  "cross_cutting": ["reglas globales de seguridad/auditoría/persistencia <=12 palabras"],\n'
        '  "quality": {"has_ui": true, "has_api": true, "has_database": true, "has_auth": true, "has_audit": true, '
        '"strict_typescript": true, "frontend_component_tests": true, "backend_integration_tests": true, '
        '"security": {"authority": "backend", "session": "signed_token_or_server_session", "forbid_client_authorization": true}, '
        '"e2e": {"required": true, "flows": ["flujo-1"]}},\n'
        '  "ui": {"routes": ["/"], "api_mocks": [], "flows": [{"id": "flujo-1", "requirement_id": "REQ-01", "steps": [{"action": "goto", "path": "/"}]}]}\n'
        "}\n"
        "Reglas: define entre 2 y 4 flujos E2E compactos cubriendo login/CRUD/errores principales sin datos falsos; "
        "si la spec no tiene UI, usa has_ui=false y ui.routes=[].\n"
        + _E2E_RULES_BLOCK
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
        f"=== REQUISITOS FUNCIONALES VISIBLES ===\n{requirements_text}\n\n"
        "Devuelve SOLO el objeto JSON global (`module`, `cross_cutting`, `quality`, `ui`), SIN `requirements`."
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
) -> list[BaseMessage]:
    """Prompt acotado para generar el contrato técnico de un lote pequeño de requisitos."""
    target_ids = [req_id for req_id, _ in batch_sections]
    batch_text = "\n\n".join(sec for _, sec in batch_sections)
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
        "Este módulo TIENE UI (`has_ui=true`): cada requisito con endpoints/interacción debe declarar `ui_obligations` reales (o `['backend_only']` si no tiene UI)."
        if has_ui
        else "Este módulo NO tiene UI (`has_ui=false`): usa `ui_obligations: ['backend_only']`."
    )
    human = (
        f"{shared}"
        f"=== REQUISITOS DEL LOTE ACTUAL ({', '.join(target_ids)}) ===\n{batch_text}\n\n"
        f"{ui_note}\n"
        f"Genera ÚNICAMENTE este JSON (NO devuelvas 'ui' ni 'quality', solo 'module' y 'requirements' con exactamente {', '.join(target_ids)}):\n"
        '{"module": "' + contract.module_slug + '", "requirements": [...]}'
    )
    return [SystemMessage(content=get_technical_requirements_system_prompt()), HumanMessage(content=human)]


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
            clean_criteria = [str(c).strip() for c in criteria if str(c).strip()]
            if clean_criteria and len(test_names) < max(2, len(clean_criteria)):
                issues.append(
                    f"{req_id}: declara {len(clean_criteria)} criterios en 'acceptance_criteria' "
                    f"pero solo {len(test_names)} tests en 'required_tests'; agrega un test por cada criterio/rama."
                )
            ui_obs = normalized_item.get("ui_obligations")
            if (
                has_ui_flag
                and normalized_item.get("api_contracts")
                and (not isinstance(ui_obs, list) or not [x for x in ui_obs if str(x).strip()])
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


def is_fallback_contract(value: dict[str, Any] | None) -> bool:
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
            any("Implementar el comportamiento de REQ-" in str(c) for c in (item.get("api_contracts") or []))
            for item in reqs
        )
    )


def merge_technical_contract_parts(
    global_doc: dict[str, Any] | None,
    req_by_id: dict[str, dict[str, Any]],
    ordered_ids: list[str],
    contract: ArchitectureContract,
    *,
    fallback: bool = False,
) -> dict[str, Any]:
    """Ensambla en Python el contrato técnico global con los lotes de requisitos validados."""
    base = dict(global_doc) if isinstance(global_doc, dict) else {}
    ordered_reqs = [req_by_id[rid] for rid in ordered_ids if rid in req_by_id]
    for rid, item in sorted(req_by_id.items()):
        if rid not in ordered_ids:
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
    if fallback or base.get("fallback"):
        merged["fallback"] = True
    return merged


def validate(text: str, requirements_text: str, contract: ArchitectureContract) -> tuple[dict[str, Any] | None, list[str]]:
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


def _replace_reserved_email_obj(obj: Any) -> tuple[Any, bool]:
    if isinstance(obj, str):
        replaced, n = _RESERVED_E2E_EMAIL_RE.subn(r"\1@example.com", obj)
        return replaced, n > 0
    if isinstance(obj, dict):
        changed = False
        out: dict[str, Any] = {}
        for k, v in obj.items():
            nv, c = _replace_reserved_email_obj(v)
            out[k] = nv
            changed = changed or c
        return out, changed
    if isinstance(obj, list):
        changed = False
        out_list: list[Any] = []
        for item in obj:
            nv, c = _replace_reserved_email_obj(item)
            out_list.append(nv)
            changed = changed or c
        return out_list, changed
    return obj, False


def _step_has_reserved_email(step: dict[str, Any], *, autofix: bool = False) -> bool:
    found = False
    for key in ("value", "body", "text", "expected"):
        raw = step.get(key)
        if raw is None:
            continue
        if autofix:
            new_val, changed = _replace_reserved_email_obj(raw)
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
            str(step.get(k) or "") for k in ("selector", "testId", "name", "label")
        ).lower()
        val = step.get("value")
        if isinstance(val, str) and not val.startswith("${") and any(
            kw in target for kw in ("password", "contrasena", "contraseña", "clave")
        ):
            return 0 < len(val) < 8
    elif action == "api" and isinstance(step.get("body"), dict):
        for k, v in step["body"].items():
            if (
                any(kw in str(k).lower() for kw in ("password", "contrasena", "contraseña"))
                and isinstance(v, str)
                and not v.startswith("${")
                and 0 < len(v) < 8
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
        str(step.get(k) or "") for k in ("selector", "testId", "name", "text", "label")
    ).lower()
    if in_auth_route and any(
        kw in target
        for kw in (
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
        routes = [str(r) for r in (ui.get("routes") or []) if r]
        flows = [f for f in (ui.get("flows") or []) if isinstance(f, dict)]
        if routes or flows:
            lines.append("## Interfaz y flujos E2E")
            if routes:
                lines.append(f"- Rutas UI: {', '.join(routes)}")
            for flow in flows:
                flow_id = flow.get("id") or "flujo"
                req = flow.get("requirement_id") or ""
                readonly_tag = " [read_only]" if flow.get("read_only") else ""
                req_tag = f" ({req})" if req else ""
                lines.append(f"- Flujo `{flow_id}`{req_tag}{readonly_tag}:")
                for step in flow.get("steps") or []:
                    if not isinstance(step, dict):
                        continue
                    action = step.get("action") or "step"
                    parts = [
                        f"{k}={json.dumps(step[k], ensure_ascii=False) if isinstance(step[k], (dict, list)) else step[k]}"
                        for k in (
                            "path", "selector", "testId", "role", "label", "name",
                            "value", "text", "expected", "method", "body", "headers",
                            "timeout", "ms",
                        )
                        if step.get(k) not in (None, "")
                    ]
                    detail = f" ({', '.join(parts)})" if parts else ""
                    lines.append(f"  - {action}{detail}")
            lines.append("")
    cross = value.get("cross_cutting") or []
    if cross:
        lines.append("## Reglas transversales")
        lines.extend(f"- {entry}" for entry in cross)
    return "\n".join(lines).strip() + "\n"


def fallback(requirements_text: str, contract: ArchitectureContract) -> dict[str, Any]:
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
                re.sub(r"^\s*\d+\.\s+", "", ln).strip()
                for ln in body.splitlines()
                if re.match(r"^\s*\d+\.\s+\S+", ln)
            ]
            req_tests = [
                f"test_req_{number:02d}_ac{idx}_{'positivo' if idx == 1 else 'caso'}"
                for idx in range(1, max(2, len(ac_lines)) + 1)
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
