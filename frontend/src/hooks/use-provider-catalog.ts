import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { PROVIDERS } from "@/lib/constants";
import { fetchProviderCatalog } from "@/lib/api/api";
import type { ProviderKey } from "@/lib/types";

type CatalogEntry = { label: string; models?: string[]; keyUrl: string; keyPrefix: string };

function toCatalog(
  raw: Record<string, { label: string; models: string[]; key_url: string; key_prefix: string }>,
) {
  const merged: Record<string, CatalogEntry> = { ...PROVIDERS };
  for (const [provider, entry] of Object.entries(raw ?? {})) {
    merged[provider] = {
      label: entry.label,
      models: entry.models ?? [],
      keyUrl: entry.key_url,
      keyPrefix: entry.key_prefix,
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

export function modelsForProvider(
  catalog: Record<string, CatalogEntry>,
  provider: ProviderKey,
): string[] {
  return catalog[provider]?.models ?? [];
}
