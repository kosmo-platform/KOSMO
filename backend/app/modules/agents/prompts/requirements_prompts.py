from typing import Any

from langchain_core.messages import BaseMessage

from app.modules.agents.common.document_language import phase_prompt_messages
from app.modules.agents.prompts.templates import REQUIREMENTS_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import REQUIREMENTS_CREATOR_SYSTEM


def build_requirements_prompt_messages(
    spec_info: Any,
    overview_content: str | None,
    upstream_requirements: str | None,
    steering_text: str | None = None,
    custom_template: str | None = None,
    *,
    content_language: str = "es",
) -> list[BaseMessage]:
    spec_name = getattr(spec_info, "name", None) or (spec_info.get("name") if isinstance(spec_info, dict) else "Módulo Actual")
    spec_desc = getattr(spec_info, "description", None) or (spec_info.get("description") if isinstance(spec_info, dict) else "")
    spec_deps = getattr(spec_info, "dependencies", None) or (spec_info.get("dependencies") if isinstance(spec_info, dict) else "Ninguna")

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
        f"=== CONVENCIONES TECNOLÓGICAS (STEERING) ===\n"
        f"```markdown\n{steering_text or ''}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta los Requisitos funcionales completos para '{spec_name}' con lenguaje claro, verificable y orientado a negocio, íntegramente en el idioma del proyecto.\n"
        f"2. Comienza DIRECTAMENTE con '# Requisitos: {spec_name}' sin preámbulos conversacionales ni bloques de herramientas.\n"
        f"3. Cada requisito numerado (`### Requisito N: ...`) debe incluir directamente la historia de usuario (Como/Quiero/Para, sin etiqueta 'Objetivo') y la subsección `#### Funcionalidades` numerada con comportamientos verificables.\n"
        f"4. Respeta estrictamente los límites del Overview, las convenciones de Steering (despliegue en Render, client.ts, sin localhost) y hereda la terminología de los módulos upstream."
    )

    return phase_prompt_messages(system_content, human_content, content_language, protected_terms=(spec_name,))
