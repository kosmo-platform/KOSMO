import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { getProjectDeployment, deployProject, type DeploymentStatus } from "@/lib/api/api";

const EMPTY: DeploymentStatus | null = null;

/** Estado del despliegue a Render del proyecto, con poll mientras esté en curso. */
export function useDeployment(projectId: string) {
  const qc = useQueryClient();
  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const { data } = useQuery({
    queryKey: ["project_deployment", projectId],
    enabled: !!token && !!projectId,
    initialData: EMPTY,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "deploying" || status === "created" ? 10_000 : false;
    },
    refetchOnWindowFocus: true,
    queryFn: async () => {
      const res = await getProjectDeployment(token!, projectId);
      return res.deployment;
    },
  });

  const deployMutation = useMutation({
    mutationFn: async () => {
      const res = await deployProject(token!, projectId);
      return res.deployment;
    },
    onSuccess: (deployment) => {
      qc.setQueryData(["project_deployment", projectId], deployment);
    },
  });

  const deploy = useCallback(() => deployMutation.mutate(), [deployMutation]);
  const redeploy = deploy;
  const deployment = data ?? EMPTY;

  return {
    deployment,
    isDeploying: deployMutation.isPending,
    deploy,
    redeploy,
    deployError: deployMutation.error as Error | null,
  } as const;
}
