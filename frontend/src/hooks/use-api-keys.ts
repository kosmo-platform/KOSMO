import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { apiClient } from "@/lib/api/client";
import { DEFAULT_KEYS } from "@/lib/constants";
import type { ApiKeys, ProviderKey } from "@/lib/types";

type TestResult = { ok: boolean; provider: string; error?: string | null };
const QUERY_KEY = ["api_keys"] as const;
const syncedCatalogUsers = new Set<string>();

function getCachedKeys(userId?: string): ApiKeys {
  if (typeof window === "undefined" || !userId) return DEFAULT_KEYS;
  try {
    const raw = localStorage.getItem(`kosmo_keys_cache_${userId}`);
    if (raw) {
      return { ...DEFAULT_KEYS, ...JSON.parse(raw) };
    }
  } catch {}
  return DEFAULT_KEYS;
}

function setCachedKeys(userId: string, keys: ApiKeys) {
  if (typeof window === "undefined" || !userId) return;
  try {
    localStorage.setItem(`kosmo_keys_cache_${userId}`, JSON.stringify(keys));
  } catch {}
}

export function useApiKeys() {
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const qc = useQueryClient();
  const userId = session?.user?.id;

  const { data, isLoading } = useQuery({
    queryKey: [QUERY_KEY[0], userId],
    enabled: !!token,
    queryFn: async (): Promise<ApiKeys> => {
      const res = await apiClient.get<{ keys: ApiKeys }>("/auth/me/api-keys", token);
      const next = { ...DEFAULT_KEYS, ...res.keys };
      if (userId) {
        setCachedKeys(userId, next);
        if (!syncedCatalogUsers.has(userId) && Object.values(next).some(Boolean)) {
          syncedCatalogUsers.add(userId);
          qc.invalidateQueries({ queryKey: ["provider_catalog"] });
          // Refresca nuevamente tras unos segundos por si get_keys disparó sync asíncrono por TTL vencido.
          if (typeof window !== "undefined") {
            window.setTimeout(() => {
              qc.invalidateQueries({ queryKey: ["provider_catalog"] });
            }, 3000);
          }
        }
      }
      return next;
    },
    initialData: () => getCachedKeys(userId),
  });

  const saveKey = useCallback(
    async (provider: ProviderKey | "render", key: string): Promise<ApiKeys> => {
      const res = await apiClient.put<{ keys: ApiKeys }>(
        "/auth/me/api-keys",
        { provider, key },
        token,
      );
      const next = { ...DEFAULT_KEYS, ...res.keys };
      qc.setQueryData([QUERY_KEY[0], userId], next);
      if (userId) {
        setCachedKeys(userId, next);
      }
      // Invalidate agent configs and provider catalog so UI reflects any auto-completed changes & fresh models
      qc.invalidateQueries({ queryKey: ["agent_configs"] });
      qc.invalidateQueries({ queryKey: ["project_agents"] });
      qc.invalidateQueries({ queryKey: ["provider_catalog"] });
      return next;
    },
    [token, qc, userId],
  );

  const deleteKey = useCallback(
    async (provider: ProviderKey | "render"): Promise<ApiKeys> => {
      const res = await apiClient.delete<{ keys: ApiKeys; provider: string }>(
        `/auth/me/api-keys/${provider}`,
        token,
      );
      const next = { ...DEFAULT_KEYS, ...res.keys };
      qc.setQueryData([QUERY_KEY[0], userId], next);
      if (userId) {
        setCachedKeys(userId, next);
      }
      // Invalidate agent configs so UI reflects any deleted dependencies
      qc.invalidateQueries({ queryKey: ["agent_configs"] });
      qc.invalidateQueries({ queryKey: ["project_agents"] });
      return next;
    },
    [token, qc, userId],
  );

  const testKey = useCallback(
    async (provider: ProviderKey, key?: string): Promise<TestResult> => {
      let res: TestResult;
      if (key !== undefined) {
        res = await apiClient.post<TestResult>("/auth/me/api-keys/test", { provider, key }, token);
      } else {
        res = await apiClient.post<TestResult>(`/auth/me/api-keys/${provider}/test`, {}, token);
      }
      if (res.ok) {
        qc.invalidateQueries({ queryKey: ["provider_catalog"] });
      }
      return res;
    },
    [token, qc],
  );

  const revealKey = useCallback(
    async (provider: ProviderKey): Promise<{ provider: string; key: string }> => {
      return apiClient.post<{ provider: string; key: string }>(
        `/auth/me/api-keys/${provider}/reveal`,
        { confirm: true },
        token,
      );
    },
    [token],
  );

  return {
    keys: data ?? DEFAULT_KEYS,
    isLoading,
    saveKey,
    deleteKey,
    testKey,
    revealKey,
  } as const;
}
