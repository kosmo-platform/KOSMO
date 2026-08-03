/**
 * Hooks for project & workspace monitoring telemetry.
 * Connects directly to FastAPI backend /projects/{id}/monitoring endpoints.
 */
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { apiClient } from "@/lib/api/client";
import type { ProviderKey } from "@/lib/types";

export type TrendDay = {
  date: string;
  label: string;
  cost: number;
};

export type StageCostItem = {
  stage: string;
  cost: number;
  color: string;
};

export type AgentUsageItem = {
  role: string;
  stage: string;
  provider: ProviderKey;
  model: string;
  inputTokens: number;
  outputTokens: number;
  inputCost: number;
  outputCost: number;
  totalCost: number;
};

export type ProjectMonitoringData = {
  totalInputTokens: number;
  totalOutputTokens: number;
  totalCost: number;
  totalCostIn: number;
  totalCostOut: number;
  activeAgentsCount: number;
  modelsInUseCount: number;
  trend14d: TrendDay[];
  stageCosts: StageCostItem[];
  agentUsage: AgentUsageItem[];
  hasRealData: boolean;
};

export function useProjectMonitoring(projectId: string) {
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;

  return useQuery({
    queryKey: ["project-monitoring", projectId, user?.id],
    enabled: !!user && !!token && !!projectId,
    staleTime: 10_000,
    queryFn: async (): Promise<ProjectMonitoringData> => {
      return apiClient.get<ProjectMonitoringData>(
        `/projects/${projectId}/monitoring`,
        token!,
      );
    },
  });
}
