import { expect, test } from "bun:test";
import { fileURLToPath } from "node:url";

function render(state: string) {
  const path = fileURLToPath(new URL("./fixtures/translator-config-render.tsx", import.meta.url));
  const result = Bun.spawnSync([process.execPath, path, "en", state]);
  expect(result.exitCode).toBe(0);
  return new TextDecoder().decode(result.stdout);
}

test("translation agent uses the phase controls with autosave and project inheritance", () => {
  const html = render("saved");
  expect(html).toContain("Agent configuration");
  expect(html).toContain("Configuration saved");
  expect(html).toContain("Use global configuration");
  expect(html).not.toContain("Save changes");
});
test("autosave has pending and recoverable error states", () => {
  expect(render("saving")).toContain("Saving configuration");
  const error = render("error");
  expect(error).toContain('role="alert"');
  expect(error).toContain("Try again");
  expect(error).not.toContain("Configuration saved");
});
test("missing credentials disable model selection", () => {
  expect(render("missing")).toContain("disabled");
  expect(render("missing")).toContain("API Key");
});
