import { useQuery } from "@tanstack/react-query";
import { fetchCodegenSettings, type CodegenSettings } from "@/lib/api/api";

export const DEFAULT_CODEGEN_SETTINGS: CodegenSettings = {
  retention: "keep",
  sync_github: true,
  level: "full",
  stack: "fastapi-react",
  strict_spec_order: true,
  lock_mode: "blocking",
};

/**
 * Política de generación del sistema (backend = fuente de verdad; GET /codegen/settings).
 * El frontend la usa SOLO para UX (banner de GitHub, texto informativo); la validación
 * real la impone el preflight del backend en cada run.
 */
export function useCodegenSettings(): CodegenSettings {
  const { data } = useQuery({
    queryKey: ["codegen_settings"],
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: true,
    queryFn: fetchCodegenSettings,
    initialData: DEFAULT_CODEGEN_SETTINGS,
  });

  return data ?? DEFAULT_CODEGEN_SETTINGS;
}
