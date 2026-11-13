import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import type { AgentSpec } from "@/lib/types";
import { useAuth } from "./use-auth";

export type TranslatorConfig = AgentSpec & { source?: "none" | "global" | "project" };

export function useTranslatorConfig(projectId?: string) {
  const { session } = useAuth();
  const qc = useQueryClient();
  const token = session?.access_token;
  const queryKey = ["translator_config", session?.user.id, projectId ?? "global"];
  const query = useQuery({
    queryKey,
    enabled: !!token,
    queryFn: async () => {
      const response = await apiClient.get<{ configs: Record<string, TranslatorConfig> }>(
        `/agents/configs${projectId ? `?project_id=${projectId}` : ""}`,
        token!,
      );
      return response.configs.translator;
    },
  });
  const save = useMutation({
    scope: { id: `translator:${session?.user.id}:${projectId ?? "global"}` },
    mutationFn: (config: AgentSpec) =>
      apiClient.put(
        `/agents/configs/${projectId ? `project_${projectId}.` : ""}translator`,
        config,
        token!,
      ),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["translator_config"] });
    },
  });
  return { ...query, save };
}
