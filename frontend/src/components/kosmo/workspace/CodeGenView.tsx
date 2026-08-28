import { useState } from "react";
import {
  CheckCircle2,
  Globe,
  Sparkles,
  Terminal,
  Cpu,
  RefreshCw,
  Rocket,
  Bug,
  Send,
  FileWarning,
  Loader2,
  FolderTree,
  ExternalLink,
  Layers,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useCodeGen, MOCK_GENERATION_DURATION_SECONDS } from "@/hooks/use-codegen";

export function CodeGenView({
  projectId,
  specId,
  specName,
  projectName = "Proyecto",
  onGenerated,
}: {
  projectId: string;
  specId: string | null;
  specName: string | null;
  projectName?: string;
  onGenerated?: () => void;
}) {
  const {
    isGenerating,
    progress,
    activeStepTitle,
    status,
    previewUrl: genPreviewUrl,
    backendUrl: genBackendUrl,
    startGeneration,
    openWidget,
    openDetailModal,
  } = useCodeGen();

  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [backendUrl, setBackendUrl] = useState<string | null>(null);
  const [repairMessage, setRepairMessage] = useState("");
  const [repairing, setRepairing] = useState(false);
  const [repairLog, setRepairLog] = useState<string[]>([]);
  const [diagnostics, setDiagnostics] = useState<{ stdout: string; stderr: string } | null>(null);
  const [targetDir, setTargetDir] = useState<string>(() => {
    try {
      return localStorage.getItem(`kosmo.project.${projectId}.target_dir`) || "";
    } catch {
      return "";
    }
  });

  const handleTargetDirChange = (val: string) => {
    setTargetDir(val);
    try {
      localStorage.setItem(`kosmo.project.${projectId}.target_dir`, val);
    } catch {}
  };

  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const handleStartGenerate = () => {
    startGeneration({
      projectId,
      projectName,
      specId,
      specName,
      durationSeconds: MOCK_GENERATION_DURATION_SECONDS,
      onDone: () => {
        setPreviewUrl("http://localhost:5173");
        setBackendUrl("http://localhost:8000/docs");
        onGenerated?.();
      },
    });
  };

  return (
    <div className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden space-y-6">
      {/* Top Header */}
      <div className="flex items-center justify-between border-b border-border px-6 py-4 bg-muted/20">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-100 dark:bg-violet-950/80 text-violet-600 dark:text-violet-400">
            <Terminal className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-foreground">
                Generación de Código (Sandbox Local)
              </h2>
              {isGenerating && (
                <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 dark:bg-violet-950/80 px-2 py-0.5 text-[10px] font-semibold text-violet-700 dark:text-violet-300">
                  <Loader2 className="h-3 w-3 animate-spin" /> {progress}%
                </span>
              )}
            </div>
            {specName && (
              <p className="text-[11px] text-muted-foreground">Módulo activo: {specName}</p>
            )}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={handleStartGenerate}
            disabled={isGenerating}
            title="Generar código en segundo plano"
            className="inline-flex items-center gap-1.5 rounded-xl border border-violet-300 dark:border-violet-800 bg-violet-50/90 dark:bg-violet-950/80 px-3.5 py-2 text-xs font-semibold text-violet-700 dark:text-violet-300 shadow-2xs hover:bg-violet-100 dark:hover:bg-violet-900 transition-all cursor-pointer disabled:opacity-50"
          >
            {isGenerating ? (
              <RefreshCw className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />
            )}
            <span>{isGenerating ? "Generando en segundo plano…" : "Generar Código"}</span>
          </button>
        </div>
      </div>

      <div className="px-6 pb-6 space-y-6">
        {/* Active Generation Live Status Banner (if generating in background) */}
        {isGenerating && (
          <div className="rounded-2xl border border-violet-200 dark:border-violet-900/60 bg-violet-50/60 dark:bg-violet-950/30 p-5 space-y-3 shadow-sm animate-in fade-in">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <Loader2 className="h-4 w-4 text-violet-600 dark:text-violet-400 animate-spin" />
                <span className="text-xs font-bold text-violet-900 dark:text-violet-200">
                  Generación activa en segundo plano ({progress}%)
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={openWidget}
                  className="inline-flex items-center gap-1 text-xs font-medium text-violet-700 dark:text-violet-300 hover:underline cursor-pointer"
                >
                  Abrir widget flotante
                </button>
                <span className="text-violet-300">·</span>
                <button
                  onClick={openDetailModal}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-violet-800 dark:text-violet-200 hover:underline cursor-pointer"
                >
                  <Terminal className="h-3 w-3" /> Ver logs detallados
                </button>
              </div>
            </div>

            <div className="h-2 w-full rounded-full bg-violet-200/60 dark:bg-violet-900/40 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-violet-500 to-indigo-600 transition-all duration-300 rounded-full"
                style={{ width: `${progress}%` }}
              />
            </div>
            <p className="text-[11px] text-violet-700 dark:text-violet-300/90 font-mono truncate">
              {activeStepTitle || "Sintetizando estructura y validando tipos..."}
            </p>
          </div>
        )}

        {/* Completed Output Card */}
        {status === "completed" && (
          <div className="rounded-2xl border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/50 dark:bg-emerald-950/20 p-5 shadow-sm space-y-4">
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-center gap-3">
                <div className="grid h-10 w-10 place-items-center rounded-xl bg-emerald-100 text-emerald-600 dark:bg-emerald-900 dark:text-emerald-300">
                  <CheckCircle2 className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-emerald-900 dark:text-emerald-200">
                    ¡Código generado y desplegado en sandbox local!
                  </h3>
                  <p className="text-xs text-emerald-700 dark:text-emerald-400 mt-0.5">
                    El backend FastAPI y la interfaz React están listos para ser probados.
                  </p>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-3 border-t border-emerald-200/50">
              <a
                href="http://localhost:5173"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-2xs hover:bg-indigo-700 transition-colors"
              >
                <ExternalLink className="h-3.5 w-3.5" /> Abrir Frontend (localhost:5173)
              </a>
              <a
                href="http://localhost:8000/docs"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-xs font-medium text-foreground hover:bg-accent transition-colors"
              >
                <FileWarning className="h-3.5 w-3.5 text-violet-500" /> Swagger API (localhost:8000)
              </a>
              <button
                onClick={openDetailModal}
                className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
              >
                <Terminal className="h-3.5 w-3.5" /> Inspeccionar Terminal y Archivos
              </button>
            </div>
          </div>
        )}

        {/* Configuration Path */}
        <div className="rounded-2xl border border-border bg-muted/20 p-5 space-y-2">
          <label className="block text-xs font-bold text-foreground flex items-center gap-2">
            <FolderTree className="h-3.5 w-3.5 text-violet-500" /> Carpeta de Destino Local para el
            Código:
          </label>
          <input
            type="text"
            value={targetDir}
            onChange={(e) => handleTargetDirChange(e.target.value)}
            placeholder="Ej: F:\MiCarpetaLocal\CodigoGenerado (Dejar en blanco para guardar en /generated_projects del proyecto)"
            className="w-full px-3.5 py-2.5 text-xs font-mono rounded-xl border border-border bg-background text-foreground focus:outline-none focus:ring-2 focus:ring-violet-500 shadow-2xs"
          />
          <p className="text-[11px] text-muted-foreground">
            Los archivos del proyecto (backend, frontend, docs) se escribirán y persistirán
            directamente en esta ruta de tu disco local.
          </p>
        </div>

        {/* Tech Stack Specs */}
        <div className="rounded-2xl border border-border bg-card p-5">
          <div className="flex items-start gap-4">
            <div className="grid h-11 w-11 place-items-center rounded-xl bg-violet-100 dark:bg-violet-950/80 text-violet-600 dark:text-violet-400">
              <Cpu className="h-5 w-5" />
            </div>
            <div className="flex-1 min-w-0">
              <h3 className="text-sm font-bold text-foreground">Stack de Generación Autónomo</h3>
              <p className="mt-1 text-xs text-muted-foreground max-w-xl">
                El agente de código lee las especificaciones formales (
                <span className="font-medium text-foreground">requirements.md</span> y{" "}
                <span className="font-medium text-foreground">design.md</span>) y genera la solución
                full-stack en segundo plano sin bloquear tu navegación.
              </p>
              <div className="mt-4 grid gap-3 md:grid-cols-3">
                <div className="rounded-xl border border-border bg-muted/30 p-3.5">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                    Frontend
                  </div>
                  <div className="mt-1 text-xs font-semibold text-foreground">
                    React · Vite · TypeScript · Tailwind v4
                  </div>
                </div>
                <div className="rounded-xl border border-border bg-muted/30 p-3.5">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                    Backend
                  </div>
                  <div className="mt-1 text-xs font-semibold text-foreground">
                    FastAPI · Python · SQLAlchemy
                  </div>
                </div>
                <div className="rounded-xl border border-border bg-muted/30 p-3.5">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                    Base de Datos
                  </div>
                  <div className="mt-1 text-xs font-semibold text-foreground">
                    SQLite Sandbox (aiosqlite)
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-between pt-4 border-t border-border flex-wrap gap-3">
          <div className="text-xs text-muted-foreground max-w-md">
            Puedes cambiar de pestaña o editar requerimientos mientras se sintetiza el código. El
            widget flotante te notificará cuando esté listo.
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={handleStartGenerate}
              disabled={isGenerating}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer transition-all"
            >
              <Sparkles className="h-4 w-4" />
              <span>{isGenerating ? "Generando en fondo..." : "Iniciar Generación"}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
