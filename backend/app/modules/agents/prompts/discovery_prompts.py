from typing import Any

from langchain_core.messages import BaseMessage

from app.modules.agents.common.document_language import phase_prompt_messages
from app.modules.agents.prompts.templates import DISCOVERY_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import DISCOVERY_CREATOR_SYSTEM


def build_discovery_prompt_messages(project_info: Any, custom_template: str | None = None, *, content_language: str = "es") -> list[BaseMessage]:
    product_name = getattr(project_info, "name", None) or (project_info.get("name") if isinstance(project_info, dict) else "Nuevo Proyecto") or "Nuevo Proyecto"
    product_description = getattr(project_info, "description", None) or (project_info.get("description") if isinstance(project_info, dict) else "Sin descripción") or "Sin descripción"
    tags_val = getattr(project_info, "tags", None) or (project_info.get("tags") if isinstance(project_info, dict) else [])
    product_tags = ", ".join(tags_val) if tags_val else "General"


    system_content = f"{DISCOVERY_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or DISCOVERY_CREATOR_TEMPLATE}"
    human_content = (
        f"INFORMACIÓN OFICIAL DEL PROYECTO:\n"
        f"- Nombre del Producto: {product_name}\n"
        f"- Descripción / Idea de Negocio:\n{product_description}\n"
        f"- Etiquetas / Enfoque: {product_tags}\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta el Discovery Brief oficial basándote ESTRICTAMENTE en la información de '{product_name}' proporcionada arriba.\n"
        f"2. NUNCA utilices contenido genérico de tareas si el proyecto no es de tareas, ni menciones módulos técnicos o matrices de dependencias.\n"
        f"3. Mantén una redacción concisa, directa y ejecutiva con alta densidad de información (evita párrafos excesivamente largos o relleno).\n"
        f"4. Comienza DIRECTAMENTE con el título '# {product_name}' y cubre exclusivamente todas las secciones requeridas de la plantilla sin preámbulos ni secciones adicionales."
    )

    return phase_prompt_messages(system_content, human_content, content_language, protected_terms=(product_name,))
