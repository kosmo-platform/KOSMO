import { describe, expect, test } from "bun:test";
import { fileURLToPath } from "node:url";
import { parseSpecsMarkdown } from "../src/lib/specs-markdown";

function renderField(uiLanguage: string, contentLanguage: string, existing = false) {
  const fixture = new URL("./fixtures/project-language-render.tsx", import.meta.url);
  const result = Bun.spawnSync([
    process.execPath,
    fileURLToPath(fixture),
    uiLanguage,
    contentLanguage,
    existing ? "existing" : "new",
  ]);
  expect(result.exitCode).toBe(0);
  return new TextDecoder().decode(result.stdout);
}

describe("Project document language", () => {
  test("changing UI labels does not change the selected project language", () => {
    const spanishUi = renderField("es", "en");
    expect(spanishUi.match(/<input[^>]*value="en"[^>]*>/)?.[0]).toContain('checked=""');
    expect(spanishUi).toContain("Inglés");
    const englishUi = renderField("en", "en");
    expect(englishUi.match(/<input[^>]*value="en"[^>]*>/)?.[0]).toContain('checked=""');
    expect(englishUi).toContain("English");
  });

  test("existing project explains the limit and disables saving while pending", () => {
    const html = renderField("en", "es", true);
    expect(html).toContain("Cancelling keeps the current language");
    expect(html).toContain('disabled=""');
    expect(html).toContain('aria-describedby="project-language-hint"');
  });

  for (const [title, modules, description, dependencies, none] of [
    ["Product Specifications", "Identified Modules", "Description", "Dependencies", "None"],
    [
      "Especificaciones del Producto",
      "Módulos Identificados",
      "Descripción",
      "Dependencias",
      "Ninguna",
    ],
  ]) {
    test(`Specs proposals preserve exact names and dependencies in ${title}`, () => {
      const result = parseSpecsMarkdown(
        `# ${title}\n## ${modules}\n### 1. Catálogo\n- **${description}:** Register products.\n- **${dependencies}:** ${none}\n### 2. Stock\n- **${description}:** Record movements.\n- **${dependencies}:** Catálogo`,
      );
      expect(result).toEqual([
        { name: "Catálogo", description: "Register products.", dependencies: none },
        { name: "Stock", description: "Record movements.", dependencies: "Catálogo" },
      ]);
    });
  }
});
