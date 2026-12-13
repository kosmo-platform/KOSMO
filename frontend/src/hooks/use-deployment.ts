import { useCallback, useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import {
  getProjectDeployment,
  confirmProjectDeployment,
  startRenderDeployment,
  type DeploymentStatus,
  type DeploymentStateResponse,
} from "@/lib/api/api";

const EMPTY_STATE: DeploymentStateResponse = {
  project_id: "",
  deployment: null,
  deploy_url: null,
  expected_urls: {},
};

export function useDeployment(projectId: string, options?: { enabled?: boolean }) {
  const qc = useQueryClient();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const queryKey = ["project_deployment", projectId, session?.user?.id];

  const isEnabled = (options?.enabled ?? true) && !!token && !!projectId;
  useEffect(() => {
    if (!isEnabled) return;
    function refreshDeployment(event: Event) {
      if ((event as CustomEvent<{ projectId?: string }>).detail?.projectId === projectId) {
        void qc.invalidateQueries({ queryKey: ["project_deployment", projectId] });
      }
    }
    window.addEventListener("kosmo:refresh-generated", refreshDeployment);
    return () => window.removeEventListener("kosmo:refresh-generated", refreshDeployment);
  }, [isEnabled, projectId, qc]);

  const { data } = useQuery({
    queryKey,
    enabled: isEnabled,
    staleTime: 60_000,
    refetchOnWindowFocus: "always",
    refetchInterval: (query) => {
      const current = query.state.data;
      const deployment = current?.deployment;
      if (!current?.render_connected || !deployment) {
        return false;
      }
      if (
        deployment.status === "failed" ||
        deployment.warning === "render_rate_limited" ||
        deployment.error === "render_rate_limited"
      ) {
        return false;
      }
      if (deployment.status === "awaiting_blueprint" || deployment.status === "deploying") {
        return 8_000;
      }
      return ["render_automatic", "render_tracked"].includes(deployment.provider) ? 45_000 : false;
    },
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

  const automaticMutation = useMutation({
    mutationFn: () => startRenderDeployment(token!, projectId),
    onSuccess: (res) => {
      qc.setQueryData(queryKey, (previous: DeploymentStateResponse | undefined) => ({
        ...(previous ?? EMPTY_STATE),
        deployment: res.deployment,
      }));
    },
    onSettled: () => qc.invalidateQueries({ queryKey }),
  });

  const openMutation = useMutation({
    mutationFn: async () => {
      return confirmProjectDeployment(token!, projectId, { status: "awaiting_blueprint" });
    },
    onSuccess: (res) => {
      qc.setQueryData(queryKey, (prev: DeploymentStateResponse | undefined) => ({
        ...(prev ?? EMPTY_STATE),
        deployment: res.deployment,
        deploy_url: res.deploy_url ?? prev?.deploy_url ?? null,
      }));
    },
    onSettled: () => qc.invalidateQueries({ queryKey }),
  });

  const confirmMutation = useMutation({
    mutationFn: async (urls: Record<string, string>) => {
      return confirmProjectDeployment(token!, projectId, { status: "live", urls });
    },
    onSuccess: (res) => {
      qc.setQueryData(queryKey, (prev: DeploymentStateResponse | undefined) => ({
        ...(prev ?? EMPTY_STATE),
        deployment: res.deployment,
        deploy_url: res.deploy_url ?? prev?.deploy_url ?? null,
      }));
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
    isOpening: openMutation.isPending || automaticMutation.isPending,
    isConfirming: confirmMutation.isPending,
    renderConnected: state.render_connected === true,
    startRender: automaticMutation.mutate,
    renderError: automaticMutation.error,
    openDeploy,
    confirmUrls,
    confirmError: confirmMutation.error as Error | null,
  } as const;
}
