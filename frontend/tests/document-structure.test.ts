import { describe, expect, test } from "bun:test";
import {
  documentHeadings,
  missingDocumentSections,
  runDocumentAction,
  type StructureNode,
} from "../src/lib/document-structure";
import en from "../src/i18n/locales/en.json";
import es from "../src/i18n/locales/es.json";

const heading = (text: string, level = 2): StructureNode => ({
  type: "heading",
  attrs: { level },
  content: [{ type: "text", text }],
});
const doc = (...content: StructureNode[]): StructureNode => ({ type: "doc", content });
const roadmap = (language: "es" | "en") =>
  doc(
    heading("Roadmap: Example", 1),
    ...(language === "es"
      ? [
          "1. Visión General de la Solución",
          "2. Áreas Funcionales del Sistema (Specs)",
          "3. Secuencia de Hitos de Implementación",
        ]
      : [
          "1. Solution Overview",
          "2. System Functional Areas (Specs)",
          "3. Implementation Milestones",
        ]
    ).map((h) => heading(h)),
  );

describe("Document structure warnings", () => {
  test("current roadmap sections are accepted in either content language", () => {
    for (const language of ["es", "en"] as const)
      expect(missingDocumentSections("roadmap", documentHeadings(roadmap(language)))).toEqual([]);
  });
  test("legacy roadmap headings, accents and numbering remain valid", () => {
    const document = doc(
      heading("Mi proyecto", 1),
      heading("1) VISIÓN Y ESTRATEGIA DE ARQUITECTURA"),
      heading("2. Módulos (Specs)"),
      heading("3. Matriz de Dependencias y Orden de Ejecución"),
    );
    expect(missingDocumentSections("roadmap", documentHeadings(document))).toEqual([]);
  });
  test("finds removed sections even when their names remain in prose, quotes or code", () => {
    const document = roadmap("es");
    document.content!.splice(2, 1);
    document.content!.push(
      {
        type: "paragraph",
        content: [{ type: "text", text: "Áreas Funcionales del Sistema (Specs)" }],
      },
      { type: "codeBlock", content: [heading("Áreas Funcionales del Sistema (Specs)")] },
      { type: "blockquote", content: [heading("Áreas Funcionales del Sistema (Specs)")] },
    );
    expect(missingDocumentSections("roadmap", documentHeadings(document))).toEqual([
      { id: "functionalAreas" },
    ]);
  });
  test("extra sections, renamed product titles and inline formatting are allowed", () => {
    const document = roadmap("en");
    document.content![0] = heading("A different project name", 1);
    document.content![1].content = [
      { type: "text", text: "1. Solution " },
      { type: "text", text: "Overview", attrs: { bold: true } },
    ];
    document.content!.push(heading("Business notes"));
    expect(missingDocumentSections("roadmap", documentHeadings(document))).toEqual([]);
  });
  test("discovery and overview check scope subsections, without inspecting their prose", () => {
    const names = [
      "Resumen Ejecutivo",
      "Problema",
      "Público Objetivo",
      "Propuesta de Valor",
      "Capacidades Clave",
      "Casos de Uso Principales",
      "Alcance",
      "Incluye",
      "Excluye",
      "Supuestos y Dependencias",
      "Restricciones",
    ];
    const discovery = doc(heading("Inventario", 1), ...names.map((name) => heading(name)));
    expect(missingDocumentSections("brief", documentHeadings(discovery))).toEqual([]);
    const overview = doc(
      heading("Overview: Products", 1),
      ...[
        "Problem",
        "Objective",
        "Users Involved",
        "Scope",
        "Includes",
        "Excludes",
        "Dependencies and Constraints",
      ].map((name) => heading(name)),
    );
    expect(missingDocumentSections("overview", documentHeadings(overview))).toEqual([]);
    overview.content = overview.content!.filter((node) => node.content?.[0]?.text !== "Excludes");
    expect(missingDocumentSections("overview", documentHeadings(overview))).toEqual([
      { id: "outScope" },
    ]);
  });
  test("requirements may use a wrapper or direct numbered sections, with features or criteria per requirement", () => {
    for (const wrapper of [false, true]) {
      const document = doc(
        heading("Requirements: Inventory", 1),
        ...(wrapper ? [heading("Requirements")] : []),
        heading("Requirement 1: Register", 3),
        heading("Features", 4),
        heading("Requisito 2: Búsqueda", 3),
        heading("Funcionalidades", 4),
        heading("REQ-003: Audit", 3),
        heading("Acceptance Criteria", 4),
        heading("REQ-004: Archive", 3),
        heading("Criterios de Aceptación", 4),
      );
      expect(missingDocumentSections("requirements", documentHeadings(document))).toEqual([]);
      document.content!.pop();
      expect(missingDocumentSections("requirements", documentHeadings(document))).toEqual([
        { id: "acceptanceCriteria", context: "REQ-004: Archive" },
      ]);
    }
  });
  test("empty generated documents warn, but Specs and code are outside this validator", () => {
    expect(missingDocumentSections("brief", [])).toContainEqual({ id: "documentTitle" });
    expect(missingDocumentSections("requirements", [])).toContainEqual({
      id: "numberedRequirements",
    });
    for (const key of ["specs", "code", "design", "tasks"] as const)
      expect(missingDocumentSections(key, [])).toEqual([]);
  });
  test("every warning label is translated in both catalogs", () => {
    expect(Object.keys(en.documentStructure.sections).sort()).toEqual(
      Object.keys(es.documentStructure.sections).sort(),
    );
    for (const phase of ["brief", "roadmap", "overview", "requirements"] as const) {
      for (const item of missingDocumentSections(phase, [])) {
        expect(en.documentStructure.sections).toHaveProperty(item.id);
        expect(es.documentStructure.sections).toHaveProperty(item.id);
      }
    }
  });
});

