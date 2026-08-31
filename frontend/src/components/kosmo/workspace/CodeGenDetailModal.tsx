import React, { useRef, useEffect } from "react";
import {
  X,
  Terminal,
  Cpu,
  Layers,
  FileCode2,
  FolderTree,
  CheckCircle2,
  Loader2,
  ExternalLink,
  Copy,
  Check,
  Minimize2,
  Sparkles,
} from "lucide-react";
import { useCodeGen, formatMinutes } from "@/hooks/use-codegen";

export function CodeGenDetailModal() {
  const {
    showDetailModal,
    closeDetailModal,
    isGenerating,
    steps,
    logs,
    activeStepTitle,
    projectName,
    specName,
    status,
    repoUrl,
    commitSha,
    filesCount,
    durationMinutes,
    lastError,
    cancelGeneration,
  } = useCodeGen();

  const [copied, setCopied] = React.useState(false);
  const logContainerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
    }
  }, [logs]);

  if (!showDetailModal) return null;

  const isDone = status === "completed";
  const isError = status === "error";

  const handleCopyLogs = () => {
    navigator.clipboard.writeText(logs.join("\n"));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="w-full max-w-5xl rounded-2xl border border-border bg-card shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
        {/* ── HEADER ── */}
        <div className="flex items-center justify-between border-b border-border bg-muted/40 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-100 dark:bg-violet-950/80 text-violet-600 dark:text-violet-400">
              <Terminal className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-base font-bold text-foreground">Generación de Código</h3>
                {isGenerating && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 dark:bg-violet-950/80 px-2 py-0.5 text-[11px] font-semibold text-violet-700 dark:text-violet-300">
                    <Loader2 className="h-3 w-3 animate-spin" /> En curso
                  </span>
                )}
                {isDone && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 dark:bg-emerald-950/80 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                    <CheckCircle2 className="h-3 w-3" /> Completado
                  </span>
                )}
                {isError && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-red-100 dark:bg-red-950/80 px-2 py-0.5 text-[11px] font-semibold text-red-700 dark:text-red-300">
                    Error
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                {projectName} {specName ? `· Módulo: ${specName}` : "· Proyecto raíz"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={closeDetailModal}
              title="Minimizar modal (continuar en segundo plano)"
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground hover:bg-accent transition-colors cursor-pointer"
            >
              <Minimize2 className="h-3.5 w-3.5" />
              <span>Minimizar</span>
            </button>
            <button
              onClick={closeDetailModal}
              className="grid h-8 w-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* ── MAIN CONTENT GRID ── */}
        <div className="flex-1 overflow-hidden grid grid-cols-1 lg:grid-cols-3 divide-y lg:divide-y-0 lg:divide-x divide-border">
          {/* Left / Center Column: Steps Timeline & Terminal Console (2 cols) */}
          <div className="lg:col-span-2 flex flex-col min-h-0 bg-background">
            {/* Steps Timeline Header */}
            <div className="p-4 border-b border-border bg-muted/20">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                  Fases de la generación
                </span>
                <span className="text-xs font-mono font-bold text-violet-600 dark:text-violet-400 truncate max-w-[60%]">
                  {isGenerating
                    ? activeStepTitle || "En curso…"
                    : isDone
                      ? "Completado"
                      : isError
                        ? "Error"
                        : "—"}
                </span>
              </div>
              <div className="h-2 w-full rounded-full bg-secondary overflow-hidden mb-3">
                <div
                  className={`h-full bg-gradient-to-r from-violet-500 to-indigo-600 rounded-full transition-all duration-300 ${
                    isDone
                      ? "w-full"
                      : isError
                        ? "w-full opacity-60"
                        : isGenerating
                          ? "w-full animate-pulse"
                          : "w-0"
                  }`}
                />
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                {steps.map((s, idx) => (
                  <div
                    key={s.id}
                    className={`rounded-lg border p-2 text-left transition-all ${
                      s.status === "completed"
                        ? "border-emerald-200 dark:border-emerald-900 bg-emerald-50/50 dark:bg-emerald-950/20 text-emerald-800 dark:text-emerald-300"
                        : s.status === "running"
                          ? "border-violet-300 dark:border-violet-800 bg-violet-50/70 dark:bg-violet-950/40 text-violet-900 dark:text-violet-200 ring-1 ring-violet-400/50"
                          : "border-border/60 bg-card text-muted-foreground opacity-60"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-[11px] font-bold">
                      {s.status === "completed" ? (
                        <CheckCircle2 className="h-3 w-3 text-emerald-600 shrink-0" />
                      ) : s.status === "running" ? (
                        <Loader2 className="h-3 w-3 text-violet-600 animate-spin shrink-0" />
                      ) : (
                        <span className="h-3 w-3 rounded-full border border-muted-foreground/40 shrink-0 inline-grid place-items-center text-[9px]">
                          {idx + 1}
                        </span>
                      )}
                      <span className="truncate">{s.label.split("(")[0]}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Terminal Console View */}
            <div className="flex-1 flex flex-col min-h-60 p-4 bg-slate-950 text-slate-100 overflow-hidden">
              <div className="flex items-center justify-between pb-2 mb-2 border-b border-slate-800 text-xs text-slate-400">
                <div className="flex items-center gap-2 font-mono">
                  <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
                  <span>terminal_stream.log</span>
                </div>
                <button
                  onClick={handleCopyLogs}
                  className="inline-flex items-center gap-1 hover:text-slate-200 transition cursor-pointer"
                >
                  {copied ? (
                    <Check className="h-3 w-3 text-emerald-400" />
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                  <span>{copied ? "Copiado" : "Copiar"}</span>
                </button>
              </div>

              <div
                ref={logContainerRef}
                className="flex-1 font-mono text-[12px] leading-relaxed overflow-y-auto kosmo-scroll space-y-1 select-text"
              >
                {logs.map((line, idx) => (
                  <div
                    key={idx}
                    className={
                      line.startsWith("✓")
                        ? "text-emerald-400 font-semibold"
                        : line.startsWith("⚠")
                          ? "text-amber-400 font-semibold"
                          : line.startsWith(">_")
                            ? "text-violet-300 font-semibold"
                            : line.startsWith("   └─")
                              ? "text-slate-400 pl-2"
                              : line.startsWith("✗")
                                ? "text-red-400 font-semibold"
                                : "text-slate-300"
                    }
                  >
                    {line}
                  </div>
                ))}
                {isGenerating && (
                  <div className="flex items-center gap-2 text-violet-400 italic mt-2 animate-pulse">
                    <span>❯ opencode trabajando en el workspace…</span>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Right Column: Resumen real del run (1 col) */}
          <div className="p-5 flex flex-col justify-between overflow-y-auto space-y-5 bg-card">
            {/* Workspace */}
            <div className="space-y-2">
              <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
                <FolderTree className="h-3.5 w-3.5 text-violet-500" /> Workspace del proyecto
              </h4>
              <div className="rounded-xl border border-border bg-muted/20 p-3 font-mono text-[11px] text-muted-foreground leading-relaxed">
                <div>{"{GENERATED_CODE_ROOT}"}</div>
                <div className="pl-3">└── {"{user_id}"}</div>
                <div className="pl-6">└── {"{project_id}"}</div>
                <div className="pl-9">└── src/ ← código generado</div>
              </div>
            </div>

            {/* Resultado */}
            <div className="space-y-2">
              <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
                <Layers className="h-3.5 w-3.5 text-violet-500" /> Resultado
              </h4>
              <div className="rounded-xl border border-border bg-muted/20 p-3 text-xs text-muted-foreground space-y-1.5">
                {isDone && filesCount !== null && (
                  <div className="font-semibold text-foreground">
                    {filesCount} archivos generados
                  </div>
                )}
                {isDone && durationMinutes !== null && (
                  <div className="font-semibold text-foreground">
                    Duración total: {formatMinutes(durationMinutes)}
                  </div>
                )}
                {isDone && commitSha && (
                  <div className="font-mono">Commit: {commitSha.slice(0, 7)}</div>
                )}
                {isError && lastError && (
                  <div className="text-red-600 dark:text-red-400 break-words">{lastError}</div>
                )}
                {!isDone && !isError && (
                  <div>La generación está en curso. Los eventos se reflejan en la terminal.</div>
                )}
              </div>
            </div>

            {/* Live Actions */}
            <div className="pt-3 border-t border-border space-y-2">
              {isDone && repoUrl && commitSha && (
                <a
                  href={repoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 transition-colors"
                >
                  <ExternalLink className="h-3.5 w-3.5" /> Ver commit en GitHub
                </a>
              )}
              {!isDone && (
                <button
                  onClick={cancelGeneration}
                  disabled={!isGenerating}
                  className="flex w-full items-center justify-center gap-2 rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-4 py-2 text-xs font-semibold text-rose-700 dark:text-rose-300 hover:bg-rose-100 transition-colors cursor-pointer disabled:opacity-50"
                >
                  Cancelar Generación
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
