import { useCallback, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { apiClient } from "@/lib/api/client";
import { DEFAULT_AGENTS } from "@/lib/constants";
import type { AgentsConfig, AgentSlotKey, ProviderKey, ApiKeys } from "@/lib/types";
import { useApiKeys } from "./use-api-keys";
import {
  getLatestSddWorkflowCatalog,
  getRequiredReadinessSlotKeys,
  useSddWorkflowCatalog,
} from "./use-sdd-workflow-catalog";

type BackendConfig = { provider: string; model: string; system_prompt: string };

function getCachedAgentConfigs(
  userId?: string,
  projectId?: string,
): { configs: Record<string, BackendConfig> } | undefined {
  if (typeof window === "undefined" || !userId) return undefined;
  try {
    const storageKey = projectId
      ? `kosmo_agent_configs_${userId}_${projectId}`
      : `kosmo_agent_configs_${userId}`;
    const raw = localStorage.getItem(storageKey);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && Object.keys(parsed).length > 0) {
        return { configs: parsed };
      }
    }
  } catch {}
  return undefined;
}

function setCachedAgentConfigs(
  userId: string,
  configs: Record<string, BackendConfig>,
  projectId?: string,
) {
  if (typeof window === "undefined" || !userId) return;
  try {
    const storageKey = projectId
      ? `kosmo_agent_configs_${userId}_${projectId}`
      : `kosmo_agent_configs_${userId}`;
    localStorage.setItem(storageKey, JSON.stringify(configs));
  } catch {}
}

export function useAgentPrefs() {
  const qc = useQueryClient();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const userId = session?.user?.id;
  const { keys } = useApiKeys();
  const sddCatalog = useSddWorkflowCatalog();

  // Load agent configs from backend with instant cache hydration
  const { data: backendData, isLoading } = useQuery({
    queryKey: ["agent_configs", userId],
    enabled: !!token,
    staleTime: 60_000,
    queryFn: async () => {
      const res = await apiClient.get<{ configs: Record<string, BackendConfig> }>(
        "/agents/configs",
        token,
      );
      if (userId && res?.configs) {
        setCachedAgentConfigs(userId, res.configs);
      }
      return res;
    },
    initialData: () => getCachedAgentConfigs(userId),
    initialDataUpdatedAt: 0,
  });

  // Derive AgentsConfig reactively from backend data and canonical SDD readiness slots
  const agents = useMemo<AgentsConfig>(() => {
    const requiredSlots = getRequiredReadinessSlotKeys(sddCatalog);
    return mergeBackendToAgents(backendData?.configs ?? {}, keys, requiredSlots);
  }, [backendData, keys, sddCatalog]);

  const setPrefs = useCallback(
    async (next: AgentsConfig) => {
      const queryKey = ["agent_configs", userId];
      const nextBackendConfigs = agentsToBackendConfigs(next);

      // 1. Optimistic: update cache immediately so UI reacts instantly
      qc.setQueryData(queryKey, nextBackendConfigs);
      if (userId) {
        setCachedAgentConfigs(userId, nextBackendConfigs.configs);
      }

      // 2. Sync changed slots to backend
      if (token) {
        try {
          const slotUpdates = getChangedSlots(agents, next);
          for (const slotKey of slotUpdates) {
            const spec = getSpecBySlotKey(next, slotKey);
            if (spec) {
              await apiClient.put(
                `/agents/configs/${slotKey}`,
                { provider: spec.provider, model: spec.model },
                token,
              );
            }
          }
          // Re-fetch to confirm server state (existing projects keep their own snapshot)
          qc.invalidateQueries({ queryKey });
        } catch {
          /* sync failed; next fetch will restore correct state */
        }
      }
    },
    [qc, userId, token, agents],
  );

  return [agents, setPrefs, isLoading] as const;
}

export function useProjectAgents(projectId: string) {
  const qc = useQueryClient();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const userId = session?.user?.id;
  const { keys } = useApiKeys();
  const key = useMemo(() => ["project_agents", userId, projectId], [userId, projectId]);

  const { data: backendData, isLoading } = useQuery({
    queryKey: key,
    enabled: !!token && !!projectId,
    staleTime: 60_000,
    queryFn: async () => {
      const res = await apiClient.get<{ configs: Record<string, BackendConfig> }>(
        `/agents/configs?project_id=${projectId}`,
        token,
      );
      if (userId && res?.configs) {
        setCachedAgentConfigs(userId, res.configs, projectId);
      }
      return res;
    },
    initialData: () => getCachedAgentConfigs(userId, projectId),
    initialDataUpdatedAt: 0,
  });

  const agents = useMemo<AgentsConfig>(() => {
    return mergeBackendToAgents(backendData?.configs ?? {}, keys);
  }, [backendData, keys]);

  const setAgents = useCallback(
    async (next: AgentsConfig) => {
      const nextBackendConfigs = agentsToBackendConfigs(next);
      qc.setQueryData(key, nextBackendConfigs);
      if (userId) {
        setCachedAgentConfigs(userId, nextBackendConfigs.configs, projectId);
      }

      if (token && projectId) {
        try {
          const slotUpdates = getChangedSlots(agents, next);
          for (const slotKey of slotUpdates) {
            const spec = getSpecBySlotKey(next, slotKey);
            if (spec) {
              await apiClient.put(
                `/agents/configs/project_${projectId}.${slotKey}`,
                { provider: spec.provider, model: spec.model },
                token,
              );
            }
          }
          qc.invalidateQueries({ queryKey: key });
        } catch {
          /* sync failed */
        }
      }
    },
    [qc, projectId, token, agents, key, userId],
  );

  return [agents, setAgents, isLoading] as const;
}

