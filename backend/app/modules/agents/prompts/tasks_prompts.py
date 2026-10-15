from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import TASKS_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import TASKS_CREATOR_SYSTEM


def build_tasks_prompt_messages(
    spec_info: dict,
    overview_text: str,
    requirements_text: str,
    design_files: str,
    design_classes: str,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    spec_name = spec_info.get("name") or "Módulo Actual"
    spec_desc = spec_info.get("description") or ""
    spec_deps = spec_info.get("dependencies") or "Ninguna"

    system_content = f"{TASKS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or TASKS_CREATOR_TEMPLATE}"
    human_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== OVERVIEW Y LÍMITES DEL MÓDULO ===\n"
        f"```markdown\n{overview_text or 'Sin overview especificado.'}\n```\n\n"
        f"=== REQUISITOS DEL MÓDULO ===\n"
        f"```markdown\n{requirements_text or 'Sin requisitos especificados.'}\n```\n\n"
        f"=== ESPECIFICACIÓN DE DISEÑO APROBADA ===\n"
        f"=== ESTRUCTURA DE ARCHIVOS (ÁRBOL DE DIRECTORIOS) ===\n"
        f"```text\n{design_files}\n```\n\n"
        f"=== DIAGRAMA Y ESPECIFICACIÓN DE CLASES ===\n"
        f"```markdown\n{design_classes}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Genera el plan de ejecución detallado de Tareas (Tasks) para implementar este módulo.\n"
        f"2. Organiza las tareas en Fases lógicas (ej: Modelos/Esquemas, Repositorios/Servicios, Rutas/Controladores, Tests).\n"
        f"3. Cada tarea DEBE ser atómica, tener identificador único (`TASK-XXX`), listar archivos exactos a crear/modificar según el árbol de directorios, clases/métodos a implementar, criterios de completitud y verificación.\n"
        f"4. Comienza DIRECTAMENTE con '# Tareas de Implementación: {spec_name}' sin preámbulos conversacionales ni llamadas a herramientas."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
