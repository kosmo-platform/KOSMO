from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.prompts.templates import REQUIREMENTS_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import REQUIREMENTS_CREATOR_SYSTEM


def build_requirements_prompt_messages(
    overview_content: str | None,
    upstream_requirements: str | None,
    spec_info: dict,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    spec_name = spec_info.get("name", "Módulo Actual")
    spec_desc = spec_info.get("description", "")
    spec_deps = spec_info.get("dependencies", "Ninguna")

    system_content = f"{REQUIREMENTS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or REQUIREMENTS_CREATOR_TEMPLATE}"
    human_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== DOCUMENTO OVERVIEW Y LÍMITES DEL MÓDULO ===\n"
        f"```markdown\n{overview_content or 'Sin Overview del Módulo.'}\n```\n\n"
        f"=== REQUISITOS DE MÓDULOS UPSTREAM (PREVIOS) ===\n"
        f"```markdown\n{upstream_requirements or 'Módulo fundacional (sin requisitos upstream).'}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta los Requisitos funcionales completos para '{spec_name}' en sintaxis formal EARS.\n"
        f"2. Comienza DIRECTAMENTE con '# Requisitos: {spec_name}' sin preámbulos conversacionales ni bloques de herramientas.\n"
        f"3. Cada requisito debe incluir Objetivo (Como/Quiero/Para) y Criterios de Aceptación numerados con formato Given/When/Then.\n"
        f"4. Respeta estrictamente los límites del Overview y hereda la terminología de los módulos upstream."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
