import re
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import ROADMAP_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import ROADMAP_CREATOR_SYSTEM


def build_roadmap_prompt_messages(
    brief_or_project: Any,
    custom_template_or_brief: str | None = None,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    if isinstance(brief_or_project, str):
        brief_content = brief_or_project
        template = custom_template_or_brief or custom_template
        # Extraer nombre si está presente en el encabezado del brief (ej: # Nombre o # Discovery Brief: Nombre)
        match = re.search(r"^#\s+(?:Discovery\s+Brief:\s*|Brief\s+del\s+Producto:\s*|Brief:\s*)?([^\n#]+)", brief_content, re.MULTILINE)
        product_name = match.group(1).strip() if match else "Proyecto"
        product_description = "Definido en el Discovery Brief del proyecto"
    else:
        info = brief_or_project or {}
        product_name = getattr(info, "name", None) or (info.get("name") if isinstance(info, dict) else "Nuevo Proyecto") or "Nuevo Proyecto"
        product_description = getattr(info, "description", None) or (info.get("description") if isinstance(info, dict) else "Sin descripción") or "Sin descripción"
        brief_content = custom_template_or_brief
        template = custom_template

    system_content = f"{ROADMAP_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{template or ROADMAP_CREATOR_TEMPLATE}"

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

