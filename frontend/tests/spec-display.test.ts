import { expect, test } from "bun:test";
import { fileURLToPath } from "node:url";
import { specDisplayName } from "../src/lib/spec-labels";

test("display labels do not mutate canonical identities and gracefully handle older responses", () => {
  const spec = { name: "Núcleo de Identidad", display_name: "Identity Core" };
  expect(specDisplayName(spec)).toBe("Identity Core");
  expect(spec.name).toBe("Núcleo de Identidad");
  expect(specDisplayName({ name: "Catálogo" })).toBe("Catálogo");
  expect(specDisplayName({ name: "Catálogo", display_name: "  " })).toBe("Catálogo");
});

test("cards and dependencies use project labels even when interface is Spanish, retaining three phases", () => {
  const fixture = fileURLToPath(new URL("./fixtures/spec-display-render.tsx", import.meta.url));
  const result = Bun.spawnSync([process.execPath, fixture, "es"]);
  expect(result.exitCode).toBe(0);
  const html = new TextDecoder().decode(result.stdout);
  expect(html).toContain("Identity Core");
  expect(html).toContain("Routes");
  expect(html).not.toContain("Núcleo de Identidad");
  expect(html).toContain("0/3");
  expect(html).not.toContain(">0/5 Fases<");
});
