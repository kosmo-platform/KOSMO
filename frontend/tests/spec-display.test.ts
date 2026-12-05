import { expect, test } from "bun:test";
import { fileURLToPath } from "node:url";
import { isSpecOrderUnlocked, isSpecPhaseUnlockedFor } from "../src/components/kosmo/common";
import { docKey } from "../src/lib/storage";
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

test("strict spec order locks overview of future specs until previous spec code is generated", () => {
  const specs = [{ id: "spec-1" }, { id: "spec-2" }, { id: "spec-3" }];
  const onlySpec1Done = { [docKey("spec-1", "code")]: true };

  expect(isSpecOrderUnlocked(specs, onlySpec1Done, true, "spec-1", true)).toBe(true);
  expect(isSpecPhaseUnlockedFor(specs, onlySpec1Done, true, "spec-1", "overview", true)).toBe(true);

  // Spec 2 is unlocked because Spec 1 has code
  expect(isSpecOrderUnlocked(specs, onlySpec1Done, true, "spec-2", true)).toBe(true);
  expect(isSpecPhaseUnlockedFor(specs, onlySpec1Done, true, "spec-2", "overview", true)).toBe(true);
  expect(isSpecPhaseUnlockedFor(specs, onlySpec1Done, true, "spec-2", "requirements", true)).toBe(
    false,
  );

  // Spec 3 overview MUST remain locked until Spec 2 code is generated
  expect(isSpecOrderUnlocked(specs, onlySpec1Done, true, "spec-3", true)).toBe(false);
  expect(isSpecPhaseUnlockedFor(specs, onlySpec1Done, true, "spec-3", "overview", true)).toBe(
    false,
  );

  // Relaxed mode unlocks all specs
  expect(isSpecPhaseUnlockedFor(specs, onlySpec1Done, true, "spec-3", "overview", false)).toBe(
    true,
  );
});
