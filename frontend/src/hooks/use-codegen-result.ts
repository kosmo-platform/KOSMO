import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { apiClient } from "@/lib/api/client";

interface CodegenResult {
  status: string;
  commit_sha?: string | null;
  repo_url?: string | null;
  warnings?: string[] | null;
  regeneration_status?: string | null;
  regeneration_error?: string | null;
}

/** El resultado durable pertenece a una spec y sobrevive al cierre del widget. */
export function useCodegenResult(
  projectId: string,
  specId: string | null,
  enabled: boolean,
  runStatus: string,
) {
  const { user, session } = useAuth();
  const qc = useQueryClient();
  const token = session?.access_token;
  useEffect(() => {
    if (enabled)
      void qc.invalidateQueries({ queryKey: ["codegen_result", user?.id, projectId, specId] });
  }, [enabled, runStatus, qc, user?.id, projectId, specId]);
  useEffect(() => {
    const onRefresh = (ev: Event) => {
      const targetId = (ev as CustomEvent<{ projectId?: string }>)?.detail?.projectId;
      if (!targetId || targetId === projectId) {
        void qc.invalidateQueries({ queryKey: ["codegen_result", user?.id, projectId, specId] });
      }
    };
    window.addEventListener("kosmo:refresh-generated", onRefresh);
    return () => window.removeEventListener("kosmo:refresh-generated", onRefresh);
  }, [qc, user?.id, projectId, specId]);
  return useQuery({
    queryKey: ["codegen_result", user?.id, projectId, specId],
    enabled: enabled && !!token && !!projectId,
    retry: false,
    queryFn: async (): Promise<CodegenResult | null> => {
      const query = specId ? `?spec_id=${encodeURIComponent(specId)}` : "";
      const doc = await apiClient.get<{ content: string; generated: boolean }>(
        `/projects/${projectId}/documents/code${query}`,
        token,
      );
      if (!doc.generated || !doc.content) return null;
      try {
        const value = JSON.parse(doc.content) as CodegenResult;
        return value?.status === "completed" || value?.status === "push_failed" ? value : null;
      } catch {
        return null;
      }
    },
  });
}
