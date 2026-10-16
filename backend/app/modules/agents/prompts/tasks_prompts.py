from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import TASKS_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import TASKS_CREATOR_SYSTEM


def build_tasks_prompt_messages(
    spec_info: Any,
    overview_text: str,
    requirements_text: str,
    design_files: str,
    design_classes: str,
    steering_text: str | None = None,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    spec_name = getattr(spec_info, "name", None) or (spec_info.get("name") if isinstance(spec_info, dict) else "Módulo Actual")
    spec_desc = getattr(spec_info, "description", None) or (spec_info.get("description") if isinstance(spec_info, dict) else "")
    spec_deps = getattr(spec_info, "dependencies", None) or (spec_info.get("dependencies") if isinstance(spec_info, dict) else "Ninguna")

    # Detección inteligente de orden en caso de inversión entre árbol de archivos y especificación de clases
    if "{" in (design_files or "") and "src/" in (design_classes or ""):
        design_files, design_classes = design_classes, design_files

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
        f"=== CONVENCIONES TECNOLÓGICAS (STEERING) ===\n"
        f"```markdown\n{steering_text or ''}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Genera el plan de ejecución detallado de Tareas (Tasks) para implementar este módulo.\n"
        f"2. Organiza las tareas en Fases lógicas (Infraestructura/Modelos, Servicios/Routers, Vistas/Componentes Frontend, Verificación).\n"
        f"3. Cada tarea DEBE ser atómica, tener identificador único (`TASK-XXX`), listar archivos exactos a crear/modificar según el árbol de directorios, clases/métodos a implementar, criterios de completitud y verificación.\n"
        f"4. REGLA ESTRICTA DE DESPLIEGUE: En tareas de frontend, exigir explícitamente `apiRequest` de `@/api/client` con `VITE_API_URL` (prohibido `localhost`). En tareas de backend, exigir `/health` y `CORSMiddleware`. En tareas de pruebas, prohibir levantar servidores en segundo plano.\n"
        f"5. Comienza DIRECTAMENTE con '# Tareas de Implementación: {spec_name}' sin preámbulos conversacionales ni llamadas a herramientas."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
