from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import DISCOVERY_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import DISCOVERY_CREATOR_SYSTEM


def build_discovery_prompt_messages(project_info: dict, custom_template: str | None = None) -> list[BaseMessage]:
    product_name = project_info.get("name") or "Nuevo Proyecto"
    product_description = project_info.get("description") or "Sin descripción"
    product_tags = ", ".join(project_info.get("tags", [])) if project_info.get("tags") else "General"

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
        f"4. Comienza DIRECTAMENTE con el título '# {product_name}' y cubre las 11 secciones requeridas sin preámbulos."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
