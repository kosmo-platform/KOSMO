import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import {
  getProjectDeployment,
  confirmProjectDeployment,
  type DeploymentStatus,
  type DeploymentStateResponse,
} from "@/lib/api/api";

const EMPTY_STATE: DeploymentStateResponse = {
  project_id: "",
  deployment: null,
  deploy_url: null,
  expected_urls: {},
};

/**
 * Estado del despliegue Blueprint de Render (sin API key):
 * - `openDeploy`: marca `awaiting_blueprint` (el usuario abrió el 1-Click).
 * - `confirmUrls`: guarda las URLs tras completar el wizard → estado `live`.
 * Los pushes siguientes a GitHub re-despliegan solos en Render: no hay polling.
 */
export function useDeployment(projectId: string, options?: { enabled?: boolean }) {
  const qc = useQueryClient();
  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const isEnabled = (options?.enabled ?? true) && !!token && !!projectId;

  const { data } = useQuery({
    queryKey: ["project_deployment", projectId],
    enabled: isEnabled,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
    retry: (failureCount, error: any) => {
      const status = error?.status ?? error?.statusCode ?? error?.response?.status;
      if (status === 404 || status === 401 || status === 403) return false;
      return failureCount < 2;
    },
    queryFn: async (): Promise<DeploymentStateResponse> => {
      const res = await getProjectDeployment(token!, projectId);
      return { ...EMPTY_STATE, ...res };
    },
  });

  const state = data ?? EMPTY_STATE;

  const openMutation = useMutation({
    mutationFn: async () => {
      return confirmProjectDeployment(token!, projectId, { status: "awaiting_blueprint" });
    },
    onSuccess: (res) => {
      qc.setQueryData(
        ["project_deployment", projectId],
        (prev: DeploymentStateResponse | undefined) => ({
          ...(prev ?? EMPTY_STATE),
          deployment: res.deployment,
          deploy_url: res.deploy_url ?? prev?.deploy_url ?? null,
        }),
      );
    },
  });

  const confirmMutation = useMutation({
    mutationFn: async (urls: Record<string, string>) => {
      return confirmProjectDeployment(token!, projectId, { status: "live", urls });
    },
    onSuccess: (res) => {
      qc.setQueryData(
        ["project_deployment", projectId],
        (prev: DeploymentStateResponse | undefined) => ({
          ...(prev ?? EMPTY_STATE),
          deployment: res.deployment,
          deploy_url: res.deploy_url ?? prev?.deploy_url ?? null,
        }),
      );
    },
  });

  const openDeploy = useCallback(() => openMutation.mutateAsync(), [openMutation]);
  const confirmUrls = useCallback(
    (urls: Record<string, string>) => confirmMutation.mutate(urls),
    [confirmMutation],
  );

  return {
    deployment: state.deployment,
    deployUrl: state.deploy_url ?? null,
    expectedUrls: state.expected_urls ?? {},
    isOpening: openMutation.isPending,
    isConfirming: confirmMutation.isPending,
    openDeploy,
    confirmUrls,
    confirmError: confirmMutation.error as Error | null,
  } as const;
}
