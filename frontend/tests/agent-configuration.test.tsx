import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { DEFAULT_AGENTS, DEFAULT_KEYS } from "../src/lib/constants";
import { mergeBackendToAgents } from "../src/hooks/use-agents";
import { ModelSelector } from "../src/components/kosmo/agents/ModelSelector";

function configuredSlots() {
  const stages = ["discovery", "roadmap", "specs", "overview", "requirements", "design", "tasks"];
  return Object.fromEntries(
    [
      "code",
      "clarifier",
      ...stages.flatMap((stage) => [`${stage}.creator`, `${stage}.reviewer`]),
    ].map((slot) => [slot, { provider: "deepseek", model: "deepseek-flash", system_prompt: "" }]),
  );
}

describe("Agent inheritance and model guidance", () => {
  test("an incomplete setup is never presented as fully configured", () => {
    const configs = configuredSlots();
    delete configs.code;
    expect(mergeBackendToAgents(configs, { ...DEFAULT_KEYS, deepseek: "masked" }).configured).toBe(
      false,
    );
    expect(
      mergeBackendToAgents(configuredSlots(), { ...DEFAULT_KEYS, deepseek: "masked" }).configured,
    ).toBe(true);
  });

  test("merging project/user configs cannot mutate defaults or another result", () => {
    const before = JSON.stringify(DEFAULT_AGENTS);
    const first = mergeBackendToAgents(configuredSlots(), { ...DEFAULT_KEYS, deepseek: "masked" });
    first.design.creator.model = "project-custom-model";
    const second = mergeBackendToAgents({}, DEFAULT_KEYS);
    expect(second.design.creator.provider).toBe("");
    expect(JSON.stringify(DEFAULT_AGENTS)).toBe(before);
    expect(second.configured).toBe(false);
  });

  test("selector groups known models and retains a saved model missing from the catalog", () => {
    const html = renderToStaticMarkup(
      <ModelSelector
        value="saved-old-model"
        onChange={() => {}}
        entry={{
          label: "Example",
          keyUrl: "",
          keyPrefix: "",
          models: ["basic-model", "advanced-model"],
          modelDetails: {
            "basic-model": {
              tier: "basic",
              input_price: 0.1,
              output_price: 0.2,
              cached_input_price: 0.01,
              source_url: "https://example.test/prices",
              verified_at: "2026-10-04",
            },
            "advanced-model": {
              tier: "advanced",
              input_price: 1,
              output_price: 2,
              cached_input_price: 0.1,
              source_url: "https://example.test/prices",
              verified_at: "2026-10-04",
            },
          },
        }}
      />,
    );
    expect(html).toContain("<optgroup");
    expect(html).toContain("saved-old-model");
    expect(html).toContain("advanced-model");
    expect(html).toContain("basic-model");
  });

  test("selector is disabled when provider has no API key", () => {
    const html = renderToStaticMarkup(
      <ModelSelector
        value=""
        disabled={true}
        onChange={() => {}}
        entry={{
          label: "Example",
          keyUrl: "",
          keyPrefix: "",
          models: ["model-a"],
        }}
      />,
    );
    expect(html).toContain("disabled");
    expect(html).toContain("cursor-not-allowed");
  });
});
