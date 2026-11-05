import { describe, expect, test } from "bun:test";
import { fileURLToPath } from "node:url";

function render(
  language: string,
  stage: string,
  missing = false,
  intent = "",
  target = "en",
  empty = false,
  specs: boolean | "names" = false,
  errorCode = "",
) {
  const fixture = fileURLToPath(
    new URL("./fixtures/translation-dialog-render.tsx", import.meta.url),
  );
  const result = Bun.spawnSync([
    process.execPath,
    fixture,
    language,
    stage,
    missing ? "missing" : "configured",
    intent,
    target,
    empty ? "empty" : "documents",
    specs === "names" ? "names" : specs ? "specs" : "phases",
    errorCode,
  ]);
  expect(result.exitCode).toBe(0);
  return new TextDecoder().decode(result.stdout);
}

describe("Translation dialog presentation", () => {
  test("missing names in an already translated project have an explicit, names-only confirmation", () => {
    const html = render("en", "prompt", false, "", "en", false, "names");
    expect(html).toContain("Translate specification names?");
    expect(html).toContain("Only those names will be translated");
    expect(html).toContain("Núcleo de Identidad / Specification name");
    expect(html).not.toContain("Current content");
  });
  test("consent shows actual languages, document inventory and explicit choices", () => {
    const html = render("en", "prompt");
    expect(html).toContain("Current content");
    expect(html).toContain("Translate into");
    expect(html).toContain("Included content");
    expect(html).toContain("Keep content as is");
    expect(html).toContain("Yes, translate into English");
    expect(html).toContain("Discovery");
    expect(html).toContain("Roadmap");
    expect(html).toContain("lucide-compass");
    expect(html).toContain("lucide-map");
    expect(html).toContain("lucide-search");
    expect(html).toContain("Requirements"); // The fourth item is included, not summarized away.
    expect(html).not.toContain("Gestión de inventario");
    expect(html).not.toContain("Plus 1 more");
    expect(html).toContain("max-h-44 overflow-y-auto");
    expect(html).toContain('aria-modal="true"');
  });
  test("missing setup offers configuration and never offers to execute", () => {
    const html = render("en", "prompt", true);
    expect(html).toContain("Configure agent");
    expect(html).not.toContain("Yes, translate into English");
  });
  test("running shows real per-document progress with no dismissal or success claim", () => {
    const html = render("en", "working");
    expect(html).toContain('aria-valuenow="1"');
    expect(html).toContain('aria-valuemax="4"');
    expect(html).toContain("Translating documents");
    expect(html).not.toContain("Back to project");
    expect(html).not.toContain('aria-label="Close"');
  });
  test("completion identifies saved count and target language in both locales", () => {
    expect(render("en", "complete")).toContain("4 project items were translated and saved");
    const spanish = render("es", "complete");
    expect(spanish).toContain("Se tradujeron y guardaron 4 elementos del proyecto");
    expect(spanish).toContain("Volver al proyecto");
  });
  test("failure preserves an actionable translated error and retry", () => {
    const html = render("en", "error");
    expect(html).toContain('role="alert"');
    expect(html).toContain("The response did not preserve the organization");
    expect(html).toContain("Try again");
    expect(html).toContain("Change translation model");
    expect(html).toContain("Catálogo de productos / requirements");
    expect(html).toContain("gemini-2.5-flash");
    expect(html).toContain("aabbcc112233");
    expect(html).toContain("does not confirm a capacity limit");
    const spanish = render("es", "error");
    expect(spanish).toContain("Cambiar modelo traductor");
    expect(spanish).toContain("Referencia del error");
    expect(spanish).toContain("tus documentos originales se conservaron");
  });
  test("temporary provider errors guide retry without blaming model capacity", () => {
    const html = render(
      "en",
      "error",
      false,
      "",
      "en",
      false,
      false,
      "translation_provider_timeout",
    );
    expect(html).toContain("took too long to respond");
    expect(html).not.toContain("does not confirm a capacity limit");
    expect(html).not.toContain("Change translation model");
  });
  test("project settings confirm the selected language, independently of interface language", () => {
    const html = render("en", "prompt", false, "project-language", "es");
    expect(html).toContain("Change project language?");
    expect(html).toContain("Yes, change to Spanish");
    expect(html).toContain("No, keep current language");
    expect(html).not.toContain("The interface is in Spanish");
  });
  test("an empty project can confirm its language without a configured translator", () => {
    const html = render("en", "prompt", true, "project-language", "es", true);
    expect(html).toContain("Yes, change to Spanish");
    expect(html).toContain("This project has no documents to translate yet");
    expect(html).not.toContain("Configure agent");
  });
  test("specification rows show their own names while other phases stay concise", () => {
    const html = render("en", "prompt", false, "", "en", false, true);
    expect(html).toContain("Gestión de usuarios / Specifications");
    expect(html).toContain("Inventario / Productos / Specifications");
    expect(html).toContain("lucide-layers");
    expect(html).not.toContain("Gestión de inventario");
  });
});
