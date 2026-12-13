import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchProviderCatalog } from "@/lib/api/api";
import type { ModelDetails, ProviderCatalog } from "@/lib/api/api";
import type { ProviderKey } from "@/lib/types";

export type CatalogEntry = {
  label: string;
  models?: string[];
  opencodeModels?: string[];
  keyUrl: string;
  billingUrl?: string;
  keyPrefix: string;
  isLlm?: boolean;
  defaultModel?: string;
  smallModel?: string;
  opencodeDefaultModel?: string;
  modelDetails?: Record<string, ModelDetails>;
};

function toCatalog(raw?: ProviderCatalog): Record<string, CatalogEntry> {
  const catalog: Record<string, CatalogEntry> = {};
  for (const [provider, entry] of Object.entries(raw ?? {})) {
    catalog[provider] = {
      label: entry.label,
      models: entry.models ?? [],
      opencodeModels: entry.opencode_models,
      keyUrl: entry.key_url,
      billingUrl: entry.billing_url,
      keyPrefix: entry.key_prefix,
      isLlm: entry.is_llm ?? provider !== "github",
      defaultModel: entry.default_model,
      smallModel: entry.small_model,
      opencodeDefaultModel: entry.opencode_default_model,
      modelDetails: entry.model_details,
    };
  }
  return catalog;
}

/**
 * Provider/model catalog query with loading/error status,
 * strictly driven by GET /api/v1/providers/catalog as the single source of truth.
 */
export function useProviderCatalogState() {
  const query = useQuery({
    queryKey: ["provider_catalog"],
    staleTime: 60_000,
    queryFn: fetchProviderCatalog,
  });

  const catalog = useMemo(() => toCatalog(query.data), [query.data]);

  return {
    catalog,
    isLoading: query.isLoading,
    isError: query.isError,
    refetch: query.refetch,
  };
}

/**
 * Provider/model catalog served by the backend (single source of truth).
 */
export function useProviderCatalog(): Record<string, CatalogEntry> {
  return useProviderCatalogState().catalog;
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
