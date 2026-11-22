from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.system_prompts import TASKS_CREATOR_SYSTEM


def _extract_spec_property(spec_info: Any, property_name: str, fallback_value: str = "") -> str:
    if isinstance(spec_info, dict):
        return str(spec_info.get(property_name) or fallback_value)
    return str(getattr(spec_info, property_name, None) or fallback_value)


def _are_design_artifacts_swapped(design_files: str, design_classes: str) -> bool:
    return "{" in (design_files or "") and "src/" in (design_classes or "")


def _format_design_context(design_files: str, design_classes: str) -> str:
    if not (design_files or design_classes):
        return ""
    return (
        "=== ESPECIFICACIÓN TÉCNICA Y ARQUITECTURA ===\n"
        f"```text\n{design_files}\n```\n"
        f"```markdown\n{design_classes}\n```\n\n"
    )


def build_tasks_prompt_messages(
    spec_info: Any,
    overview_text: str,
    requirements_text: str,
    design_files: str = "",
    design_classes: str = "",
    steering_text: str | None = None,
    custom_template: str | None = None,
    architecture_contract: str = "",
    incremental_context: str = "",
    technical_requirements: str = "",
    validation_errors: list[str] | None = None,
) -> list[BaseMessage]:
    spec_name = _extract_spec_property(spec_info, "name", "Módulo Actual")
    spec_description = _extract_spec_property(spec_info, "description", "")
    spec_dependencies = _extract_spec_property(spec_info, "dependencies", "Ninguna")

    if _are_design_artifacts_swapped(design_files, design_classes):
        design_files, design_classes = design_classes, design_files

    design_section = _format_design_context(design_files, design_classes)
    validation_section = ""
    if validation_errors:
        validation_section = (
            "=== ERRORES DEL PLAN ANTERIOR A CORREGIR ===\n"
            + "\n".join(f"- {error}" for error in validation_errors)
            + "\n\n"
        )
    system_content = (
        f"{TASKS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template}"
        if custom_template
        else TASKS_CREATOR_SYSTEM
    )
    human_content = (
        f"Información del módulo funcional a planificar:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Propósito: {spec_description}\n"
        f"- Módulos Precedentes / Dependencias: {spec_dependencies}\n\n"
        f"=== VISIÓN Y ALCANCE (OVERVIEW) ===\n"
        f"```markdown\n{overview_text or 'Sin overview especificado.'}\n```\n\n"
        f"=== REQUISITOS DEL MÓDULO (FORMATO EARS) ===\n"
        f"```markdown\n{requirements_text or 'Sin requisitos especificados.'}\n```\n\n"
        f"{design_section}"
        f"=== CONVENCIONES TECNOLÓGICAS (STEERING) ===\n"
        f"```markdown\n{steering_text or ''}\n```\n\n"
        f"{architecture_contract}\n"
        f"{incremental_context}\n"
        f"=== CONTRATO TÉCNICO OCULTO (OBLIGATORIO) ===\n"
        f"```json\n{technical_requirements or 'No disponible.'}\n```\n\n"
        f"{validation_section}"
        f"INSTRUCCIONES DIRECTIVAS:\n"
        f"1. Analiza cada requisito EARS y tradúcelo en tareas técnicas prescriptivas organizadas en 4 Fases lógicas:\n"
        f"   - Fase 1: Persistencia y Modelos (SQLAlchemy heredando de Base, llaves foráneas y restricciones)\n"
        f"   - Fase 2: Lógica de Negocio y Endpoints API (Esquemas Pydantic v2, routers FastAPI en main.py)\n"
        f"   - Fase 3: Vistas y Componentes Frontend (React + Vite, apiRequest con VITE_API_URL): cada `REQ-XX` con `ui_obligations` (y TODOS sus endpoints en `api_contracts`, incluidos `/sync`, `/role`, `/status`, `/auth/token`) DEBE tener tareas concretas de interfaz conectadas a rutas de `App.tsx`.\n"
        f"   - Fase 4: Pruebas Automatizadas y Verificación (Pytest con TestClient para backend cubriendo cada Criterio de Aceptación y rama condicional; Vitest + Testing Library para cada flujo/acción UI por REQ-XX; build y flujos E2E reales)\n"
        f"2. Cada tarea DEBE declarar explícitamente qué requisito satisface: `[Satisface REQ-XX]`.\n"
        f"3. FLEXIBILIDAD CONTROLADA: Puedes proponer archivos auxiliares solo dentro de las carpetas canónicas indicadas en el CONTRATO DE ARQUITECTURA. No crees wrappers, rutas de compatibilidad ni dupliques routers.\n"
        f"4. Usa EXACTAMENTE todos los nombres `test_...` de `required_tests` del contrato técnico. Planifica al menos un test por cada Criterio de Aceptación (y por cada rama: p. ej. tutor inactivo vs estudiante inactivo) más pruebas frontend Vitest + Testing Library para cada vista/acción requerida; no uses mocks de la API propia en E2E ni repitas tests triviales de framework (`405`).\n"
        f"4.b CONCISIÓN OBLIGATORIA (evita truncamiento): agrupa el plan en máximo 16-20 tareas (máximo 4 líneas cortas por tarea, sin copiar párrafos completos de `requirements.md`), asegurando que el archivo completo termine limpiamente.\n"
        f"5. Persistencia: PostgreSQL es el motor de producción y verificación; Alembic gestiona el esquema. No crees migraciones manualmente ni verifiques migraciones contra SQLite; KOSMO ejecutará autogenerate y validará con PostgreSQL.\n"
        f"5.b PORTABILIDAD: el proyecto debe funcionar en Linux, Windows y macOS. No uses rutas fijas `/tmp` en tests, no uses `NODE_ENV=...` en scripts de package.json y usa APIs multiplataforma.\n"
        f"5.c SEGURIDAD ADAPTATIVA: si `quality.has_auth` es true, planifica autenticación real en backend (hash, token firmado o sesión server-side), autorización por rol en cada endpoint, y tests 401/403/elevación con cabeceras o localStorage. Prohibido usar X-Actor-Rol/X-Actor-Id o localStorage como autoridad. Si creas credenciales/contraseña, incluye login real y tests; si el alcance es solo setup, no crees contraseñas inutilizables. Si has_auth es false, no inventes auth.\n"
        f"5.d E2E: cada página/listado/formulario debe tener data-testid estable; usa select/fill/check correctamente y flujos autocontenidos; no uses UUIDs estáticos ni asumas datos de mocks. Marca consultas como `read_only: true`; los demás flujos deben producir una mutación real. Usa pasos `api` solo para precondiciones/seed, nunca para simular la operación; prohibido convertir 409/403/422 en éxito. No inventes endpoints de usuarios/roles solo para E2E; cita testids con espacios/@ y espera el login antes de navegar.\n"
        f"5.e ARCHIVOS: declara solo archivos que realmente vayas a crear; no declares routers separados si usarás un agregador `routes.py`. Si una tarea declara un archivo y la implementación vive en otro archivo canónico, incluye una tarea explícita para el archivo declarado o un re-export mínimo.\n"
        f"5.f FLEXIBILIDAD DE DOMINIO: no asumas autenticación, roles ni integraciones de IA: usa solo lo declarado en quality/spec. Para APIs externas/IA, las claves van solo en backend/.env, con timeout, manejo de errores y tests con dobles. Para identidad/consolidación/borrado, usa las claves declaradas y valida pertenencia; nunca primer nombre u otra clave aproximada.\n"
        f"6. Comienza DIRECTAMENTE con '# Plan de Tareas: {spec_name}' sin preámbulos conversacionales."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
