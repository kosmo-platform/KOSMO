import { useEffect, useMemo, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./use-auth";
import { useCodeGen } from "./use-codegen";
import { useCodegenSettings } from "./use-codegen-settings";
import { apiClient } from "@/lib/api/client";
import {
  getProjectCodegenEligibility,
  type ProjectCodegenEligibility,
  type SpecCodegenEligibility,
} from "@/lib/api/api";

type DocRow = { doc_key: string; spec_id: string | null; generated: boolean };

export type ProjectSpecRef = { id: string; name: string; dependencies?: string[] };

/**
 * Estado de integridad del proyecto y elegibilidad de codegen (SSOT en el backend):
 * - `projectLocked`: hay un run de codegen activo en ESTE proyecto.
 * - `implementedSpecIds`: specs con doc `code` generado.
 * - `eligibility` / `getSpecEligibility(specId)`: autoridad frontera, cambios pendientes y bloqueos.
 * - `canWriteDoc(specId)`: espejo de las reglas de `codegen/lock.py` para deshabilitar UI.
 */
export function useProjectLock(projectId: string, specs: ProjectSpecRef[]) {
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const qc = useQueryClient();
  const codeGen = useCodeGen();
  const codegenSettings = useCodegenSettings();
  const lockDisabled = codegenSettings.lock_mode === "free";
  const projectRun = codeGen.runs.find((run) => run.projectId === projectId && run.isGenerating);
  const wasGeneratingRef = useRef(false);
  useEffect(() => {
    const isNow = Boolean(projectRun);
    if (wasGeneratingRef.current && !isNow && projectId) {
      void qc.invalidateQueries({ queryKey: ["project_documents_lock", projectId] });
      void qc.invalidateQueries({ queryKey: ["codegen_eligibility", projectId] });
      void qc.invalidateQueries({ queryKey: ["codegen_result"] });
    }
    wasGeneratingRef.current = isNow;
  }, [projectRun, projectId, qc]);
  useEffect(() => {
    const onRefresh = (ev: Event) => {
      const targetId = (ev as CustomEvent<{ projectId?: string }>)?.detail?.projectId;
      if (!targetId || targetId === projectId) {
        void qc.invalidateQueries({ queryKey: ["project_documents_lock", projectId] });
        void qc.invalidateQueries({ queryKey: ["codegen_eligibility", projectId] });
      }
    };
    window.addEventListener("kosmo:refresh-generated", onRefresh);
    return () => window.removeEventListener("kosmo:refresh-generated", onRefresh);
  }, [projectId, qc]);
  const { data } = useQuery({
    queryKey: ["project_documents_lock", projectId],
    enabled: !!token && !!projectId,
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: projectRun ? 10_000 : false,
    queryFn: async () => apiClient.get<DocRow[]>(`/projects/${projectId}/documents`, token),
  });
  const { data: eligibilityData } = useQuery({
    queryKey: ["codegen_eligibility", projectId],
    enabled: !!token && !!projectId,
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: projectRun ? 10_000 : false,
    queryFn: async () => getProjectCodegenEligibility(token!, projectId),
  });

  return useMemo(() => {
    const rows = data ?? [];
    const eligibility: ProjectCodegenEligibility | null = eligibilityData ?? null;
    const projectGenerating = Boolean(projectRun);
    const runningSpecId = projectRun?.specId ?? null;

    const implemented = new Set<string>(
      rows
        .filter((r) => r.doc_key === "code" && r.generated && r.spec_id)
        .map((r) => r.spec_id as string),
    );

    const upstreams = new Set<string>();
    if (runningSpecId) {
      const walk = (sid: string) => {
        if (upstreams.has(sid)) return;
        upstreams.add(sid);
        const spec = specs.find((s) => s.id === sid);
        for (const dep of spec?.dependencies ?? []) walk(dep);
      };
      walk(runningSpecId);
    }
    return {
      projectLocked: projectGenerating && !lockDisabled,
      runningSpecId,
      runningSpecName: specs.find((s) => s.id === runningSpecId)?.name ?? null,
      implementedSpecIds: implemented,
      eligibility,
      activeFrontierSpecId: eligibility?.active_frontier_spec_id ?? null,
      hasPendingFrontierChanges: eligibility?.has_pending_frontier_changes ?? false,
      getSpecEligibility: (specId: string | null | undefined): SpecCodegenEligibility | null =>
        specId ? (eligibility?.specs?.[specId] ?? null) : null,
      isImplemented: (specId: string) => implemented.has(specId),
      // Orden spec-por-spec (SSOT backend cuando eligibility cargó):
      specUnlocked: (specId: string) => {
        const specState = eligibility?.specs?.[specId];
        if (specState) return specState.role !== "locked_future";
        const idx = specs.findIndex((s) => s.id === specId);
        if (idx <= 0) return true;
        return specs.slice(0, idx).every((s) => implemented.has(s.id));
      },
      canWriteDoc: (specId: string | null) => {
        if (lockDisabled || !projectGenerating) return true;
        if (specId === null) return false; // documentos globales
        if (specId === runningSpecId) return false;
        if (upstreams.has(specId)) return false;
        if (implemented.has(specId)) return false;
        return true;
      },
    };
  }, [data, eligibilityData, specs, projectRun, lockDisabled]);
}
