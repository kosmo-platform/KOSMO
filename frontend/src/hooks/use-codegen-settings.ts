import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchCodegenSettings, type CodegenSettings } from "@/lib/api/api";

export const DEFAULT_CODEGEN_SETTINGS: CodegenSettings = {
  retention: "delete",
  sync_github: true,
  level: "full",
  stack: "fastapi-react",
  strict_spec_order: true,
  lock_mode: "blocking",
  database_engine: "sqlite",
  technology_stack: {
    stack_id: "fastapi-react",
    display_name: "FastAPI + React (Vite)",
    frontend_runtime: "React 18 · Vite 5 · TypeScript · Tailwind 3",
    backend_runtime: "FastAPI · Python 3.12 · SQLAlchemy 2.x",
    database_engine: "sqlite",
    database_runtime: "SQLite · SQLAlchemy 2.0 · Alembic",
  },
  max_concurrent_runs_per_user: 2,
  execution_phases: [
    { phase_id: "queued", order: 0, requires_github_sync: false },
    { phase_id: "preparing", order: 1, requires_github_sync: false },
    { phase_id: "cloning", order: 1, requires_github_sync: false },
    { phase_id: "running", order: 2, requires_github_sync: false },
    { phase_id: "verifying", order: 3, requires_github_sync: false },
    { phase_id: "pushing", order: 4, requires_github_sync: true },
  ],
  default_steering_markdown: "",
};

let cachedCodegenSettings: CodegenSettings = DEFAULT_CODEGEN_SETTINGS;

export function getLatestCodegenSettings(): CodegenSettings {
  return cachedCodegenSettings;
}

/**
 * Política de generación del sistema (backend = fuente de verdad; GET /codegen/settings).
 * El frontend la usa para UX (stack objetivo, concurrencia, lock y pasos de ejecución);
 * la autoridad real la impone el preflight del backend en cada run.
 */
export function useCodegenSettings(): CodegenSettings {
  const { data } = useQuery({
    queryKey: ["codegen_settings"],
    staleTime: 30_000,
    refetchOnWindowFocus: true,
    queryFn: fetchCodegenSettings,
    placeholderData: DEFAULT_CODEGEN_SETTINGS,
  });

  const resolved = data ?? DEFAULT_CODEGEN_SETTINGS;

  useEffect(() => {
    cachedCodegenSettings = resolved;
  }, [resolved]);

  return resolved;
}
