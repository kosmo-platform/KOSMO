import { CheckCircle2, Loader2, Sparkles, FileText, AlertCircle, ArrowRight } from "lucide-react";
import { useTranslation } from "react-i18next";
import { phaseLabel } from "@/lib/assistant-progress";

export interface ApplyStepItem {
  id: string;
  label: string;
  doc_key: string;
  spec_name?: string | null;
  status: "pending" | "running" | "completed" | "error";
}

export function ApplyingProposalModal({
  isOpen,
  steps,
  progress,
  isFinished,
  errorMessage,
  isAtomicRollback,
  onClose,
}: {
  isOpen: boolean;
  steps: ApplyStepItem[];
  progress: number;
  isFinished: boolean;
  errorMessage?: string | null;
  isAtomicRollback?: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  if (!isOpen) return null;
  const hasErrors = steps.some((step) => step.status === "error") || Boolean(errorMessage);
  const errorTitleKey = isAtomicRollback
    ? "proposalApply.atomicErrorTitle"
    : "proposalApply.errorTitle";
  const errorDescriptionKey = isAtomicRollback
    ? "proposalApply.atomicErrorDescription"
    : "proposalApply.errorDescription";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 dark:bg-slate-950/75 backdrop-blur-md p-4 animate-in fade-in duration-200">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl shadow-slate-900/15 dark:shadow-indigo-950/50 p-6 text-slate-800 dark:text-slate-100 space-y-5 animate-in zoom-in-95 duration-200">
        {/* Header */}
        <div className="flex items-center gap-3.5">
          <div
            className={`h-11 w-11 rounded-xl flex items-center justify-center shrink-0 transition-all duration-300 ${
              hasErrors
                ? "bg-rose-50 dark:bg-rose-500/20 text-rose-600 dark:text-rose-400 border border-rose-200 dark:border-rose-500/30"
                : isFinished
                  ? "bg-emerald-50 dark:bg-emerald-500/20 text-emerald-600 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/30"
                  : "bg-indigo-50 dark:bg-indigo-500/20 text-indigo-600 dark:text-indigo-400 border border-indigo-200 dark:border-indigo-500/30 animate-pulse"
            }`}
          >
            {hasErrors ? (
              <AlertCircle className="h-6 w-6 text-rose-600 dark:text-rose-400" />
            ) : isFinished ? (
              <CheckCircle2 className="h-6 w-6 text-emerald-600 dark:text-emerald-400" />
            ) : (
              <Sparkles
                className="h-6 w-6 text-indigo-600 dark:text-indigo-400 animate-spin"
                style={{ animationDuration: "4s" }}
              />
            )}
          </div>

          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white tracking-tight">
              {isFinished
                ? t(hasErrors ? errorTitleKey : "proposalApply.successTitle")
                : t("proposalApply.applyingTitle")}
            </h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-tight mt-0.5">
              {isFinished
                ? t(hasErrors ? errorDescriptionKey : "proposalApply.successDescription")
                : t("proposalApply.applyingDescription")}
            </p>
          </div>
        </div>

        {hasErrors && errorMessage && (
          <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50/90 dark:bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-800 dark:text-rose-200 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
            <span className="leading-relaxed">{errorMessage}</span>
          </div>
        )}

        {/* Progress Bar */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[10px] font-medium text-slate-500 dark:text-slate-400">
            <span>{t("proposalApply.progress")}</span>
            <span className="font-mono text-indigo-600 dark:text-indigo-300 font-semibold">
              {Math.round(progress)}%
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800/90 border border-slate-200 dark:border-slate-700/50">
            <div
              className={`h-full transition-all duration-300 ease-out rounded-full ${
                hasErrors
                  ? "bg-rose-500"
                  : isFinished
                    ? "bg-gradient-to-r from-emerald-500 to-teal-500"
                    : "bg-gradient-to-r from-indigo-500 via-indigo-600 to-violet-600 dark:from-indigo-500 dark:via-indigo-400 dark:to-violet-400"
              }`}
              style={{ width: `${hasErrors ? Math.max(0, progress) : Math.max(5, progress)}%` }}
            />
          </div>
        </div>

        {/* Steps Checklist */}
        <div className="rounded-xl bg-slate-50/90 dark:bg-slate-950/60 border border-slate-200/90 dark:border-slate-800/80 p-3 max-h-56 overflow-y-auto space-y-2 kosmo-scroll">
          {steps.map((step) => {
            const isCompleted = step.status === "completed";
            const isRunning = step.status === "running";
            const isError = step.status === "error";

            return (
              <div
                key={step.id}
                className={`flex items-center justify-between gap-2.5 px-2.5 py-1.5 rounded-lg text-[11px] transition-all ${
                  isRunning
                    ? "bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800/60 text-indigo-900 dark:text-indigo-200 font-medium"
                    : isCompleted
                      ? "text-slate-700 dark:text-slate-300 bg-white dark:bg-slate-900/40 border border-slate-200/60 dark:border-slate-800/40 shadow-xs"
                      : isError
                        ? "text-rose-800 dark:text-rose-300 bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800/50"
                        : "text-slate-400 dark:text-slate-500"
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <FileText
                    className={`h-3.5 w-3.5 shrink-0 ${
                      isRunning
                        ? "text-indigo-600 dark:text-indigo-400"
                        : isCompleted
                          ? "text-emerald-600 dark:text-emerald-400"
                          : isError
                            ? "text-rose-600 dark:text-rose-400"
                            : "text-slate-400 dark:text-slate-600"
                    }`}
                  />
                  <span className="truncate">
                    {step.label ||
                      `${phaseLabel(step.doc_key)}${step.spec_name ? ` · ${step.spec_name}` : ""}`}
                  </span>
                </div>

                <div className="shrink-0 flex items-center">
                  {isRunning && (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-600 dark:text-indigo-400" />
                  )}
                  {isCompleted && (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                  )}
                  {isError && (
                    <AlertCircle className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
                  )}
                  {!isRunning && !isCompleted && !isError && (
                    <span className="h-1.5 w-1.5 rounded-full bg-slate-300 dark:bg-slate-700" />
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Footer Status and Manual Continue Action */}
        <div className="pt-1">
          {isFinished ? (
            <button
              onClick={onClose}
              className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 active:scale-[0.99] text-white text-xs font-semibold shadow-md shadow-indigo-600/25 transition-all cursor-pointer"
            >
              <span>
                {hasErrors
                  ? t("proposalApply.closeAndReview")
                  : t("proposalApply.continueToDocument")}
              </span>
              <ArrowRight className="h-4 w-4" />
            </button>
          ) : (
            <div className="flex justify-center">
              <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-slate-100 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700/60 text-[10.5px] text-slate-600 dark:text-slate-400 font-medium">
                <Loader2 className="h-3 w-3 animate-spin text-indigo-600 dark:text-indigo-400" />
                <span>{t("proposalApply.saving")}</span>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
