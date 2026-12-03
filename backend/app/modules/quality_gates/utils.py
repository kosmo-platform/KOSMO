import json
import re

import json_repair


def normalize_qg_doc_key(doc_key: str) -> str:
    """Maps legacy 'discovery' doc_key alias to canonical DB 'brief'."""
    return "brief" if doc_key == "discovery" else doc_key


def parse_quality_gates_json(content_text: str) -> dict | None:
    """
    Robust generic JSON parser for Quality Gates LLM responses.
    Uses json_repair to auto-fix formatting anomalies, unescaped quotes and markdown blocks.
    """
    if not content_text:
        return None

    clean_text = str(content_text).strip()
    # Remove markdown code fences
    if "```json" in clean_text:
        clean_text = re.sub(r"^```json\s*", "", clean_text, flags=re.MULTILINE)
        clean_text = re.sub(r"\s*```$", "", clean_text, flags=re.MULTILINE)
    elif "```" in clean_text:
        clean_text = re.sub(r"^```\s*", "", clean_text, flags=re.MULTILINE)
        clean_text = re.sub(r"\s*```$", "", clean_text, flags=re.MULTILINE)

    clean_text = clean_text.strip()

    # 1. Primary: direct json_repair
    try:
        parsed = json_repair.loads(clean_text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    # 2. Fallback: match outermost JSON braces
    match = re.search(r"\{[\s\S]*\}", clean_text)
    if match:
        json_str = match.group(0)
        try:
            parsed = json_repair.loads(json_str)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
        try:
            parsed = json.loads(json_str, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

    return None


CANONICAL_PHASE_RULES: dict[str, dict[str, str]] = {
    "brief": {
        "name": "Discovery (Brief)",
        "structure": (
            "# {Nombre del Producto}\n"
            "## Resumen Ejecutivo\n"
            "## Problema\n"
            "## Público Objetivo\n"
            "## Propuesta de Valor\n"
            "## Capacidades Clave\n"
            "## Casos de Uso Principales\n"
            "## Alcance\n"
            "### Incluye\n"
            "### Excluye\n"
            "## Supuestos y Dependencias\n"
            "## Restricciones"
        ),
        "integration_guide": (
            "1. **PROHIBICIÓN ESTRICTA DE NUEVAS SECCIONES '##':** NUNCA crees nuevos encabezados '##' fuera de las secciones canónicas listadas arriba. NO agregues '## Integración con...', '## Modelo de...', '## Criterios de Aceptación...', etc. al final ni en ningún lugar.\n"
            "2. **Fusión en Secciones Existentes:**\n"
            "   - Decisiones de alcance, modo de operación, APIs o integraciones externas -> se incorporan en '## Alcance (### Incluye / ### Excluye)'.\n"
            "   - Decisiones sobre funcionalidades, recetas, QR o KDS -> se incorporan en '## Capacidades Clave' (ampliando o detallando los puntos existentes) o en '## Casos de Uso Principales'.\n"
            "   - Decisiones sobre infraestructura de red, conectividad o dependencias técnicas -> se incorporan en '## Supuestos y Dependencias'.\n"
            "   - Decisiones sobre limitaciones, presupuesto o licencias -> se incorporan en '## Restricciones'.\n"
            "3. **Copia Única Sin Duplicación:** Genera exactamente UNA única copia completa y limpia del documento de principio a fin."
        ),
    },
    "roadmap": {
        "name": "Roadmap (Plan Maestro)",
        "structure": (
            "# Roadmap del Producto: {Nombre del Producto}\n"
            "## 1. Visión General de la Solución\n"
            "## 2. Áreas Funcionales del Sistema (Specs)\n"
            "### 1. {spec_name}\n"
            "...\n"
            "## 3. Secuencia de Hitos de Implementación"
        ),
        "integration_guide": (
            "1. **PROHIBICIÓN ESTRICTA DE NUEVAS SECCIONES '##':** NUNCA crees secciones adicionales como '## 4. ...' ni anexos al final.\n"
            "2. **Fusión en Secciones Existentes:**\n"
            "   - Decisiones generales del negocio -> se incorporan en '## 1. Visión General de la Solución'.\n"
            "   - Decisiones sobre un área funcional -> se incorporan en su apartado numerado dentro de la sección 2.\n"
            "   - Conserva la tabla completa de '## 3. Secuencia de Hitos de Implementación'.\n"
            "3. **Copia Única Sin Duplicación:** Genera exactamente UNA única copia completa y limpia del documento."
        ),
    },
    "overview": {
        "name": "Overview (Visión General del Módulo)",
        "structure": (
            "# Overview: {Nombre del Módulo}\n\n"
            "## 1. Problema\n"
            "## 2. Objetivo\n"
            "## 3. Usuarios Involucrados\n"
            "## 4. Alcance\n"
            "### Incluye\n"
            "### Excluye\n\n"
            "## 5. Dependencias y Restricciones"
        ),
        "integration_guide": (
            "1. **PRESERVACIÓN ESTRICTA DE SECCIONES:** Mantén exclusivamente las secciones numeradas 1, 2, 3, 4 (Incluye/Excluye) y 5.\n"
            "2. **Fusión en Secciones Existentes:** Integra las decisiones dentro del problema, objetivo, usuarios, alcance (Incluye/Excluye) o dependencias existentes.\n"
            "3. **Copia Única Sin Duplicación:** Genera exactamente UNA única copia completa y limpia del documento."
        ),
    },
    "requirements": {
        "name": "Requisitos del Módulo",
        "structure": (
            "# Requisitos: {Nombre del Módulo}\n\n"
            "## Requisitos\n\n"
            "### Requisito 1: {Nombre o Área del Requisito}\n"
            "Como {Rol}, quiero {Capacidad}, para {Beneficio}.\n\n"
            "#### Funcionalidades\n"
            "1. Cuando [evento o acción], el sistema debe [respuesta concreta]\n"
            "2. Si [condición/error], el sistema debe [respuesta o mensaje esperado]\n"
            "3. Mientras [precondición], el sistema debe [comportamiento esperado]\n"
            "4. Como regla general, el sistema debe [respuesta general verificable]\n\n"
            "### Requisito 2: ...\n"
            "..."
        ),
        "integration_guide": (
            "1. **PRESERVACIÓN ESTRICTA DEL FORMATO DE REQUISITOS:** NUNCA cambies el formato del documento a 'Resumen Ejecutivo', 'Modelo de Dominio' ni 'RNF'. El documento DEBE conservar la estructura `# Requisitos: ...`, `## Requisitos` y `### Requisito X: ...` con la historia de usuario integrada debajo (sin etiqueta `**Objetivo:**`) y `#### Funcionalidades` (`#### Features` si el documento está en inglés).\n"
            "2. **Fusión en Funcionalidades:**\n"
            "   - Integra las decisiones o aclaraciones agregando, actualizando o refinando los ítems numerados dentro de `#### Funcionalidades` del `### Requisito X:` correspondiente, redactados íntegramente en el idioma del documento (en español usa 'Cuando...', 'Si...', 'Mientras...', 'El sistema debe...'; nunca mezcles palabras en inglés como When/If/While/Where/shall).\n"
            "   - Si una decisión define un requisito completamente nuevo, añade un nuevo `### Requisito N+1: ...` siguiendo exactamente el mismo formato con su historia de usuario integrada y `#### Funcionalidades`.\n"
            "3. **Copia Única Sin Duplicación:** Genera exactamente UNA única copia completa y limpia del documento."
        ),
    },
    "design": {
        "name": "Diseño de Arquitectura y Modelo de Dominio",
        "structure": (
            "# Documento de Diseño Full-Stack\n\n"
            "## Resumen\n"
            "## Compromisos de Frontera\n"
            "## Arquitectura Full-Stack\n"
            "## Contratos de API\n"
            "## Modelo de Datos y Dominio\n"
            "## Seguridad y Observabilidad"
        ),
        "integration_guide": (
            "1. **PRESERVACIÓN ESTRICTA DE SECCIONES:** Mantén la estructura canónica de diseño (Resumen, Compromisos de Frontera, Arquitectura, Contratos, Modelo de Datos, Seguridad).\n"
            "2. **Fusión en Secciones Existentes:** Integra las decisiones dentro de la sección técnica correspondiente (ej. nuevos endpoints en Contratos de API, nuevas entidades en Modelo de Datos, decisiones de seguridad en Seguridad).\n"
            "3. **Copia Única Sin Duplicación:** Genera exactamente UNA única copia completa y limpia del documento."
        ),
    },
    "tasks": {
        "name": "Tareas del Módulo",
        "structure": (
            "# Tareas: {Nombre del Módulo}\n\n"
            "## Fase / Sprint 1\n"
            "- [ ] **T-01 {Nombre Tarea Principal}** (Cubre Req {ID Requisito})\n"
            "  - [ ] {Subtarea accionable 1}\n"
            "  - [ ] {Subtarea accionable 2}"
        ),
        "integration_guide": (
            "1. **PRESERVACIÓN ESTRICTA DEL FORMATO DE TAREAS:** Mantén los encabezados de Fases/Sprints y tareas con checkboxes Markdown (`- [ ]`).\n"
            "2. **Fusión en Tareas Existentes:** Añade o ajusta subtareas accionables dentro de las tareas correspondientes.\n"
            "3. **Copia Única Sin Duplicación:** Genera exactamente UNA única copia completa y limpia del documento."
        ),
    },
}


def get_canonical_integration_prompt(skill_name: str, doc_key: str | None = None) -> str:
    """
    Returns a strict system prompt tailored to the specific phase doc_key
    to enforce in-place rewriting without creating extraneous sections or duplicating content.
    Supports either get_canonical_integration_prompt(skill_name, doc_key)
    or get_canonical_integration_prompt(doc_key).
    """
    if doc_key is None:
        target_doc = skill_name
        skill = "quality_gate"
    else:
        target_doc = doc_key
        skill = skill_name

    norm_key = "brief" if target_doc in ("brief", "discovery") else target_doc
    phase_meta = CANONICAL_PHASE_RULES.get(norm_key, CANONICAL_PHASE_RULES["brief"])

    return (
        f"Eres el Agente Editor y Refinador de Especificaciones de KOSMO (Framework SDD) para la habilidad '{skill.upper()}'.\n\n"
        f"## Tu Misión\n"
        f"Debes editar e integrar DIRECTAMENTE en el cuerpo del documento original de la fase '{phase_meta['name']}' "
        f"las decisiones o remediaciones aprobadas por el usuario, eliminando ambigüedades y actualizando las secciones pertinentes existentes.\n\n"
        f"## Regla Fundamental: PRESERVACIÓN ABSOLUTA DE LA PLANTILLA Y ESTRUCTURA ORIGINAL\n"
        f"El documento original que recibes tiene una estructura definida y obligatoria. TU DEBER ES PRESERVAR EXACTAMENTE ESA ESTRUCTURA Y PLANTILLA:\n"
        f"- NO transformes el documento en otro formato diferente.\n"
        f"- NO agregues secciones inventadas ni cambies la jerarquía de encabezados.\n"
        f"- Integra las modificaciones en su lugar natural dentro de los bloques existentes.\n\n"
        f"## Estructura Canónica Esperada de la Fase '{phase_meta['name']}':\n"
        f"{phase_meta['structure']}\n\n"
        f"## Reglas Específicas de Integración y Anti-Duplicación:\n"
        f"{phase_meta['integration_guide']}\n\n"
        f"## Reglas Universales de Salida:\n"
        f"- **Completitud Absoluta:** Genera el documento COMPLETO de principio a fin incluyendo TODOS los requisitos y secciones del original sin omitir ninguno.\n"
        f"- **Concisión y Claridad Verificable:** Redacta cada regla o funcionalidad de forma directa, clara y concisa (de 1 a 3 líneas por punto) en el idioma del documento. Evita la verbosidad excesiva, algoritmos paso a paso hiper-detallados o párrafos redundantes que inflen artificialmente el documento. Esto garantiza que todo el documento se genere íntegro sin truncamiento.\n"
        f"- **Tono Formal:** NO uses frases como 'el usuario decidió...', 'aclaración agregada:', etc. Redáctalo como parte formal del documento.\n"
        f"- **Salida Limpia:** Devuelve ÚNICAMENTE el texto Markdown completo final, sin bloques de código envolventes ```markdown ni texto introductorio."
    )


def clean_integrated_document(text: str, doc_key: str, original_content: str = "") -> str:
    """
    Cleans markdown output from integration LLM:
    - Strips code fences and conversational preambles
    - Eliminates duplicate document instances (if LLM generated before/after copies)
    - Enforces phase sanitization (e.g. removes prohibited sections in Discovery)
    - Safely recovers and appends any missing trailing sections if LLM output was truncated
    """
    if not text:
        return original_content or ""

    cleaned = str(text).strip()

    # 1. Strip markdown code fences
    if cleaned.startswith("```markdown"):
        cleaned = cleaned[len("```markdown") :].strip()
    elif cleaned.startswith("```md"):
        cleaned = cleaned[len("```md") :].strip()
    elif cleaned.startswith("```"):
        cleaned = cleaned[len("```") :].strip()
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3].strip()

    # 2. Strip conversational preambles
    conversational_patterns = [
        r"^(?:Aquí\s+(?:tienes|está|presento)\s+.*?:\s*\n+)+",
        r"^(?:A\s+continuación\s+se\s+(?:muestra|presenta|adjunta)\s+.*?:\s*\n+)+",
        r"^(?:Documento\s+actualizado.*?:\s*\n+)+",
    ]
    for pat in conversational_patterns:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

    # 3. Deduplicate if LLM outputted the document twice (e.g. repeated top-level "# ")
    h1_matches = list(re.finditer(r"^#\s+[^\n]+", cleaned, flags=re.MULTILINE))
    if len(h1_matches) > 1:
        first_title = h1_matches[0].group(0).strip().lower()
        last_match = h1_matches[-1]
        last_title = last_match.group(0).strip().lower()
        if first_title == last_title or (len(first_title) > 3 and first_title in last_title):
            cleaned = cleaned[last_match.start() :].strip()

    # 4. Truncation recovery for Requirements: check if original had later requirements not in cleaned
    norm_key = "brief" if doc_key in ("brief", "discovery") else doc_key
    if norm_key == "requirements" and original_content:
        orig_req_matches = list(re.finditer(r"(###\s*(?:Requisito|Requirement)\s*(\d+):[^\n]*)", original_content, flags=re.IGNORECASE))
        if orig_req_matches:
            # Check the highest requirement number in cleaned
            cleaned_req_matches = list(re.finditer(r"(###\s*(?:Requisito|Requirement)\s*(\d+):[^\n]*)", cleaned, flags=re.IGNORECASE))
            if cleaned_req_matches:
                cleaned_numbers = {int(m.group(2)) for m in cleaned_req_matches}
                last_cleaned_num = max(cleaned_numbers)

                # Clean any broken dangling sentence at the end of cleaned
                last_line = cleaned.split("\n")[-1].strip()
                if last_line and not (last_line.endswith(".") or last_line.endswith("```") or last_line.endswith(")")):
                    # Remove the incomplete dangling line
                    lines = cleaned.split("\n")
                    cleaned = "\n".join(lines[:-1]).strip()

                # Find missing requirements from original
                for m in orig_req_matches:
                    orig_num = int(m.group(2))
                    if orig_num > last_cleaned_num:
                        # Extract the requirement block from original
                        start_pos = m.start()
                        # Find end of this requirement in original (next ### or end)
                        next_match = next((nm for nm in orig_req_matches if int(nm.group(2)) > orig_num), None)
                        end_pos = next_match.start() if next_match else len(original_content)
                        missing_block = original_content[start_pos:end_pos].strip()
                        cleaned = f"{cleaned}\n\n{missing_block}"

    # 5. Phase-specific sanitization
    if norm_key == "brief":
        from app.modules.agents.service import sanitize_brief_content

        cleaned = sanitize_brief_content(cleaned) or cleaned

    return cleaned.strip()

