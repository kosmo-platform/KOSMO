import React from "react";
import {
  ChevronUp,
  ChevronDown,
  X,
  Loader2,
  CheckCircle2,
  AlertCircle,
  ExternalLink,
  FileCode,
} from "lucide-react";
import { useCodeGen } from "@/hooks/use-codegen";

export function CodeGenerationWidget() {
  const {
    isGenerating,
    progress,
    elapsedSeconds,
    totalDurationSeconds,
    activeStepTitle,
    steps,
    specName,
    projectName,
    status,
    widgetOpen,
    isMinimized,
    toggleMinimize,
    closeWidget,
    cancelGeneration,
    openDetailModal,
    resetState,
    previewUrl,
    backendUrl,
  } = useCodeGen();

  // If widget was closed and we are not generating, don't show floating card
  if (!widgetOpen && !isGenerating && status !== "completed") return null;
  if (!widgetOpen) return null;

  // Calculate formatted remaining time
  const remainingSecs = Math.max(0, totalDurationSeconds - elapsedSeconds);
  const mins = Math.floor(remainingSecs / 60);
  const secs = remainingSecs % 60;
  const remainingFormatted = `~${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")} restante`;

  const isDone = status === "completed";
  const isCancelled = status === "cancelled";

  // Filter completed and running steps for the history log
  const pastAndRunningSteps = steps.filter(
    (s) => s.status === "completed" || s.status === "running",
  );

  return (
    <div
      className={`fixed bottom-5 right-5 z-40 transition-all duration-200 ease-out select-none ${
        isMinimized ? "w-80 sm:w-92" : "w-88 sm:w-98 max-w-[calc(100vw-2.5rem)]"
      }`}
    >
      <div className="rounded-2xl border border-border/80 bg-background shadow-xl shadow-slate-900/10 overflow-hidden ring-1 ring-black/5 dark:ring-white/10">
        {/* ── TOP HEADER ── */}
        <div className="p-4 pb-2.5 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            {/* Icon Avatar */}
            <div
              className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl transition-colors ${
                isDone
                  ? "bg-emerald-100 text-emerald-600 dark:bg-emerald-950/80 dark:text-emerald-400"
                  : isCancelled
                    ? "bg-amber-100 text-amber-600 dark:bg-amber-950/80 dark:text-amber-400"
                    : "bg-violet-100/90 text-violet-700 dark:bg-violet-950/80 dark:text-violet-300"
              }`}
            >
              {isDone ? (
                <CheckCircle2 className="h-4.5 w-4.5" />
              ) : isCancelled ? (
                <AlertCircle className="h-4.5 w-4.5" />
              ) : (
                <Loader2 className="h-4.5 w-4.5 animate-spin" />
              )}
            </div>

            {/* Titles */}
            <div className="min-w-0 flex-1">
              <h4 className="text-sm font-bold text-foreground truncate">
                {isDone
                  ? "¡Código generado con éxito!"
                  : isCancelled
                    ? "Generación cancelada"
                    : "Generando código..."}
              </h4>
              <p className="text-xs text-muted-foreground truncate">
                {projectName} {specName ? `· ${specName}` : ""}
              </p>
            </div>
          </div>

          {/* Top Controls */}
          <div className="flex items-center gap-1 shrink-0 text-muted-foreground">
            <button
              onClick={toggleMinimize}
              title={isMinimized ? "Expandir detalles" : "Minimizar"}
              className="grid h-7 w-7 place-items-center rounded-lg hover:bg-muted hover:text-foreground transition-colors cursor-pointer"
            >
              {isMinimized ? (
                <ChevronUp className="h-4 w-4" />
              ) : (
                <ChevronDown className="h-4 w-4" />
              )}
            </button>
            <button
              onClick={closeWidget}
              title="Ocultar widget (continuará en segundo plano)"
              className="grid h-7 w-7 place-items-center rounded-lg hover:bg-muted hover:text-foreground transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* ── PROGRESS BAR & METRICS ── */}
        <div className="px-4 pb-3">
          <div className="h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
            <div
              className={`h-full transition-all duration-300 rounded-full ${
                isDone
                  ? "bg-emerald-500"
                  : isCancelled
                    ? "bg-amber-500"
                    : "bg-violet-600 dark:bg-violet-500"
              }`}
              style={{ width: `${progress}%` }}
            />
          </div>

          <div className="mt-2 flex items-center justify-between text-xs font-medium text-muted-foreground">
            <span className={isDone ? "text-emerald-600 font-bold dark:text-emerald-400" : ""}>
              {progress}%
            </span>
            <span>
              {isDone ? "Completado al 100%" : isCancelled ? "Cancelado" : remainingFormatted}
            </span>
          </div>
        </div>

        {/* ── EXPANDED BODY ── */}
        {!isMinimized && (
          <div className="px-4 pb-4 pt-2 space-y-3.5 border-t border-border/60">
            {!isDone && !isCancelled && (
              <div className="space-y-2.5">
                {/* Active Step Highlight */}
                {activeStepTitle && (
                  <div className="flex items-start gap-2 text-xs font-bold text-foreground">
                    <span className="font-mono text-violet-600 dark:text-violet-400 select-none">
                      &gt;_
                    </span>
                    <span className="leading-snug">{activeStepTitle}</span>
                  </div>
                )}

                {/* Step History Log */}
                <div className="space-y-1 font-mono text-[11px] leading-relaxed text-muted-foreground pl-0.5">
                  {pastAndRunningSteps.map((s) => (
                    <div key={s.id} className="flex items-start gap-1.5 truncate">
                      <span className="select-none text-slate-400">&gt;</span>
                      <span className="truncate">{s.label}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Completed state quick links */}
            {isDone && (
              <div className="space-y-2.5 pt-1">
                <p className="text-xs text-muted-foreground leading-relaxed">
                  Tu aplicación full-stack ha sido estructurada y empaquetada en el sandbox local.
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  {previewUrl && (
                    <a
                      href={previewUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-2xs hover:bg-indigo-700 transition-colors"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> Abrir Frontend
                    </a>
                  )}
                  {backendUrl && (
                    <a
                      href={backendUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-secondary/80 px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary transition-colors"
                    >
                      <FileCode className="h-3.5 w-3.5 text-violet-500" /> Swagger Docs
                    </a>
                  )}
                </div>
              </div>
            )}

            {/* Cancelled state */}
            {isCancelled && (
              <div className="text-xs text-muted-foreground">
                La tarea fue detenida. Puedes iniciar una nueva generación en cualquier momento.
              </div>
            )}

            {/* Footer Action Buttons */}
            <div className="flex items-center justify-between pt-1">
              <button
                onClick={openDetailModal}
                className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-card px-3.5 py-1.5 text-xs font-semibold text-foreground shadow-2xs hover:bg-accent transition-colors cursor-pointer"
              >
                <span>Ver detalle</span>
              </button>

              {!isDone && !isCancelled ? (
                <button
                  onClick={cancelGeneration}
                  className="text-xs font-bold text-rose-600 dark:text-rose-400 hover:text-rose-700 px-2 py-1.5 cursor-pointer transition-colors"
                >
                  Cancelar
                </button>
              ) : (
                <button
                  onClick={resetState}
                  className="text-xs font-medium text-muted-foreground hover:text-foreground px-2 py-1.5 cursor-pointer"
                >
                  Limpiar
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
