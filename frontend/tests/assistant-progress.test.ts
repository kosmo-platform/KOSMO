import { expect, test } from "bun:test";
import i18n from "../src/i18n";
import { assistantProgressMessage } from "../src/lib/assistant-progress";
import { displaySpecReferences } from "../src/lib/spec-labels";

test("progress uses interface language while documents and model IDs stay independent", async () => {
  const event = {
    message_key: "chat.progress.analysis",
    params: { phase: "brief", model: "deepseek-v4-flash" },
    text: "Untranslated fallback",
  };
  await i18n.changeLanguage("en");
  expect(assistantProgressMessage(event)).toBe(
    "Starting analysis of Discovery with deepseek-v4-flash...",
  );
  for (const key of ["draft", "sections", "validate", "save", "propagationWarning"]) {
    const text = assistantProgressMessage({ message_key: `chat.progress.${key}` });
    expect(text).not.toContain("chat.progress.");
    expect(text).not.toContain("Redactando");
  }
  expect(
    assistantProgressMessage({
      message_key: "chat.progress.downstream",
      params: { phase: "requirements", count: 2 },
    }),
  ).toBe("Analyzing the impact on 2 Requirements documents...");
  await i18n.changeLanguage("es");
  expect(assistantProgressMessage(event)).toContain("Iniciando análisis");
  expect(
    assistantProgressMessage({
      message_key: "chat.progress.downstream",
      params: { phase: "requirements", count: 1 },
    }),
  ).toContain("1 documento");
  expect(assistantProgressMessage("Legacy message")).toBe("Legacy message");
});

test("headings and references use translated labels without renaming source objects", () => {
  const specs = [
    { id: "1", name: "Catálogo de Productos", display_name: "Product Catalog" },
    { id: "2", name: "Movimientos", display_name: "Movements" },
  ];
  expect(displaySpecReferences("3. Catálogo de Productos", specs)).toBe("3. Product Catalog");
  expect(displaySpecReferences("Dependencies: Catálogo de Productos, Movimientos", specs)).toBe(
    "Dependencies: Product Catalog, Movements",
  );
  expect(displaySpecReferences("MovimientosExtra", specs)).toBe("MovimientosExtra");
  expect(specs[0].name).toBe("Catálogo de Productos");
});
