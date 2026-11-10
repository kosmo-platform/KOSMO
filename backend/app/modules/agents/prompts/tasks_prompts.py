from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import TASKS_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import TASKS_CREATOR_SYSTEM


def build_tasks_prompt_messages(
    spec_info: Any,
    overview_text: str,
    requirements_text: str,
    design_files: str = "",
    design_classes: str = "",
    steering_text: str | None = None,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    spec_name = getattr(spec_info, "name", None) or (spec_info.get("name") if isinstance(spec_info, dict) else "Módulo Actual")
    spec_desc = getattr(spec_info, "description", None) or (spec_info.get("description") if isinstance(spec_info, dict) else "")
    spec_deps = getattr(spec_info, "dependencies", None) or (spec_info.get("dependencies") if isinstance(spec_info, dict) else "Ninguna")

    # Detección inteligente de orden en caso de inversión entre árbol de archivos y especificación de clases
    if "{" in (design_files or "") and "src/" in (design_classes or ""):
        design_files, design_classes = design_classes, design_files

    design_section = ""
    if design_files or design_classes:
        design_section = (
            f"=== ESPECIFICACIÓN TÉCNICA Y ARQUITECTURA ===\n"
            f"```text\n{design_files}\n```\n"
            f"```markdown\n{design_classes}\n```\n\n"
        )

    system_content = f"{TASKS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or TASKS_CREATOR_TEMPLATE}"
    human_content = (
        f"Información del módulo funcional a planificar:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Propósito: {spec_desc}\n"
        f"- Módulos Precedentes / Dependencias: {spec_deps}\n\n"
        f"=== VISIÓN Y ALCANCE (OVERVIEW) ===\n"
        f"```markdown\n{overview_text or 'Sin overview especificado.'}\n```\n\n"
        f"=== REQUISITOS DEL MÓDULO (FORMATO EARS) ===\n"
        f"```markdown\n{requirements_text or 'Sin requisitos especificados.'}\n```\n\n"
        f"{design_section}"
        f"=== CONVENCIONES TECNOLÓGICAS (STEERING) ===\n"
        f"```markdown\n{steering_text or ''}\n```\n\n"
        f"INSTRUCCIONES DIRECTIVAS:\n"
        f"1. Analiza cada requisito EARS y tradúcelo en tareas técnicas prescriptivas organizadas en 4 Fases lógicas:\n"
        f"   - Fase 1: Persistencia y Modelos (SQLAlchemy heredando de Base, llaves foráneas y restricciones)\n"
        f"   - Fase 2: Lógica de Negocio y Endpoints API (Esquemas Pydantic v2, routers FastAPI en main.py)\n"
        f"   - Fase 3: Vistas y Componentes Frontend (React + Vite, apiRequest con VITE_API_URL)\n"
        f"   - Fase 4: Pruebas Automatizadas y Verificación (Pytest con TestClient, verificación de build)\n"
        f"2. Cada tarea DEBE declarar explícitamente qué requisito satisface: `[Satisface REQ-XX]`.\n"
        f"3. FLEXIBILIDAD: Tienes plena autonomía para planificar carpetas y archivos adicionales si el dominio lo requiere.\n"
        f"4. Comienza DIRECTAMENTE con '# Plan de Tareas: {spec_name}' sin preámbulos conversacionales."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
