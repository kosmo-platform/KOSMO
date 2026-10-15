from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import ROADMAP_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import ROADMAP_CREATOR_SYSTEM


def build_roadmap_prompt_messages(project_info: dict, brief_content: str | None, custom_template: str | None = None) -> list[BaseMessage]:
    product_name = project_info.get("name") or "Nuevo Proyecto"
    product_description = project_info.get("description") or "Sin descripción"

    system_content = f"{ROADMAP_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or ROADMAP_CREATOR_TEMPLATE}"

    brief_section = (
        f"DISCOVERY BRIEF DEL PROYECTO:\n```markdown\n{brief_content}\n```\n\n"
        if brief_content
        else f"INFORMACIÓN DEL PROYECTO:\n- Nombre: {product_name}\n- Descripción: {product_description}\n\n"
    )

    human_content = (
        f"PROYECTO: {product_name}\n\n"
        f"{brief_section}"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta el Roadmap Maestro de arquitectura basándote ESTRICTAMENTE en el Discovery Brief de '{product_name}'.\n"
        f"2. Estructura el documento en exactamente 3 secciones canónicas:\n"
        f"   - ## 1. Visión y Estrategia de Arquitectura (Monolito Modular y Vertical Slicing)\n"
        f"   - ## 2. Módulos (Specs) (Módulos numerados ### 1..N con Tipo de Módulo, Propósito, Interacciones de Alto Nivel y Dependencias)\n"
        f"   - ## 3. Matriz de Dependencias y Orden de Ejecución (Tabla Markdown de Acoplamiento y DAG)\n"
        f"3. NUNCA menciones carpetas técnicas (ej. src/, frontend/, backend/) en la visión de arquitectura.\n"
        f"4. Comienza DIRECTAMENTE con '# Roadmap: {product_name}' sin preámbulos conversacionales."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
