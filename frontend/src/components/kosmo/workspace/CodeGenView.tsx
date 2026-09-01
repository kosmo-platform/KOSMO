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
  ExternalLink,
  Layers,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useCodeGen } from "@/hooks/use-codegen";
import { useCodegenSettings } from "@/hooks/use-codegen-settings";
import { useProjectGithub } from "@/hooks/use-project-github";
import { useDeployment } from "@/hooks/use-deployment";

export function CodeGenView({
  projectId,
  specId,
  specName,
  projectName = "Proyecto",
  onGenerated,
  onOpenSettings,
  onOpenAgents,
  onOpenApiKeys,
  onOpenRepository,
}: {
  projectId: string;
  specId: string | null;
  specName: string | null;
  projectName?: string;
  onGenerated?: () => void;
  onOpenSettings?: () => void;
  onOpenAgents?: () => void;
  onOpenApiKeys?: () => void;
  onOpenRepository?: () => void;
}) {
  const {
    isGenerating,
    activeStepTitle,
    status,
    repoUrl,
    commitSha,
    lastError,
    lastErrorCode,
    startGeneration,
    openWidget,
    openDetailModal,
  } = useCodeGen();

  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const settings = useCodegenSettings();
  const { linked, patConfigured } = useProjectGithub(projectId);
  const { deployment, deploy, isDeploying, deployError } = useDeployment(projectId);

  // GitHub es obligatorio según la política del sistema (CODEGEN_SYNC_GITHUB=true).
  const githubRequired = settings.sync_github;
  const githubMissing = githubRequired && (!patConfigured || !linked);

  const handleStartGenerate = () => {
    startGeneration({
      projectId,
      projectName,
      specId,
      specName,
      token,
      onDone: () => {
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
                  <Loader2 className="h-3 w-3 animate-spin" /> en curso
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
                  Generación activa en segundo plano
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
              <div className="h-full w-full animate-pulse bg-gradient-to-r from-violet-500 to-indigo-600 rounded-full" />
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
                    ¡Código generado correctamente!
                  </h3>
                  <p className="text-xs text-emerald-700 dark:text-emerald-400 mt-0.5">
                    {commitSha
                      ? `Commit ${commitSha.slice(0, 7)} sincronizado en GitHub.`
                      : "El código quedó en el workspace del proyecto en el servidor."}
                  </p>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-3 border-t border-emerald-200/50">
              {repoUrl && commitSha && (
                <a
                  href={repoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-2xs hover:bg-indigo-700 transition-colors"
                >
                  <ExternalLink className="h-3.5 w-3.5" /> Ver commit en GitHub
                </a>
              )}
              <button
                onClick={openDetailModal}
                className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
              >
                <Terminal className="h-3.5 w-3.5" /> Inspeccionar Terminal y Archivos
              </button>
            </div>

            {/* Despliegue (Render) */}
            <div className="rounded-xl border border-border bg-card p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-foreground flex items-center gap-1.5">
                  <Rocket className="h-3.5 w-3.5 text-violet-500" /> Despliegue (Render)
                </span>
                {deployment?.status === "live" && (
                  <span className="rounded-full bg-emerald-100 dark:bg-emerald-950/60 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                    Live
                  </span>
                )}
                {(deployment?.status === "deploying" || isDeploying) && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 dark:bg-violet-950/60 px-2 py-0.5 text-[10px] font-bold text-violet-700 dark:text-violet-300">
                    <Loader2 className="h-3 w-3 animate-spin" /> Desplegando…
                  </span>
                )}
              </div>

              {deployment?.status === "live" && (
                <div className="flex flex-wrap gap-2">
                  {deployment.urls?.web && (
                    <a
                      href={deployment.urls.web}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 transition-colors"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> Abrir app
                    </a>
                  )}
                  {deployment.urls?.api && (
                    <a
                      href={deployment.urls.api}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-secondary/60 px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary transition-colors"
                    >
                      API <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              )}

              {(deployment?.status === "deploying" || isDeploying) && (
                <p className="text-[11px] text-muted-foreground">
                  Render está compilando los servicios. Esto puede tardar unos minutos.
                </p>
              )}

              {deployment?.status === "failed" && (
                <div className="space-y-2">
                  <p className="text-[11px] text-red-600 dark:text-red-400 break-words">
                    {deployment.error || "El despliegue falló en Render."}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {deployment.error_code === "render_key_missing" && onOpenApiKeys && (
                      <button
                        onClick={onOpenApiKeys}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                      >
                        Configurar API Key de Render
                      </button>
                    )}
                    {deployment.error_code === "render_github_not_connected" && (
                      <p className="text-[11px] text-muted-foreground">
                        Conecta tu cuenta de GitHub en Render (Account Settings → Git Providers) y
                        reintenta.
                      </p>
                    )}
                    <button
                      onClick={() => deploy()}
                      disabled={isDeploying}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary transition-colors disabled:opacity-50"
                    >
                      {isDeploying ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Rocket className="h-3 w-3" />
                      )}
                      Reintentar despliegue
                    </button>
                  </div>
                </div>
              )}

              {(!deployment || deployment.status === "created") && commitSha && (
                <div className="space-y-2">
                  <p className="text-[11px] text-muted-foreground">
                    El código ya está en GitHub. Crea los servicios en tu cuenta Render para
                    desplegarlo (primer despliegue; los siguientes son automáticos en cada push).
                  </p>
                  <button
                    onClick={() => deploy()}
                    disabled={isDeploying}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
                  >
                    {isDeploying ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Rocket className="h-3.5 w-3.5" />
                    )}
                    Desplegar en Render
                  </button>
                  {deployError && (
                    <p className="text-[11px] text-red-600 dark:text-red-400 break-words">
                      {String((deployError as { message?: string })?.message || deployError)}
                    </p>
                  )}
                </div>
              )}

              {!commitSha && (
                <p className="text-[11px] text-muted-foreground">
                  Genera y sube el código antes de poder desplegar.
                </p>
              )}
            </div>
          </div>
        )}

        {/* Error banner (preflight o fallo del agente) */}
        {status === "error" && lastError && (
          <div className="rounded-2xl border border-red-200 dark:border-red-900/60 bg-red-50/60 dark:bg-red-950/20 p-5 space-y-3">
            <div className="flex items-center gap-2.5">
              <FileWarning className="h-4 w-4 text-red-600 dark:text-red-400" />
              <span className="text-xs font-bold text-red-900 dark:text-red-200">
                La generación no pudo ejecutarse
              </span>
            </div>
            <p className="text-xs text-red-700 dark:text-red-400 font-mono break-words">
              {lastError}
            </p>
            <div className="flex flex-wrap gap-2">
              {lastErrorCode === "agent_code_not_configured" && onOpenAgents && (
                <button
                  onClick={onOpenAgents}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Configurar agente de código
                </button>
              )}
              {lastErrorCode === "llm_key_missing" && onOpenApiKeys && (
                <button
                  onClick={onOpenApiKeys}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Ir a API Keys
                </button>
              )}
              {lastErrorCode === "github_repo_missing" && onOpenRepository && (
                <button
                  onClick={onOpenRepository}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Vincular repositorio
                </button>
              )}
              {lastErrorCode === "github_not_linked" && onOpenApiKeys && (
                <button
                  onClick={onOpenApiKeys}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  Conectar GitHub PAT
                </button>
              )}
              {lastErrorCode === "github_push_failed" && (
                <>
                  {!patConfigured && onOpenApiKeys && (
                    <button
                      onClick={onOpenApiKeys}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                    >
                      Conectar GitHub PAT
                    </button>
                  )}
                  {onOpenRepository && (
                    <button
                      onClick={onOpenRepository}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                    >
                      Revisar repositorio
                    </button>
                  )}
                </>
              )}
              {onOpenSettings && (
                <button
                  onClick={onOpenSettings}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-card px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50"
                >
                  Abrir Ajustes
                </button>
              )}
            </div>
          </div>
        )}

        {/* Política de generación del sistema + advertencia de GitHub */}
        <div className="rounded-2xl border border-border bg-muted/20 p-5 space-y-3">
          <p className="text-xs text-slate-700">
            Al terminar: los archivos{" "}
            <span className="font-semibold">
              {settings.retention === "delete"
                ? "se suben a GitHub y el workspace se limpia (restaura con clone en la siguiente spec)"
                : "se conservan en el servidor y se sube un commit a GitHub"}
            </span>
            . Nivel de verificación: <span className="font-semibold">{settings.level}</span>{" "}
            (configuración del sistema).
          </p>

          {githubMissing && (
            <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 space-y-2">
              <div className="flex items-center gap-2">
                <FileWarning className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                <span className="text-xs font-bold text-amber-900 dark:text-amber-200">
                  GitHub es obligatorio para generar código
                </span>
              </div>
              <p className="text-[11px] text-amber-800 dark:text-amber-300">
                {!patConfigured
                  ? "No tienes un GitHub PAT conectado."
                  : "El proyecto no tiene repositorio vinculado."}{" "}
                La generación será rechazada por el servidor hasta configurarlo.
              </p>
              <div className="flex flex-wrap gap-2">
                {!patConfigured && onOpenApiKeys && (
                  <button
                    onClick={onOpenApiKeys}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                  >
                    Conectar GitHub PAT
                  </button>
                )}
                {!linked && onOpenRepository && (
                  <button
                    onClick={onOpenRepository}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                  >
                    Vincular repositorio
                  </button>
                )}
              </div>
            </div>
          )}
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
