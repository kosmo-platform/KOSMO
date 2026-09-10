import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Terminal,
  Cpu,
  Rocket,
  FileWarning,
  Loader2,
  ExternalLink,
} from "lucide-react";
import { useCodeGen } from "@/hooks/use-codegen";
import { useCodegenSettings } from "@/hooks/use-codegen-settings";
import { useProjectGithub } from "@/hooks/use-project-github";
import { useDeployment } from "@/hooks/use-deployment";

export function CodeGenView({
  projectId,
  specId,
  specName,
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
    openWidget,
    openDetailModal,
    resetState,
    projectId: runProjectId,
  } = useCodeGen();

  // El estado global es un singleton: solo mostrar datos del run cuando pertenece a ESTE
  // proyecto (evita que un proyecto nuevo muestre commit/repo/estado de uno borrado o ajeno).
  const isThisProject = !runProjectId || runProjectId === projectId;

  const settings = useCodegenSettings();
  const {
    linked,
    patConfigured,
    isLoading: githubLoading,
    keysLoading,
  } = useProjectGithub(projectId);
  const {
    deployment,
    deployUrl,
    expectedUrls,
    openDeploy,
    confirmUrls,
    isOpening,
    isConfirming,
    confirmError,
  } = useDeployment(projectId);
  const [deployUrlInput, setDeployUrlInput] = useState("");

  useEffect(() => {
    if (expectedUrls.web && !deployUrlInput) {
      setDeployUrlInput(expectedUrls.web);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expectedUrls.web]);

  // GitHub es obligatorio según la política del sistema (CODEGEN_SYNC_GITHUB=true).
  // El banner SOLO se muestra cuando el vínculo y las keys ya se cargaron:
  // evita el flash de "no vinculado" mientras el front re-hidrata tras recargar.
  const githubRequired = settings.sync_github;
  const githubChecked = !githubLoading && !keysLoading;
  const githubMissing = githubRequired && githubChecked && (!patConfigured || !linked);

  const handleOpenDeploy = () => {
    openDeploy();
    if (deployUrl) {
      window.open(deployUrl, "_blank", "noopener,noreferrer");
    }
  };

  const handleConfirmDeploy = () => {
    const web = deployUrlInput.trim();
    if (!web) return;
    confirmUrls({ web, api: expectedUrls.api ?? "" });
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
              {isGenerating && isThisProject && (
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
      </div>

      <div className="px-6 pb-6 space-y-6">
        {/* Active Generation Live Status Banner (if generating in background) */}
        {isGenerating && isThisProject && (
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
        {status === "completed" && isThisProject && (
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
              <button
                onClick={resetState}
                className="inline-flex items-center gap-2 rounded-xl border border-emerald-300 dark:border-emerald-800 bg-emerald-100/60 dark:bg-emerald-950/60 px-4 py-2 text-xs font-medium text-emerald-800 dark:text-emerald-300 hover:bg-emerald-200/60 transition-colors cursor-pointer"
                title="Limpiar estado completado para permitir volver a generar código"
              >
                Volver a generar
              </button>
            </div>

            {/* Despliegue (Render Blueprint — sin API key ni tarjeta) */}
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
                {deployment?.status === "awaiting_blueprint" && (
                  <span className="rounded-full bg-amber-100 dark:bg-amber-950/60 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:text-amber-300">
                    Pendiente en Render
                  </span>
                )}
              </div>

              {deployment?.status === "live" && (
                <div className="space-y-2">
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
                  <p className="text-[11px] text-muted-foreground">
                    Los siguientes despliegues son automáticos: cada push a GitHub re-despliega en
                    Render (sin hacer nada más).
                  </p>
                </div>
              )}

              {(!deployment ||
                deployment.status === "created" ||
                deployment.status === "awaiting_blueprint") &&
                commitSha && (
                  <div className="space-y-2">
                    {(!deployment || deployment.status === "created") && (
                      <>
                        <p className="text-[11px] text-muted-foreground">
                          Primer despliegue: se abre el wizard 1-Click de Render (lee el render.yaml
                          del repo). Sin API key ni tarjeta: solo conecta tu cuenta de GitHub en
                          Render, elige el plan Free y crea.
                        </p>
                        <button
                          onClick={handleOpenDeploy}
                          disabled={isOpening}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
                        >
                          {isOpening ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Rocket className="h-3.5 w-3.5" />
                          )}
                          Desplegar en Render
                        </button>
                      </>
                    )}

                    {deployment?.status === "awaiting_blueprint" && (
                      <p className="text-[11px] text-muted-foreground">
                        Completa el wizard en Render (conectar GitHub → elegir Free → Create).{" "}
                        {deployUrl && (
                          <a
                            href={deployUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-semibold text-indigo-600 dark:text-indigo-400 underline underline-offset-2"
                          >
                            Abrir el wizard de nuevo
                          </a>
                        )}
                      </p>
                    )}

                    {/* Confirmar URL (el usuario completó el wizard en Render) */}
                    <div className="space-y-1.5 border-t border-border pt-2">
                      <p className="text-[11px] text-muted-foreground">
                        ¿Terminó el deploy? Confirma la URL de tu app (se pre-llena con la
                        esperada):
                      </p>
                      <div className="flex flex-wrap gap-2">
                        <input
                          value={deployUrlInput}
                          onChange={(e) => setDeployUrlInput(e.target.value)}
                          placeholder={expectedUrls.web || "https://tu-app.onrender.com"}
                          className="flex-1 min-w-52 rounded-lg border border-border bg-background px-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-violet-500/40"
                        />
                        <button
                          onClick={handleConfirmDeploy}
                          disabled={isConfirming || !deployUrlInput.trim()}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary transition-colors disabled:opacity-50"
                        >
                          {isConfirming ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                          )}
                          Guardar URL
                        </button>
                      </div>
                      {confirmError && (
                        <p className="text-[11px] text-red-600 dark:text-red-400 break-words">
                          {String((confirmError as { message?: string })?.message || confirmError)}
                        </p>
                      )}
                    </div>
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
        {status === "error" &&
          isThisProject &&
          lastError &&
          !(
            !settings.sync_github &&
            (lastErrorCode === "github_repo_missing" || lastErrorCode === "github_not_linked")
          ) && (
            <div className="rounded-2xl border border-red-200 dark:border-red-900/60 bg-red-50/60 dark:bg-red-950/20 p-5 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <FileWarning className="h-4 w-4 text-red-600 dark:text-red-400" />
                  <span className="text-xs font-bold text-red-900 dark:text-red-200">
                    La generación no pudo ejecutarse
                  </span>
                </div>
                <button
                  onClick={resetState}
                  className="text-xs text-muted-foreground hover:text-foreground cursor-pointer px-2 py-0.5 rounded hover:bg-red-100 dark:hover:bg-red-900/30"
                  title="Descartar mensaje de error"
                >
                  Cerrar
                </button>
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
                    Conectar GitHub
                  </button>
                )}
                {lastErrorCode === "github_push_failed" && (
                  <>
                    {!patConfigured && onOpenApiKeys && (
                      <button
                        onClick={onOpenApiKeys}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                      >
                        Conectar GitHub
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
              {!settings.sync_github
                ? "se conservan en el servidor local (modo local, sin GitHub)"
                : settings.retention === "delete"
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
                  ? "No has conectado tu cuenta de GitHub."
                  : "El proyecto no tiene repositorio vinculado."}{" "}
                La generación será rechazada por el servidor hasta configurarlo.
              </p>
              <div className="flex flex-wrap gap-2">
                {!patConfigured && onOpenApiKeys && (
                  <button
                    onClick={onOpenApiKeys}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                  >
                    Conectar GitHub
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
      </div>
    </div>
  );
}
