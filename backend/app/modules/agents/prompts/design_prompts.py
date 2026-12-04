from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.modules.agents.system_prompts import get_design_creator_system


def build_design_prompt_messages(
    spec_info: Any,
    overview_text: str,
    requirements_text: str,
    accumulated_context: str,
    steering_text: str,
    custom_template: str | None = None,
) -> list[BaseMessage]:
    spec_name = getattr(spec_info, "name", None) or (spec_info.get("name") if isinstance(spec_info, dict) else "Módulo Actual")
    spec_desc = getattr(spec_info, "description", None) or (spec_info.get("description") if isinstance(spec_info, dict) else "")
    spec_deps = getattr(spec_info, "dependencies", None) or (spec_info.get("dependencies") if isinstance(spec_info, dict) else "Ninguna")


    is_initial_module = (
        not spec_deps
        or str(spec_deps).strip().lower() in ("ninguna", "none", "", "[]", "sin dependencias")
        or "no hay especificaciones previas" in (accumulated_context or "").lower()
    )

    module_rule_hint = (
        "IMPORTANTE: Este es el MÓDULO INICIAL del proyecto (sin módulos upstream previos). "
        "Debes incluir todos los archivos de configuración e infraestructura raíz (pyproject.toml, package.json, "
        "tsconfig.json, vite.config.ts, index.html, src/main.tsx, src/App.tsx, src/api/client.ts, main.py, database.py) "
        "y marcarlos explícitamente como [Nuevo] en el árbol de directorios para que el equipo los inicialice."
        if is_initial_module
        else
        "Archivos base de configuración ya creados en módulos previos se marcan como [Existente]. "
        "Los componentes, endpoints y servicios nuevos introducidos por este módulo se marcan como [Nuevo]."
    )

    system_content = get_design_creator_system()
    if custom_template:
        system_content += f"\n\n## Instrucciones adicionales del usuario\n{custom_template}"
    system_content += (
        "\nDevuelve únicamente las dos secciones exigidas: árbol text y diagrama JSON semántico. "
        "Los atributos y métodos son listas de strings. No generes tablas, Mermaid ni coordenadas visuales."
    )
    human_content = (
        f"Información pre-cargada del módulo:\n"
        f"- Nombre del Módulo: {spec_name}\n"
        f"- Descripción: {spec_desc}\n"
        f"- Dependencias Upstream: {spec_deps}\n\n"
        f"=== OVERVIEW Y LÍMITES DEL MÓDULO ===\n"
        f"```markdown\n{overview_text or 'Sin overview especificado.'}\n```\n\n"
        f"=== REQUISITOS DEL MÓDULO ===\n"
        f"```markdown\n{requirements_text or 'Sin requisitos especificados.'}\n```\n\n"
        f"=== ARQUITECTURA ACUMULADA DEL PROYECTO (SPECS PREVIAS) ===\n"
        f"```markdown\n{accumulated_context or 'No hay especificaciones previas completadas. Este es el módulo inicial.'}\n```\n\n"
        f"=== CONVENCIONES TECNOLÓGICAS (STEERING) ===\n"
        f"```markdown\n{steering_text}\n```\n\n"
        f"INSTRUCCIONES CRÍTICAS:\n"
        f"Genera DIRECTAMENTE la especificación de diseño completa para este módulo conteniendo AMBAS secciones obligatorias:\n\n"
        f"## 1. Árbol de Directorios del Proyecto\n"
        f"Presenta dentro de un único bloque ```text ... ``` el árbol canónico de directorios con raíz en `src/`.\n"
        f"DEBE incluir todos los archivos de configuración requeridos para compilar y ejecutar (package.json, vite.config.ts, tsconfig.json, index.html, src/api/client.ts, pyproject.toml, main.py, database.py).\n"
        f"{module_rule_hint}\n\n"
        f"## 2. Diagrama de Clases (Apollon)\n"
        f"Presenta dentro de un único bloque ```json ... ``` el modelo semántico de clases para la librería Apollon.\n"
        f"El JSON DEBE contener 'classes' (con name en PascalCase, stereotype: entity/service/repository/controller/schema, attributes con visibilidad y tipo, methods) y 'relationships' (con source, target y type: ClassUnidirectional, ClassBidirectional, ClassInheritance, ClassComposition, etc.).\n\n"
        f"NO uses herramientas ni etiquetas de llamada a funciones. Responde directamente con el documento estructurado en ambas secciones."
    )

    return [
        SystemMessage(content=system_content),
        HumanMessage(content=human_content),
    ]
