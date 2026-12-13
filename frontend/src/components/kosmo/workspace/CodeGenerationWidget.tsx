import React from "react";
import { useTranslation } from "react-i18next";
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
import { useCodeGen, formatMinutes } from "@/hooks/use-codegen";
import { useDeployment } from "@/hooks/use-deployment";
import { RenderDeploymentStatusBadge } from "@/components/kosmo/deployments/RenderDeploymentStatusBadge";

export function CodeGenerationWidget() {
  const { t } = useTranslation();
  const {
    isGenerating,
    activeStepTitle,
    steps,
    specName,
    projectName,
    projectId,
    status,
    widgetOpen,
    isMinimized,
    toggleMinimize,
    closeWidget,
    cancelGeneration,
    openDetailModal,
    resetState,
    repoUrl,
    commitSha,
    filesCount,
    durationMinutes,
    lastError,
    lastErrorCode,
    runs,
    activeCount,
    selectedKey,
    selectRun,
    openWidget,
  } = useCodeGen();

  const isWidgetActive =
    Boolean(projectId) && widgetOpen && (isGenerating || status === "completed");
  const { deployment } = useDeployment(projectId ?? "", { enabled: isWidgetActive });

  // If widget was closed, don't render the floating card
  if (!widgetOpen) return null;

  const isDone = status === "completed";
  const isCancelled = status === "cancelled";
  const isError = status === "error";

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
              ) : isCancelled || isError ? (
                <AlertCircle className="h-4.5 w-4.5" />
              ) : (
                <Loader2 className="h-4.5 w-4.5 animate-spin" />
              )}
            </div>

            {/* Titles */}
            <div className="min-w-0 flex-1">
              <h4 className="text-sm font-bold text-foreground truncate">
                {isDone
                  ? t("codegen.successTitle")
                  : isCancelled
                    ? t("codegen.cancelledTitle")
                    : isError
                      ? t("codegen.failedTitle")
                      : t("codegen.generatingTitle")}
                {activeCount > 1 && (
                  <span className="ml-2 inline-flex items-center rounded-full bg-violet-100 px-1.5 py-0.5 text-[10px] font-bold text-violet-700 dark:bg-violet-950 dark:text-violet-300">
                    {t("codegen.activeGenerations", { count: activeCount })}
                  </span>
                )}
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
              title={isMinimized ? t("codegen.expandDetails") : t("codegen.minimize")}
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
              title={t("codegen.hideWidget")}
              className="grid h-7 w-7 place-items-center rounded-lg hover:bg-muted hover:text-foreground transition-colors cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {runs.length > 1 && (
          <div className="px-4 pb-2 flex flex-wrap gap-1.5 border-t border-border/50 pt-2">
            {runs
              .filter((run) => run.isGenerating || run.key === selectedKey)
              .map((run) => (
                <button
                  key={run.key}
                  onClick={() => {
                    selectRun(run.key);
                    openWidget();
                  }}
                  className={`inline-flex max-w-full items-center gap-1.5 rounded-lg border px-2 py-1 text-[10px] font-semibold transition-colors ${
                    run.key === selectedKey
                      ? "border-violet-300 bg-violet-50 text-violet-800 dark:border-violet-800 dark:bg-violet-950/60 dark:text-violet-200"
                      : "border-border bg-muted/40 text-muted-foreground hover:bg-muted"
                  }`}
                  title={run.projectName}
                >
                  <span className="truncate max-w-36">
                    {run.projectName}
                    {run.specName ? ` · ${run.specName}` : ""}
                  </span>
                </button>
              ))}
          </div>
        )}

        {/* ── PROGRESS BAR & STATUS ── */}
        <div className="px-4 pb-3">
          <div className="h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                isDone
                  ? "w-full bg-emerald-500"
                  : isCancelled || isError
                    ? "w-full bg-amber-500"
                    : "w-full animate-pulse bg-violet-600 dark:bg-violet-500"
              }`}
            />
          </div>

          <div className="mt-2 flex items-center justify-between text-xs font-medium text-muted-foreground">
            <span
              className={
                isDone
                  ? "text-emerald-600 font-bold dark:text-emerald-400"
                  : isError
                    ? "text-red-600 font-bold dark:text-red-400"
                    : ""
              }
            >
              {isDone
                ? t("status.completed")
                : isCancelled
                  ? t("codegen.cancelled")
                  : isError
                    ? t("status.failed")
                    : t("status.in_progress")}
            </span>
            <span className="truncate max-w-[60%]">
              {isDone
                ? filesCount !== null
                  ? t("codegen.filesGenerated", { count: filesCount })
                  : t("codegen.filesInServerWorkspace")
                : isError
                  ? lastErrorCode
                    ? t(`codegen.errors.${lastErrorCode}`, {
                        defaultValue: t("codegen.generationError"),
                      })
                    : t("codegen.generationError")
                  : activeStepTitle || ""}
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
                {durationMinutes !== null && (
                  <p className="text-xs text-muted-foreground leading-relaxed">
                    {t("codegen.totalDuration")}{" "}
                    <span className="font-semibold text-foreground">
                      {formatMinutes(durationMinutes)}
                    </span>
                  </p>
                )}
                <p className="text-xs text-muted-foreground leading-relaxed">
                  {commitSha
                    ? t("codegen.commitSynced", { commit: commitSha.slice(0, 7) })
                    : t("codegen.codeStoredOnServer")}
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <RenderDeploymentStatusBadge deployment={deployment} />
                  {deployment?.status === "live" && deployment.urls?.web && (
                    <a
                      href={deployment.urls.web}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-2xs hover:bg-emerald-700 transition-colors"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> {t("codegen.openDeployedApp")}
                    </a>
                  )}
                  {repoUrl && commitSha && (
                    <a
                      href={`${repoUrl.replace(/\/+$/, "")}/commit/${commitSha}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-2xs hover:bg-indigo-700 transition-colors"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> {t("codegen.viewCommitOnGithub")}
                    </a>
                  )}
                  <button
                    onClick={openDetailModal}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-secondary/80 px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary transition-colors"
                  >
                    <FileCode className="h-3.5 w-3.5 text-violet-500" /> {t("codegen.viewTerminal")}
                  </button>
                </div>
                {deployment?.status === "awaiting_blueprint" && (
                  <p className="text-[11px] text-amber-600 dark:text-amber-400">
                    {t("codegen.renderPending")}
                  </p>
                )}
              </div>
            )}

            {/* Error state */}
            {isError && (
              <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3 text-xs text-rose-800 dark:border-rose-900/50 dark:bg-rose-950/40 dark:text-rose-300 leading-relaxed space-y-1.5">
                <div className="font-semibold flex items-center gap-1.5">
                  <AlertCircle className="h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
                  <span>
                    {lastError?.toLowerCase().includes("saldo") ||
                    lastError?.toLowerCase().includes("balance") ||
                    lastError?.includes("402")
                      ? t("codegen.insufficientProviderCredits")
                      : t("codegen.generationError")}
                  </span>
                </div>
                <p>
                  {lastError?.toLowerCase().includes("balance") || lastError?.includes("402")
                    ? t("codegen.providerBalanceDepleted")
                    : lastErrorCode
                      ? t(`codegen.errors.${lastErrorCode}`, {
                          defaultValue: t("codegen.generationError"),
                        })
                      : t("codegen.generationError")}
                </p>
              </div>
            )}

            {/* Cancelled state */}
            {isCancelled && (
              <div className="text-xs text-muted-foreground">
                {t("codegen.cancelledDescription")}
              </div>
            )}

            {/* Footer Action Buttons */}
            <div className="flex items-center justify-between pt-1">
              <button
                onClick={openDetailModal}
                className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-card px-3.5 py-1.5 text-xs font-semibold text-foreground shadow-2xs hover:bg-accent transition-colors cursor-pointer"
              >
                <span>{t("codegen.viewDetails")}</span>
              </button>

              {!isDone && !isCancelled && !isError ? (
                <button
                  onClick={() => void cancelGeneration()}
                  className="text-xs font-bold text-rose-600 dark:text-rose-400 hover:text-rose-700 px-2 py-1.5 cursor-pointer transition-colors"
                >
                  {t("common.cancel")}
                </button>
              ) : (
                <button
                  onClick={resetState}
                  className="text-xs font-medium text-muted-foreground hover:text-foreground px-2 py-1.5 cursor-pointer"
                >
                  {t("codegen.clear")}
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