// ── Helpers ──────────────────────────────────────────────────────

export function mergeBackendToAgents(
  configs: Record<string, BackendConfig>,
  keys: ApiKeys,
  requiredReadinessSlots?: string[],
): AgentsConfig {
  const result = structuredClone(DEFAULT_AGENTS);
  let hasAny = false;
  let allHaveKeys = true;
  const requiredSlots =
    requiredReadinessSlots ?? getRequiredReadinessSlotKeys(getLatestSddWorkflowCatalog());

  for (const [slotKey, cfg] of Object.entries(configs)) {
    // The optional translator does not determine whether SDD/code agents are ready.
    if (slotKey === "translator") continue;
    if (!cfg?.provider || cfg.provider === "github") continue;
    if (!cfg?.model && slotKey !== "code") continue;
    hasAny = true;
    if (requiredSlots.includes(slotKey) && !keys[cfg.provider as keyof ApiKeys]) {
      allHaveKeys = false;
    }

    if (slotKey === "clarifier") {
      result.clarifier = { provider: cfg.provider as ProviderKey, model: cfg.model };
    } else if (slotKey === "chat") {
      result.chat = { provider: cfg.provider as ProviderKey, model: cfg.model };
    } else if (slotKey === "code") {
      result.code = { provider: cfg.provider as ProviderKey, model: cfg.model };
    } else {
      const parts = slotKey.split(".");
      if (parts.length === 2) {
        const [stage, which] = parts as [string, "creator" | "reviewer"];
        if (stage in result) {
          const stageAgents = result[stage as keyof typeof result];
          if (typeof stageAgents === "object" && stageAgents && which in stageAgents) {
            (stageAgents as Record<string, { provider: string; model: string }>)[which] = {
              provider: cfg.provider as ProviderKey,
              model: cfg.model,
            };
          }
        }
      }
    }
  }

  result.configured =
    hasAny &&
    allHaveKeys &&
    requiredSlots.every((slotKey) => {
      const spec = getSpecBySlotKey(result, slotKey as AgentSlotKey);
      return Boolean(spec?.provider && spec?.model);
    });
  return result;
}

function getSpecBySlotKey(
  agents: AgentsConfig,
  slotKey: AgentSlotKey,
): { provider: ProviderKey; model: string } | null {
  if (slotKey === "clarifier") return agents.clarifier;
  if (slotKey === "chat") return agents.chat;
  if (slotKey === "code") return agents.code;
  const parts = slotKey.split(".");
  if (parts.length === 2) {
    const [stage, which] = parts as [string, "creator" | "reviewer"];
    if (stage in agents) {
      const stageAgents = agents[stage as keyof typeof agents];
      if (typeof stageAgents === "object" && stageAgents && which in stageAgents) {
        return (stageAgents as Record<string, { provider: string; model: string }>)[which] as {
          provider: ProviderKey;
          model: string;
        };
      }
    }
  }
  return null;
}

function getChangedSlots(before: AgentsConfig, after: AgentsConfig): AgentSlotKey[] {
  const changed: AgentSlotKey[] = [];
  const stages = [
    "discovery",
    "roadmap",
    "specs",
    "overview",
    "requirements",
    "design",
    "tasks",
  ] as const;
  const whiches = ["creator", "reviewer"] as const;

  for (const [key, get] of [
    ["clarifier", (a: AgentsConfig) => a.clarifier] as const,
    ["chat", (a: AgentsConfig) => a.chat] as const,
    ["code", (a: AgentsConfig) => a.code] as const,
    ...stages.flatMap((stage) =>
      whiches.map((which) => [`${stage}.${which}`, (a: AgentsConfig) => a[stage][which]] as const),
    ),
  ]) {
    const sk = key as AgentSlotKey;
    const beforeSpec = get(before);
    const afterSpec = get(after);
    if (beforeSpec.provider !== afterSpec.provider || beforeSpec.model !== afterSpec.model) {
      changed.push(sk);
    }
  }

  return changed;
}

function agentsToBackendConfigs(agents: AgentsConfig): { configs: Record<string, BackendConfig> } {
  const configs: Record<string, BackendConfig> = {};
  const stages = [
    "discovery",
    "roadmap",
    "specs",
    "overview",
    "requirements",
    "design",
    "tasks",
  ] as const;
  const whiches = ["creator", "reviewer"] as const;

  if (agents.clarifier.provider) {
    configs.clarifier = {
      provider: agents.clarifier.provider,
      model: agents.clarifier.model,
      system_prompt: "",
    };
  }
  if (agents.chat.provider) {
    configs.chat = {
      provider: agents.chat.provider,
      model: agents.chat.model,
      system_prompt: "",
    };
  }
  if (agents.code.provider) {
    configs.code = {
      provider: agents.code.provider,
      model: agents.code.model,
      system_prompt: "",
    };
  }

  for (const stage of stages) {
    for (const which of whiches) {
      const spec = agents[stage][which];
      if (spec.provider) {
        configs[`${stage}.${which}`] = {
          provider: spec.provider,
          model: spec.model,
          system_prompt: "",
        };
      }
    }
  }

  return { configs };
}
