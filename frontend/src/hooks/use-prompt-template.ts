import { useCallback, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { DEFAULT_PROMPTS } from "@/lib/constants";
import { apiClient } from "@/lib/api/client";
import type { AgentSlotKey } from "@/lib/types";

const BACKEND_SLOTS = new Set([
  "discovery.creator",
  "discovery.reviewer",
  "roadmap.creator",
  "roadmap.reviewer",
  "specs.creator",
  "specs.reviewer",
  "overview.creator",
  "overview.reviewer",
  "requirements.creator",
  "requirements.reviewer",
  "design.creator",
  "design.reviewer",
  "tasks.creator",
  "tasks.reviewer",
  "clarifier",
  "code",
]);

export function usePromptTemplate(scope: "global" | string, slot: AgentSlotKey) {
  const qc = useQueryClient();
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;
  const isBackendSlot = BACKEND_SLOTS.has(slot);
  const projectId = scope === "global" ? null : scope;
  const backendSlot = projectId ? `project_${projectId}.${slot}` : slot;
  const key = useMemo(() => ["prompt", user?.id, scope, slot], [user?.id, scope, slot]);

  // For backend-managed slots: load from backend agent_configs
  const { data: backendData } = useQuery({
    queryKey: ["agent_configs"],
    enabled: isBackendSlot && !!token,
    staleTime: 60_000,
    queryFn: async () => {
      const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      return apiClient.get<{ configs: Record<string, { system_prompt: string }> }>(
        `/agents/configs${query}`,
        token,
      );
    },
    initialData: { configs: {} },
  });

  const backendPrompt = isBackendSlot
    ? backendData?.configs?.[backendSlot]?.system_prompt
    : undefined;

  const fallback = DEFAULT_PROMPTS[slot] ?? "";

  const { data } = useQuery({
    queryKey: key,
    enabled: false,
    queryFn: async (): Promise<string> => backendPrompt ?? fallback,
  });

  const setContent = useCallback(
    async (next: string) => {
      qc.setQueryData(key, next);
      // For backend slots: persist to backend
      if (isBackendSlot && token) {
        try {
          await apiClient.patch(
            `/agents/configs/${encodeURIComponent(backendSlot)}`,
            { system_prompt: next },
            token,
          );
          qc.invalidateQueries({ queryKey: ["agent_configs"] });
        } catch {
          /* save failed silently — prompt stays in local state */
        }
      }
    },
    [qc, token, isBackendSlot, backendSlot, key],
  );

  return [data ?? backendPrompt ?? fallback, setContent] as const;
}
