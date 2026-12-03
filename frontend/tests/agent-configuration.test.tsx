import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { DEFAULT_AGENTS, DEFAULT_KEYS } from "../src/lib/constants";
import { mergeBackendToAgents } from "../src/hooks/use-agents";
import { catalogEntryForSlot } from "../src/hooks/use-provider-catalog";
import { ModelSelector } from "../src/components/kosmo/agents/ModelSelector";
import { ProviderPricingCatalog } from "../src/components/kosmo/agents/ProviderPricingCatalog";

function configuredSlots() {
  const stages = ["discovery", "roadmap", "specs", "overview", "requirements", "design", "tasks"];
  return Object.fromEntries(
    [
      "code",
      "clarifier",
      "chat",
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

  test("selector renders pricing rates for selected catalog model", () => {
    const html = renderToStaticMarkup(
      <ModelSelector
        value="advanced-model"
        onChange={() => {}}
        entry={{
          label: "Example",
          keyUrl: "",
          keyPrefix: "",
          models: ["advanced-model"],
          modelDetails: {
            "advanced-model": {
              is_reasoning: true,
              input_price: 1.5,
              output_price: 6,
              cached_input_price: 0.15,
              long_context_threshold: 200000,
              source_url: "https://example.test/prices",
              verified_at: "2026-11-19",
            },
          },
        }}
      />,
    );
    expect(html).toContain("$1.50");
    expect(html).toContain("$6.00");
    expect(html).toContain("$0.15");
    expect(html).toContain("200");
  });

  test("selector resolves case-insensitive model details and long-context pricing", () => {
    const html = renderToStaticMarkup(
      <ModelSelector
        value="GEMINI-2.5-PRO"
        onChange={() => {}}
        entry={{
          label: "Google",
          keyUrl: "",
          keyPrefix: "",
          models: ["gemini-2.5-pro"],
          modelDetails: {
            "gemini-2.5-pro": {
              is_reasoning: true,
              input_price: 1.25,
              output_price: 10,
              long_context_threshold: 200000,
              long_input_price: 2.5,
              long_output_price: 15,
            },
          },
        }}
      />,
    );
    expect(html).toContain("$1.25");
    expect(html).toContain("$2.50");
    expect(html).toContain("$15.00");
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

  test("pricing catalog renders per-model table rates across providers", () => {
    const html = renderToStaticMarkup(
      <ProviderPricingCatalog
        entries={{
          openai: {
            label: "OpenAI",
            keyUrl: "",
            keyPrefix: "sk-",
            models: ["gpt-5.4"],
            modelDetails: {
              "gpt-5.4": {
                input_price: 2.5,
                output_price: 15,
                cached_input_price: 0.25,
                is_reasoning: true,
              },
            },
          },
        }}
        singleProvider
      />,
    );
    expect(html).toContain("gpt-5.4");
    expect(html).toContain("$2.50");
    expect(html).toContain("$15.00");
    expect(html).toContain("$0.25");
    expect(html).toContain("<table");
    expect(html).not.toContain("input_price_usd_1m");
  });

  test("catalogEntryForSlot restricts code slot to OpenCode models while preserving full catalog for LangChain", () => {
    const catalog = {
      openai: {
        label: "OpenAI",
        keyUrl: "",
        keyPrefix: "sk-",
        models: ["gpt-5-chat-latest", "gpt-5.4"],
        defaultModel: "gpt-5-chat-latest",
        opencodeModels: ["gpt-5.4"],
        opencodeDefaultModel: "gpt-5.4",
      },
    };
    const langchainEntry = catalogEntryForSlot(catalog, "openai", false);
    expect(langchainEntry?.models).toEqual(["gpt-5-chat-latest", "gpt-5.4"]);
    expect(langchainEntry?.defaultModel).toBe("gpt-5-chat-latest");

    const opencodeEntry = catalogEntryForSlot(catalog, "openai", true);
    expect(opencodeEntry?.models).toEqual(["gpt-5.4"]);
    expect(opencodeEntry?.defaultModel).toBe("gpt-5.4");
  });
});
