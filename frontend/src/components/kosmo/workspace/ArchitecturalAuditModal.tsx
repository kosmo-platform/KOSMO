import {
  ShieldAlert,
  AlertTriangle,
  Layers,
  Lightbulb,
  X,
  MessageSquare,
  ArrowRight,
} from "lucide-react";
import { mdToHtml } from "@/lib/markdown";
import { useTranslation } from "react-i18next";

export type ArchitectureAlertData = {
  title: string;
  conflict: string;
  impact: string;
  recommendation: string;
};

function formatContent(text: string): string {
  if (!text) return "";
  const trimmed = text.trim();
  if (trimmed.startsWith("<")) return trimmed;
  try {
    return mdToHtml(trimmed);
  } catch {
    return trimmed;
  }
}

export function ArchitecturalAuditModal({
  alert,
  onClose,
  onAskAlternative,
}: {
  alert: ArchitectureAlertData | null;
  onClose: () => void;
  onAskAlternative?: (prompt: string) => void;
}) {
  const { t } = useTranslation();
  if (!alert) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-sm p-4 animate-in fade-in duration-200">
      <div className="relative flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 shadow-2xl border border-slate-200 dark:border-slate-800 transition-colors">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-amber-100 dark:border-amber-950/40 bg-gradient-to-r from-amber-50 via-orange-50 to-amber-50/50 dark:from-amber-950/30 dark:via-orange-950/20 dark:to-slate-900 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-amber-500/15 text-amber-600 dark:text-amber-400 shadow-xs border border-amber-500/20">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center rounded-full bg-amber-100 dark:bg-amber-900/40 px-2 py-0.5 text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                  {t("architectureAudit.badge")}
                </span>
              </div>
              <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                {alert.title || t("architectureAudit.defaultTitle")}
              </h3>
            </div>
          </div>

          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800 hover:text-slate-600 dark:hover:text-slate-200 transition-colors"
            aria-label={t("common.close")}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Content Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5 text-sm">
          {/* Section 1: Conflicto Detectado */}
          <div className="rounded-xl border border-amber-200/80 dark:border-amber-900/40 bg-amber-50/40 dark:bg-amber-950/20 p-4 transition-colors">
            <div className="flex items-center gap-2 mb-2 text-amber-900 dark:text-amber-300 font-semibold text-xs uppercase tracking-wider">
              <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
              {t("architectureAudit.conflictTitle")}
            </div>
            <div
              className="prose prose-sm max-w-none text-slate-700 dark:text-slate-300 dark:prose-invert leading-relaxed"
              dangerouslySetInnerHTML={{ __html: formatContent(alert.conflict) }}
            />
          </div>

          {/* Section 2: Impacto en el Producto */}
          <div className="rounded-xl border border-rose-200/80 dark:border-rose-900/40 bg-rose-50/40 dark:bg-rose-950/20 p-4 transition-colors">
            <div className="flex items-center gap-2 mb-2 text-rose-900 dark:text-rose-300 font-semibold text-xs uppercase tracking-wider">
              <Layers className="h-4 w-4 text-rose-600 dark:text-rose-400" />
              {t("architectureAudit.impactTitle")}
            </div>
            <div
              className="prose prose-sm max-w-none text-slate-700 dark:text-slate-300 dark:prose-invert leading-relaxed"
              dangerouslySetInnerHTML={{ __html: formatContent(alert.impact) }}
            />
          </div>

          {/* Section 3: Recomendación del Arquitecto */}
          <div className="rounded-xl border border-emerald-200/80 dark:border-emerald-900/40 bg-emerald-50/40 dark:bg-emerald-950/20 p-4 transition-colors">
            <div className="flex items-center gap-2 mb-2 text-emerald-900 dark:text-emerald-300 font-semibold text-xs uppercase tracking-wider">
              <Lightbulb className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
              {t("architectureAudit.recommendationTitle")}
            </div>
            <div
              className="prose prose-sm max-w-none text-slate-700 dark:text-slate-300 dark:prose-invert leading-relaxed"
              dangerouslySetInnerHTML={{ __html: formatContent(alert.recommendation) }}
            />
          </div>
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-between border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/80 px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg px-4 py-2 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-800 transition-colors"
          >
            {t("architectureAudit.close")}
          </button>

          {onAskAlternative && (
            <button
              onClick={() => {
                onClose();
                onAskAlternative(
                  t("architectureAudit.askAlternativePrompt", {
                    recommendation: alert.recommendation.slice(0, 100),
                  }),
                );
              }}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 dark:bg-indigo-500 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 dark:hover:bg-indigo-600 shadow-sm transition-all"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              {t("architectureAudit.askAlternative")}
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
