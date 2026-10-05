import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { PROVIDERS } from "@/lib/constants";
import { fetchProviderCatalog } from "@/lib/api/api";
import type { ModelDetails, ProviderCatalog } from "@/lib/api/api";
import type { ProviderKey } from "@/lib/types";

export type CatalogEntry = {
  label: string;
  models?: string[];
  keyUrl: string;
  keyPrefix: string;
  isLlm?: boolean;
  defaultModel?: string;
  modelDetails?: Record<string, ModelDetails>;
};

function toCatalog(raw: ProviderCatalog) {
  const merged: Record<string, CatalogEntry> = { ...PROVIDERS };
  for (const [provider, entry] of Object.entries(raw ?? {})) {
    merged[provider] = {
      label: entry.label,
      models: entry.models ?? [],
      keyUrl: entry.key_url,
      keyPrefix: entry.key_prefix,
      isLlm: entry.is_llm ?? (provider !== "github" && (entry.models?.length ?? 0) > 0),
      defaultModel: entry.default_model,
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
    staleTime: Infinity,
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
  return (entry?.models?.length ?? 0) > 0;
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
