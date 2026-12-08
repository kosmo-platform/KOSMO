import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { PROVIDERS } from "@/lib/constants";
import { fetchProviderCatalog } from "@/lib/api/api";
import type { ModelDetails, ProviderCatalog } from "@/lib/api/api";
import type { ProviderKey } from "@/lib/types";

export type CatalogEntry = {
  label: string;
  models?: string[];
  opencodeModels?: string[];
  keyUrl: string;
  keyPrefix: string;
  isLlm?: boolean;
  defaultModel?: string;
  opencodeDefaultModel?: string;
  modelDetails?: Record<string, ModelDetails>;
};

function toCatalog(raw: ProviderCatalog) {
  const merged: Record<string, CatalogEntry> = { ...PROVIDERS };
  for (const [provider, entry] of Object.entries(raw ?? {})) {
    merged[provider] = {
      label: entry.label,
      models: entry.models ?? [],
      opencodeModels: entry.opencode_models,
      keyUrl: entry.key_url,
      keyPrefix: entry.key_prefix,
      isLlm: entry.is_llm ?? provider !== "github",
      defaultModel: entry.default_model,
      opencodeDefaultModel: entry.opencode_default_model,
      modelDetails: entry.model_details,
    };
  }
  return merged;
}

/**
 * Provider/model catalog served by the backend (single source of truth).
 * constants.ts PROVIDERS acts only as the loading fallback.
 */
export function useProviderCatalog(): Record<string, CatalogEntry> {
  const { data } = useQuery({
    queryKey: ["provider_catalog"],
    staleTime: 60_000,
    queryFn: fetchProviderCatalog,
    initialData: undefined,
  });

  return useMemo(() => toCatalog(data ?? {}), [data]);
}

/**
 * Determines whether a given provider is an AI/LLM provider (not a service integration like GitHub).
 */
export function isLlmProvider(
  provider: string,
  entry?: { models?: string[]; isLlm?: boolean },
): boolean {
  if (provider === "github") return false;
  if (entry?.isLlm !== undefined) return entry.isLlm;
  return provider !== "github";
}

/**
 * Returns only the keys of AI/LLM providers (filtering out integrations like GitHub).
 */
export function getModelProviderKeys(catalog: Record<string, CatalogEntry>): ProviderKey[] {
  return (Object.keys(catalog) as ProviderKey[]).filter((k) => isLlmProvider(k, catalog[k]));
}

export function modelsForProvider(
  catalog: Record<string, CatalogEntry>,
  provider: ProviderKey,
): string[] {
  if (provider === "github") return [];
  return catalog[provider]?.models ?? [];
}

/**
 * Returns the effective catalog entry for an agent slot.
 * For the OpenCode code generator slot, exposes only models dynamically verified as OpenCode-compatible.
 */
export function catalogEntryForSlot(
  catalog: Record<string, CatalogEntry>,
  provider: string,
  filterOpenCode?: boolean,
): CatalogEntry | undefined {
  const entry = catalog[provider];
  if (!entry || !filterOpenCode || entry.opencodeModels === undefined) {
    return entry;
  }
  return {
    ...entry,
    models: entry.opencodeModels,
    defaultModel: entry.opencodeDefaultModel ?? entry.opencodeModels[0] ?? "",
  };
}

/**
 * Checks whether a persisted model is missing from a loaded provider catalog (deprecated/retired).
 */
export function isCatalogModelUnavailable(
  catalog: Record<string, CatalogEntry>,
  provider: string,
  model?: string,
): boolean {
  const trimmedModel = (model || "").trim();
  const entry = catalog[provider];
  if (!trimmedModel || !entry?.models?.length) {
    return false;
  }
  return !entry.models.includes(trimmedModel);
}
