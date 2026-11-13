from typing import Any

from langchain_core.messages import BaseMessage

from app.modules.agents.common.document_language import phase_prompt_messages
from app.modules.agents.prompts.templates import SPECS_CREATOR_TEMPLATE
from app.modules.agents.system_prompts import SPECS_CREATOR_SYSTEM


def build_specs_prompt_messages(
    roadmap_or_project: Any,
    custom_template_or_roadmap: str | None = None,
    custom_template: str | None = None,
    *,
    content_language: str = "es",
) -> list[BaseMessage]:
    if isinstance(roadmap_or_project, str):
        product_name = "Proyecto"
        roadmap_content = roadmap_or_project
        template = custom_template_or_roadmap or custom_template
    else:
        info = roadmap_or_project or {}
        product_name = getattr(info, "name", None) or (info.get("name") if isinstance(info, dict) else "Proyecto") or "Proyecto"
        roadmap_content = custom_template_or_roadmap
        template = custom_template

    system_content = f"{SPECS_CREATOR_SYSTEM}\n\n## Plantilla del Usuario (Obligatoria)\n{template or SPECS_CREATOR_TEMPLATE}"
    human_content = (
        f"PROYECTO: {product_name}\n\n"
        f"=== ROADMAP MAESTRO DEL PROYECTO ===\n"
        f"```markdown\n{roadmap_content or ''}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"1. Extrae exhaustivamente TODAS las áreas funcionales (Specs) listadas en la sección '2. Áreas Funcionales del Sistema (Specs)' (o '2. Módulos (Specs)') del Roadmap.\n"
        f"2. Para cada área funcional extrae: 'name', 'description' (estrictamente 2-3 líneas, 30-50 palabras) y 'dependencies' (array de nombres exactos según el Roadmap).\n"
        f"3. Responde ÚNICA Y EXCLUSIVAMENTE con el array JSON plano."
    )

    return phase_prompt_messages(system_content, human_content, content_language, protected_terms=(product_name,))
