"""Bind document operations to the project language without changing model factories/codegen."""

import re
from typing import Any

from langchain_core.messages import SystemMessage

from app.modules.projects.language import ContentLanguage, get_project_language

DOCUMENT_PHASES = frozenset({"brief", "discovery", "roadmap", "specs", "overview", "requirements"})

# These are instruction/template labels, never substitutions in user documents or code.
SECTION_LABELS = {
    "Supuestos y Dependencias": "Assumptions and Dependencies",
    "Visión General de la Solución": "Solution Overview",
    "Áreas Funcionales del Sistema (Specs)": "System Functional Areas (Specs)",
    "Secuencia de Hitos de Implementación": "Implementation Milestones",
    "Flujos de Trabajo Principales": "Main Workflows",
    "Criterios de Aceptación": "Acceptance Criteria",
    "Funcionalidades": "Features",
    "Dependencias y Restricciones": "Dependencies and Constraints",
    "Casos de Uso Principales": "Main Use Cases",
    "Dentro del Alcance": "In Scope",
    "Fuera del Alcance": "Out of Scope",
    "Incluye": "Includes",
    "Excluye": "Excludes",
    "Problema y Objetivo": "Problem and Objective",
    "Usuarios Involucrados": "Users Involved",
    "Resumen Ejecutivo": "Executive Summary",
    "Público Objetivo": "Target Audience",
    "Propuesta de Valor": "Value Proposition",
    "Capacidades Clave": "Key Capabilities",
    "Métricas de Éxito": "Success Metrics",
    "Usuarios Clave": "Key Users",
    "Áreas Funcionales": "Functional Areas",
    "Módulos Identificados": "Identified Modules",
    "Especificaciones del Producto": "Product Specifications",
    "Dependencias": "Dependencies",
    "Restricciones": "Constraints",
    "Descripción": "Description",
    "Propósito": "Purpose",
    "Requisitos": "Requirements",
    "Requisito": "Requirement",
    "Objetivo": "Objective",
    "Problema": "Problem",
    "Alcance": "Scope",
}


def localize_instruction(
    text: str, language: ContentLanguage, protected_terms: tuple[str, ...] = ()
) -> str:
    """Localize known headings in instructions, preserving the document contract."""
    if language == "en":
        terms = sorted({term for term in protected_terms if term}, key=len, reverse=True)
        if terms:
            pieces = re.split("(" + "|".join(re.escape(term) for term in terms) + ")", text)
            return "".join(
                piece if piece in terms else localize_instruction(piece, language)
                for piece in pieces
            )
        text = re.sub(
            r"(?:En español usa conectores naturales[^.\n]*;\s*)?"
            r"NUNCA dejes (?:palabras clave en inglés|`When`)[^.\n]*\.",
            "Write conditions, triggers and system behaviors naturally in clear English.",
            text,
        )
        text = re.sub(
            r",?\s*sin mezclar palabras(?: clave)? en inglés[^.\n]*",
            " written strictly in clear English",
            text,
        )
        text = text.replace("en español", "in the configured project language")
        for source, target in SECTION_LABELS.items():
            text = text.replace(source, target)
    return text


def language_policy(language: ContentLanguage) -> str:
    name = "English" if language == "en" else "Spanish"
    reqs_rule = (
        "Write requirements conditions, triggers, preconditions and expected system behaviors naturally in clear English without leaving Spanish words or labels. "
        if language == "en"
        else "Write requirements conditions, triggers, preconditions and expected system behaviors strictly in Spanish without mixing English keywords (such as When/If/While/Where/shall or Given/When/Then) into Spanish documents. "
    )
    return (
        f"PROJECT DOCUMENT LANGUAGE: {name} ({language}).\n"
        f"Write ALL newly generated natural-language content in {name}, including headings, "
        "descriptions, user stories, acceptance-criteria text, questions, options, explanations, "
        "review feedback, chat replies, change summaries and proposed document content. "
        "This project setting takes precedence over the language of the user's message, "
        "existing context, template examples or older instructions that prescribe another language. "
        "Templates define structure and meaning, not an output-language override. "
        "Preserve JSON property names, enum/status values, IDs, existing product/spec names, "
        "dependency references, code, paths, URLs and API identifiers exactly. Do not translate "
        f"or rename them. {reqs_rule}"
        "Keep the required response schema and phase structure. Do not add translation commentary."
    )


def document_messages(messages: list, language: ContentLanguage) -> list:
    """Add a system policy without rewriting context, history or user input."""
    systems = []
    remainder = []
    for message in messages:
        if isinstance(message, SystemMessage):
            content = str(message.content)
            for existing in (language_policy("es"), language_policy("en")):
                content = content.replace(existing, "")
            systems.append(localize_instruction(content.strip(), language))
        else:
            remainder.append(message)
    policy = language_policy(language)
    return [
        SystemMessage(content=f"{policy}\n\n" + "\n\n".join(systems) + f"\n\n{policy}"),
        *remainder,
    ]


def phase_prompt_messages(
    system: str, human: str, language: ContentLanguage, *, protected_terms: tuple[str, ...] = ()
) -> list:
    from langchain_core.messages import HumanMessage

    # Only the last, application-authored instruction block is localized.
    # Source documents/user input above it must remain byte-for-byte unchanged.
    prefix, separator, instructions = human.rpartition("INSTRUCCIONES CRÍTICAS:")
    if separator:
        human = prefix + separator + localize_instruction(instructions, language, protected_terms)
    return document_messages([SystemMessage(content=system), HumanMessage(content=human)], language)


class DocumentLanguageModel:
    """A per-operation adapter. The cached provider model itself is never mutated."""

    def __init__(self, model: Any, language: ContentLanguage):
        self.raw_model = model.raw_model if isinstance(model, DocumentLanguageModel) else model
        self.content_language = language

    def invoke(self, messages: list, *args, **kwargs):
        return self.raw_model.invoke(
            document_messages(messages, self.content_language), *args, **kwargs
        )

    async def ainvoke(self, messages: list, *args, **kwargs):
        return await self.raw_model.ainvoke(
            document_messages(messages, self.content_language), *args, **kwargs
        )

    async def astream(self, messages: list, *args, **kwargs):
        async for chunk in self.raw_model.astream(
            document_messages(messages, self.content_language), *args, **kwargs
        ):
            yield chunk

    def with_structured_output(self, *args, **kwargs):
        return DocumentLanguageModel(
            self.raw_model.with_structured_output(*args, **kwargs), self.content_language
        )


def project_document_model(
    model: Any, project_id: str, doc_key: str, *, language: ContentLanguage | None = None
):
    if doc_key not in DOCUMENT_PHASES:
        return model
    # Cascading operations reuse their source operation's language snapshot.
    inherited = model.content_language if isinstance(model, DocumentLanguageModel) else None
    resolved = language or inherited or get_project_language(project_id)
    if resolved not in ("es", "en"):
        raise ValueError("Unsupported project language")
    return DocumentLanguageModel(model, resolved)
