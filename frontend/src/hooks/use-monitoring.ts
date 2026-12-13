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
  canonicalStageId?: string;
  canonicalRoleId?: string;
  cost: number;
  color: string;
};

export type AgentUsageItem = {
  role: string;
  stage: string;
  canonicalStageId?: string;
  canonicalRoleId?: string;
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

export type WorkspaceTrendDay = {
  date: string;
  cost: number;
  tokens: number;
};

export type WorkspaceRoleCostItem = {
  role: string;
  cost: number;
  inputTokens: number;
  outputTokens: number;
  color: string;
};

export type WorkspaceProviderCostItem = {
  provider: string;
  cost: number;
  inputTokens: number;
  outputTokens: number;
};

export type WorkspaceProjectCostItem = {
  projectId: string;
  projectName: string;
  cost: number;
  inputTokens: number;
  outputTokens: number;
};

export type WorkspaceMonitoringData = {
  totalInputTokens: number;
  totalOutputTokens: number;
  totalCost: number;
  projectsWithUsageCount: number;
  activeAgentsCount: number;
  modelsInUseCount: number;
  trend30d: WorkspaceTrendDay[];
  roleCosts: WorkspaceRoleCostItem[];
  providerCosts: WorkspaceProviderCostItem[];
  projectCosts: WorkspaceProjectCostItem[];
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
      return apiClient.get<ProjectMonitoringData>(`/projects/${projectId}/monitoring`, token!);
    },
  });
}

export function useWorkspaceMonitoring() {
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;

  return useQuery({
    queryKey: ["workspace-monitoring", user?.id],
    enabled: !!user && !!token,
    staleTime: 10_000,
    queryFn: async (): Promise<WorkspaceMonitoringData> => {
      return apiClient.get<WorkspaceMonitoringData>("/monitoring", token!);
    },
  });
}
