from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import OVERVIEW_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import OVERVIEW_CREATOR_SYSTEM


def build_overview_prompt_messages(
    brief_content: str | None,
    roadmap_content: str | None,
    spec_info: dict,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    spec_name = spec_info.get("name", "Módulo Actual")
    spec_desc = spec_info.get("description", "")
    spec_deps = spec_info.get("dependencies", "Ninguna")

    system_content = f"{OVERVIEW_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or OVERVIEW_CREATOR_TEMPLATE}"
    human_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== DISCOVERY BRIEF GLOBAL DEL PROYECTO ===\n"
        f"```markdown\n{brief_content or 'Sin Discovery Brief.'}\n```\n\n"
        f"=== ROADMAP MAESTRO Y ARQUITECTURA ===\n"
        f"```markdown\n{roadmap_content or 'Sin Roadmap.'}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta el documento Overview (Brief de Especificación) para el módulo '{spec_name}'.\n"
        f"2. Comienza DIRECTAMENTE con '# Overview: {spec_name}' sin preámbulos conversacionales ni bloques de herramientas.\n"
        f"3. Cubre con rigurosidad las 4 secciones: Problema y Objetivo, Usuarios Involucrados, Alcance (In/Out) y Dependencias Upstream."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
