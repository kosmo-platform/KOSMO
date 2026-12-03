from typing import Any

from langchain_core.messages import BaseMessage

from app.modules.agents.common.document_language import phase_prompt_messages
from app.modules.agents.prompts.templates import OVERVIEW_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import OVERVIEW_CREATOR_SYSTEM


def build_overview_prompt_messages(
    spec_info: Any,
    roadmap_content: str | None,
    upstream_requirements: str | None = None,
    steering_text: str | None = None,
    custom_template: str | None = None,
    *,
    content_language: str = "es",
) -> list[BaseMessage]:
    spec_name = getattr(spec_info, "name", None) or (spec_info.get("name") if isinstance(spec_info, dict) else "Módulo Actual")
    spec_desc = getattr(spec_info, "description", None) or (spec_info.get("description") if isinstance(spec_info, dict) else "")
    spec_deps = getattr(spec_info, "dependencies", None) or (spec_info.get("dependencies") if isinstance(spec_info, dict) else "Ninguna")

    system_content = f"{OVERVIEW_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{custom_template or OVERVIEW_CREATOR_TEMPLATE}"
    human_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== ROADMAP MAESTRO Y ARQUITECTURA ===\n"
        f"```markdown\n{roadmap_content or 'Sin Roadmap.'}\n```\n\n"
        f"=== REQUISITOS PREVIOS / UPSTREAM ===\n"
        f"```markdown\n{upstream_requirements or 'Módulo inicial.'}\n```\n\n"
        f"=== CONVENCIONES TECNOLÓGICAS (STEERING) ===\n"
        f"```markdown\n{steering_text or ''}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Redacta el documento Overview (Brief de Especificación) para el módulo '{spec_name}'.\n"
        f"2. Comienza DIRECTAMENTE con '# Overview: {spec_name}' sin preámbulos conversacionales ni bloques de herramientas.\n"
        f"3. Cubre con rigurosidad las 5 secciones: Problema, Objetivo, Usuarios Involucrados, Alcance (Incluye/Excluye) y Dependencias y Restricciones."
    )

    return phase_prompt_messages(system_content, human_content, content_language, protected_terms=(spec_name,))
