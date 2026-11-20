import { useCallback, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { useApiKeys } from "./use-api-keys";
import { apiClient } from "@/lib/api/client";
import type { GitRepoInfo, ProjectGithubConfig } from "@/lib/api/api";
import { getProjectGithub, saveProjectGithub, getGithubStatus } from "@/lib/api/api";

const LEGACY_REPO_KEY = (projectId: string) => `kosmo.project.${projectId}.git.repo`;
const LEGACY_BRANCH_KEY = (projectId: string) => `kosmo.project.${projectId}.git.branch`;
const LEGACY_EXTRA_KEYS = (projectId: string) => [
  `kosmo.project.${projectId}.git.synced`,
  `kosmo.project.${projectId}.git.last_commit`,
];

const EMPTY: ProjectGithubConfig = { repo_name: null, branch: "main", linked: false };

/** One-time migration: move a repo link from legacy localStorage into the DB. */
function migrateLegacyLink(token: string, projectId: string): Promise<ProjectGithubConfig> | null {
  if (typeof window === "undefined") return null;
  const rawRepo = localStorage.getItem(LEGACY_REPO_KEY(projectId));
  if (!rawRepo) return null;
  try {
    const repo = JSON.parse(rawRepo) as { full_name?: string };
    if (!repo.full_name) return null;
    const branch = localStorage.getItem(LEGACY_BRANCH_KEY(projectId)) || "main";
    return saveProjectGithub(token, projectId, { repo_name: repo.full_name, branch }).then(
      (config) => {
        localStorage.removeItem(LEGACY_REPO_KEY(projectId));
        localStorage.removeItem(LEGACY_BRANCH_KEY(projectId));
        for (const key of LEGACY_EXTRA_KEYS(projectId)) localStorage.removeItem(key);
        return config;
      },
    );
  } catch {
    return null;
  }
}

export function useProjectGithub(projectId: string) {
  const qc = useQueryClient();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const { keys, isLoading: keysLoading } = useApiKeys();
  const key = useMemo(() => ["project_github", projectId], [projectId]);

  // Sin initialData: `data` es undefined hasta que el GET responde — los consumidores
  // distinguen "cargando" de "confirmado sin repo" con `isLoading`.
  const { data, isLoading } = useQuery({
    queryKey: key,
    enabled: !!token && !!projectId,
    staleTime: 60_000,
    queryFn: async (): Promise<ProjectGithubConfig> => {
      const config = await getProjectGithub(token!, projectId);
      if (!config.linked) {
        const migrated = await migrateLegacyLink(token!, projectId);
        if (migrated) return migrated;
      }
      return config;
    },
  });

  const config = data ?? EMPTY;

  const { data: githubStatus, isLoading: githubStatusLoading } = useQuery({
    queryKey: ["github_status"],
    enabled: !!token,
    staleTime: 30_000,
    queryFn: () => getGithubStatus(token!),
  });

  const githubConnected = Boolean(githubStatus?.connected);
  const patConfigured = githubConnected;

  const linkRepo = useCallback(
    async (repoName: string): Promise<void> => {
      await saveProjectGithub(token!, projectId, { repo_name: repoName });
      qc.invalidateQueries({ queryKey: key });
      qc.invalidateQueries({ queryKey: ["project_deployment", projectId] });
    },
    [qc, token, projectId, key],
  );

  const unlinkRepo = useCallback(async (): Promise<void> => {
    await saveProjectGithub(token!, projectId, { repo_name: null });
    qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: ["project_deployment", projectId] });
  }, [qc, token, projectId, key]);

  const setBranch = useCallback(
    async (branch: string): Promise<void> => {
      await saveProjectGithub(token!, projectId, { branch });
      qc.invalidateQueries({ queryKey: key });
    },
    [qc, token, projectId, key],
  );

  const createAndLinkRepo = useCallback(
    async (body: { name: string; description?: string }): Promise<GitRepoInfo> => {
      const created = await apiClient.post<GitRepoInfo>(
        "/github/repos",
        { ...body, private: true },
        token,
      );
      await linkRepo(created.full_name);
      return created;
    },
    [token, linkRepo],
  );

  return {
    config,
    linked: config.linked,
    repoName: config.repo_name,
    branch: config.branch,
    githubConnected,
    githubUsername: githubStatus?.username ?? null,
    githubAvatarUrl: githubStatus?.avatar_url ?? null,
    patConfigured,
    isLoading: isLoading || githubStatusLoading,
    keysLoading,
    linkRepo,
    unlinkRepo,
    setBranch,
    createAndLinkRepo,
  } as const;
}
