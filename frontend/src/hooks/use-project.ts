/**
 * Hooks for project management.
 *
 * SCOPE ACTUAL: Perfiles y Proyectos
 *   - All write operations (create, update, delete) go through the FastAPI backend.
 *   - Read operations use listProjects from the backend API.
 */
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "./use-auth";
import { useLocal } from "./use-local";
import type { ProjectMeta, SpecRef, ProjectStatus } from "@/lib/types";
import {
  listProjects,
  createProject,
  updateProject,
  deleteProject,
  fetchSpecs,
  fetchDocuments,
} from "@/lib/api/api";

// ─── Projects ─────────────────────────────────────────────────────────────

export function useProjectsRaw() {
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;

  return useQuery({
    queryKey: ["projects", user?.id],
    enabled: !!user && !!token,
    staleTime: 0,
    queryFn: async (): Promise<ProjectMeta[]> => {
      const items = await listProjects(token!);
      return items.map((r) => ({
        id: r.id,
        name: r.name,
        description: r.description ?? "",
        contentLanguage: r.content_language ?? "es",
        status: (r.status as ProjectStatus) ?? "active",
        updatedAt: r.updated_at,
        cost: Number(r.cost) || 0,
        tokens: r.tokens || 0,
        specsCount: r.specs_count || 0,
        metadataLocked: Boolean(r.metadata_locked),
        tags: r.tags ?? [],
      }));
    },
  });
}

export function useVisibleProjects(): ProjectMeta[] {
  const { data } = useProjectsRaw();
  return data ?? [];
}

export function useProjectDisplayName(p: ProjectMeta) {
  return p.name;
}

export function useProjectById(projectId: string): ProjectMeta {
  const projects = useVisibleProjects();
  return (
    projects.find((p) => p.id === projectId) ?? {
      id: projectId,
      name: "",
      description: "",
      status: "active" as ProjectStatus,
      updatedAt: new Date().toISOString(),
      cost: 0,
      tokens: 0,
      specsCount: 0,
      tags: [],
    }
  );
}

export function useCreateProject() {
  const qc = useQueryClient();
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;

  return useMutation({
    mutationFn: async ({
      name,
      idea,
      contentLanguage,
    }: {
      name: string;
      idea: string;
      contentLanguage?: "es" | "en";
    }) => {
      if (!user || !token) throw new Error("not authenticated");
      const project = await createProject(token, {
        name,
        description: idea,
        content_language: contentLanguage ?? "es",
      });
      return project.id;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects", user?.id] }),
  });
}

export function useUpdateProject(projectId: string) {
  const qc = useQueryClient();
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;

  return useMutation({
    mutationFn: async (
      patch: Partial<{
        name: string;
        description: string;
        tags: string[];
        status: ProjectStatus;
        content_language: "es" | "en";
      }>,
    ) => {
      if (!token) throw new Error("not authenticated");
      await updateProject(token, projectId, patch);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["projects", user?.id] }),
  });
}

export function useDeletedProjects() {
  const qc = useQueryClient();
  const { user, session } = useAuth();
  const token = session?.access_token ?? null;

  const setDeleted = useCallback(
    async (next: string[]) => {
      if (!user || !token) return;
      if (next.length === 0) return;
      const last = next[next.length - 1];
      await deleteProject(token, last);
      qc.invalidateQueries({ queryKey: ["projects", user.id] });
    },
    [qc, user, token],
  );

  return [[] as string[], setDeleted] as const;
}

// ─── Specs (server data, with a shared local cache) ──

export function useProjectSpecs(_projectId: string) {
  const [specs, setSpecs] = useLocal<SpecRef[]>(`kosmo.mock.specs.${_projectId}`, []);
  const { session } = useAuth();
  const qc = useQueryClient();

  useEffect(() => {
    if (!session?.access_token || !_projectId) return;
    fetchSpecs(session.access_token, _projectId)
      .then((data) => {
        setSpecs(data);
      })
      .catch((err) => console.error("Failed to fetch specs:", err));
  }, [_projectId, session?.access_token, setSpecs]);

  useEffect(() => {
    const handleUpdate = (e: Event) => {
      const detail = (e as CustomEvent<{ projectId: string; specs?: SpecRef[] }>).detail;
      if (!detail || detail.projectId !== _projectId) return;
      void qc.invalidateQueries({ queryKey: ["projects"] });
      if (detail.specs) {
        setSpecs(detail.specs);
        return;
      }
      if (session?.access_token) {
        fetchSpecs(session.access_token, _projectId)
          .then(setSpecs)
          .catch((err) => console.error("Failed to refresh specs:", err));
      }
    };
    window.addEventListener("kosmo:specs_updated", handleUpdate);
    return () => window.removeEventListener("kosmo:specs_updated", handleUpdate);
  }, [_projectId, session?.access_token, setSpecs, qc]);

  const updateSpecs = useCallback(
    async (next: SpecRef[]) => {
      setSpecs(next);
    },
    [setSpecs],
  );

  return [specs, updateSpecs] as const;
}

import { clearProjectCodeGenState } from "./use-codegen";

// ─── Generated phases (mock data persistido localmente) ──

export function useGenerated(_projectId: string) {
  const [generated, setGenerated] = useLocal<Record<string, boolean>>(
    `kosmo.mock.generated.${_projectId}`,
    {},
  );
  const [isLoaded, setIsLoaded] = useState<boolean>(false);
  const { session } = useAuth();

  const refreshDocuments = useCallback(() => {
    if (!session?.access_token || !_projectId) return;
    fetchDocuments(session.access_token, _projectId)
      .then((docs) => {
        const next: Record<string, boolean> = {};
        let hasCode = false;
        if (docs && docs.length > 0) {
          docs.forEach((doc) => {
            if (doc.generated) {
              const key = doc.spec_id ? `${doc.spec_id}.${doc.doc_key}` : doc.doc_key;
              next[key] = true;
              if (doc.doc_key === "code") {
                hasCode = true;
              }
            }
          });
        }
        setGenerated(next);
        setIsLoaded(true);

        // Limpia runs terminados de este proyecto sin tocar generaciones activas.
        if (!hasCode) {
          clearProjectCodeGenState(_projectId);
        }
      })
      .catch((err) => {
        const status = (err as { status?: number })?.status;
        if (status === 423) {
          // Bloqueo temporal de lectura en modo blocking: conservar estado previo en UI.
          setIsLoaded(true);
          return;
        }
        console.error("Failed to fetch documents:", err);
        setIsLoaded(true);
      });
  }, [_projectId, session?.access_token, setGenerated]);

  useEffect(() => {
    refreshDocuments();
  }, [refreshDocuments]);

  useEffect(() => {
    const onRefresh = (ev: Event) => {
      const targetId = (ev as CustomEvent<{ projectId?: string }>)?.detail?.projectId;
      if (!targetId || targetId === _projectId) {
        refreshDocuments();
      }
    };
    window.addEventListener("kosmo:refresh-generated", onRefresh);
    return () => window.removeEventListener("kosmo:refresh-generated", onRefresh);
  }, [_projectId, refreshDocuments]);

  const updateGenerated = useCallback(
    (
      next: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>),
    ) => {
      setGenerated((prev) => {
        if (typeof next === "function") {
          return next(prev);
        }
        return { ...prev, ...next };
      });
    },
    [setGenerated],
  );

  return [generated, updateGenerated, { isLoaded }] as const;
}
