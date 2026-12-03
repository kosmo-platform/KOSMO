import type { DocKey } from "./types";

/** The editor's parsed document, not strings found inside paragraphs or code. */
export type StructureNode = {
  type?: string;
  text?: string;
  attrs?: Record<string, unknown>;
  content?: StructureNode[];
};
export type DocumentHeading = { text: string; level: number };
export type MissingDocumentSection = { id: string; context?: string };
export type DocumentAction = "save" | "continue";

function nodeText(node: StructureNode): string {
  return node.text ?? (node.content ?? []).map(nodeText).join("");
}

export function documentHeadings(node: StructureNode): DocumentHeading[] {
  if (node.type === "heading") {
    return [{ text: nodeText(node).trim(), level: Number(node.attrs?.level ?? 2) }];
  }
  // Quoted examples and fenced code do not satisfy the document's structure.
  if (node.type === "codeBlock" || node.type === "blockquote") return [];
  return (node.content ?? []).flatMap(documentHeadings);
}

export function normalizeHeading(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/^\s*(?:\d+(?:\.\d+)*[.)\-:]?|[ivx]+[.)])\s+/i, "")
    .replace(/[\p{P}\p{S}]/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

type Section = { id: string; aliases: string[] };
const section = (id: string, ...aliases: string[]): Section => ({
  id,
  aliases: aliases.map(normalizeHeading),
});
const inScope = section(
  "inScope",
  "Incluye",
  "Includes",
  "Dentro del Alcance",
  "Dentro del Alcance (In)",
  "In Scope",
);
const outScope = section(
  "outScope",
  "Excluye",
  "Excludes",
  "Fuera del Alcance",
  "Fuera del Alcance (Out)",
  "Out of Scope",
);
const scope = section("scope", "Alcance", "Alcance (Scope)", "Scope");

// Current templates plus documented ES/EN headings used by existing projects.
// These aliases describe the same sections, not arbitrary semantic guesses.
const SECTIONS: Partial<Record<DocKey, Section[]>> = {
  brief: [
    section("executiveSummary", "Resumen Ejecutivo", "Executive Summary"),
    section("problem", "Problema", "Problem"),
    section("targetAudience", "Público Objetivo", "Target Audience"),
    section("valueProposition", "Propuesta de Valor", "Value Proposition"),
    section("keyCapabilities", "Capacidades Clave", "Key Capabilities"),
    section("mainUseCases", "Casos de Uso Principales", "Main Use Cases", "Core Use Cases"),
    scope,
    inScope,
    outScope,
    section(
      "assumptions",
      "Supuestos y Dependencias",
      "Assumptions and Dependencies",
      "Assumptions & Dependencies",
    ),
    section("constraints", "Restricciones", "Constraints"),
  ],
  roadmap: [
    section(
      "solutionOverview",
      "Visión General de la Solución",
      "Solution Overview",
      "Visión y Estrategia de Arquitectura",
      "Visión y Estrategia de la Arquitectura",
      "Architecture Vision and Strategy",
      "Vision and Architecture Strategy",
    ),
    section(
      "functionalAreas",
      "Áreas Funcionales del Sistema (Specs)",
      "Áreas Funcionales",
      "System Functional Areas (Specs)",
      "Functional Areas",
      "Módulos (Specs)",
      "Modules (Specs)",
    ),
    section(
      "implementationSequence",
      "Secuencia de Hitos de Implementación",
      "Implementation Milestones",
      "Implementation Milestone Sequence",
      "Matriz de Dependencias y Orden de Ejecución",
      "Dependency Matrix and Execution Order",
      "Dependencies Matrix and Execution Order",
    ),
  ],
  overview: [
    section(
      "problem",
      "Problema",
      "Problem",
      "Problema y Objetivo",
      "Problem and Objective",
      "Problem and Goal",
    ),
    section(
      "objective",
      "Objetivo",
      "Objective",
      "Objetivo / Visión",
      "Objective / Vision",
      "Problema y Objetivo",
      "Problem and Objective",
      "Problem and Goal",
    ),
    section("usersInvolved", "Usuarios Involucrados", "Users Involved"),
    scope,
    inScope,
    outScope,
    section(
      "dependenciesConstraints",
      "Dependencias y Restricciones",
      "Dependencies and Constraints",
      "Dependencias Upstream",
      "Upstream Dependencies",
    ),
  ],
  requirements: [],
};

export function missingDocumentSections(
  doc: DocKey,
  headings: readonly DocumentHeading[],
): MissingDocumentSection[] {
  const required = SECTIONS[doc];
  if (!required) return []; // Specs is structured data. Code is deliberately excluded.
  const missing: MissingDocumentSection[] = [];
  if (!headings.some((h) => h.level === 1 && h.text.trim())) {
    missing.push({ id: "documentTitle" });
  }
  const normalized = headings.map((h) => normalizeHeading(h.text));
  for (const entry of required) {
    if (!normalized.some((title) => entry.aliases.includes(title))) {
      missing.push({ id: entry.id });
    }
  }
  if (doc === "requirements") {
    const numbered = headings
      .map((heading, index) => ({ ...heading, index }))
      .filter((h) =>
        /^(?:(?:requisito|requirement)\s*(?:funcional\s*)?\d+|req\s*\d+|r\s*\d+)\b/.test(
          normalizeHeading(h.text),
        ),
      );
    if (!numbered.length) missing.push({ id: "numberedRequirements" });
    const isCriteria = (title: string) =>
      ["funcionalidades", "features", "criterios de aceptacion", "acceptance criteria"].includes(
        normalizeHeading(title),
      );
    for (const requirement of numbered) {
      const following = headings.slice(requirement.index + 1);
      const end = following.findIndex((h) => h.level <= requirement.level);
      const children = end < 0 ? following : following.slice(0, end);
      if (!children.some((h) => isCriteria(h.text))) {
        missing.push({ id: "acceptanceCriteria", context: requirement.text });
      }
    }
    if (!numbered.length && !headings.some((h) => isCriteria(h.text))) {
      missing.push({ id: "acceptanceCriteria" });
    }
  }
  return missing;
}

/** A cancelled warning never saves. Failed persistence never permits navigation. */
export async function runDocumentAction({
  doc,
  document,
  action,
  changed,
  confirm,
  save,
}: {
  doc: DocKey;
  document: StructureNode;
  action: DocumentAction;
  changed: boolean;
  confirm: (missing: MissingDocumentSection[]) => Promise<boolean>;
  save: () => Promise<boolean>;
}): Promise<boolean> {
  const missing = missingDocumentSections(doc, documentHeadings(document));
  if (missing.length && !(await confirm(missing))) return false;
  return action === "save" || changed ? save() : true;
}