describe("Save and advance consent", () => {
  test("cancelling does not save or permit navigation", async () => {
    let saved = false;
    expect(
      await runDocumentAction({
        doc: "roadmap",
        document: doc(heading("Roadmap", 1)),
        action: "continue",
        changed: true,
        confirm: async () => false,
        save: async () => {
          saved = true;
          return true;
        },
      }),
    ).toBe(false);
    expect(saved).toBe(false);
  });
  test("consent precedes saving, and only successful saving permits advancement", async () => {
    for (const success of [true, false]) {
      const events: string[] = [];
      const allowed = await runDocumentAction({
        doc: "roadmap",
        document: doc(heading("Roadmap", 1)),
        action: "continue",
        changed: true,
        confirm: async () => {
          events.push("confirm");
          return true;
        },
        save: async () => {
          events.push("save");
          return success;
        },
      });
      expect(events).toEqual(["confirm", "save"]);
      expect(allowed).toBe(success);
    }
  });
  test("a saved incomplete document warns again on advance without another write", async () => {
    let warned = false;
    expect(
      await runDocumentAction({
        doc: "roadmap",
        document: doc(heading("Roadmap", 1)),
        action: "continue",
        changed: false,
        confirm: async () => {
          warned = true;
          return true;
        },
        save: async () => {
          throw new Error("Unnecessary write");
        },
      }),
    ).toBe(true);
    expect(warned).toBe(true);
  });
  test("complete documents advance silently and save only changed drafts", async () => {
    let saves = 0;
    for (const changed of [false, true]) {
      expect(
        await runDocumentAction({
          doc: "roadmap",
          document: roadmap("en"),
          action: "continue",
          changed,
          confirm: async () => {
            throw new Error("Unexpected warning");
          },
          save: async () => {
            saves++;
            return true;
          },
        }),
      ).toBe(true);
    }
    expect(saves).toBe(1);
  });
});
