import React, { useState, useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  BarChart3,
  X,
  RefreshCw,
  AlertTriangle,
  AlertOctagon,
  Info,
  CheckCircle2,
  Sparkles,
  ShieldAlert,
  Check,
  Ban,
  Filter,
  CheckCheck,
  RotateCcw,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import {
  runAnalyze,
  getLatestAnalyzeReport,
  updateFindingStatus,
  applyAnalyzeRemediations,
} from "@/lib/api/api";
import type {
  AnalysisReportResponse,
  AnalysisFinding,
  FindingStatus,
  FindingSeverity,
} from "@/lib/types";

interface AnalyzeReportModalProps {
  isOpen: boolean;
  onClose: () => void;
  projectId: string;
  docKey: string;
  specId?: string | null;
  specName?: string | null;
  phaseLabel: string;
  onApplyRemediations?: (
    reportId: string,
    acceptedFindingIds: string[],
    remediationsMap: Record<string, string>,
  ) => void;
  onDocumentUpdated?: (newContent?: string | null) => void;
  applyDisabled?: boolean;
}

const SEVERITY_CONFIG: Record<
  FindingSeverity,
  { label: string; color: string; badge: string; icon: React.ComponentType<{ className?: string }> }
> = {
  critical: {
    label: "Crítico",
    color: "text-rose-600 dark:text-rose-400",
    badge:
      "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300 border-rose-200 dark:border-rose-800",
    icon: ShieldAlert,
  },
  high: {
    label: "Alto",
    color: "text-orange-600 dark:text-orange-400",
    badge:
      "bg-orange-100 text-orange-800 dark:bg-orange-950/60 dark:text-orange-300 border-orange-200 dark:border-orange-800",
    icon: AlertOctagon,
  },
  medium: {
    label: "Medio",
    color: "text-amber-600 dark:text-amber-400",
    badge:
      "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border-amber-200 dark:border-amber-800",
    icon: AlertTriangle,
  },
  low: {
    label: "Bajo",
    color: "text-blue-600 dark:text-blue-400",
    badge:
      "bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300 border-blue-200 dark:border-blue-800",
    icon: Info,
  },
};

const CATEGORY_LABELS: Record<string, string> = {
  duplication: "Duplicación",
  ambiguity: "Ambigüedad",
  underspecification: "Subespecificación",
  constitution_alignment: "Alineación con Constitución",
  coverage: "Brecha de Cobertura",
  inconsistency: "Inconsistencia",
};

const ACTIVE_FINDING_STATUSES = new Set<FindingStatus>(["open", "acknowledged"]);

export function AnalyzeReportModal({
  isOpen,
  onClose,
  projectId,
  docKey,
  specId,
  specName,
  phaseLabel,
  onApplyRemediations,
  onDocumentUpdated,
  applyDisabled = false,
}: AnalyzeReportModalProps) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const [report, setReport] = useState<AnalysisReportResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [analyzing, setAnalyzing] = useState<boolean>(false);
  const [filterSeverity, setFilterSeverity] = useState<string>("all");

  // Track user decisions per finding: "accepted" | "dismissed"
  const [decisions, setDecisions] = useState<Record<string, "accepted" | "dismissed">>({});
  const [applying, setApplying] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !token || !projectId) return;

    let isMounted = true;
    setLoading(true);
    setErrorMsg(null);
    getLatestAnalyzeReport(token, projectId, docKey, specId)
      .then((data) => {
        if (isMounted) {
          setReport(data);
          // Pre-populate open/unresolved findings
          if (data?.findings) {
            const initialDecisions: Record<string, "accepted" | "dismissed"> = {};
            data.findings.forEach((f) => {
              if (f.status === "wont_fix") {
                initialDecisions[f.id] = "dismissed";
              }
            });
            setDecisions(initialDecisions);
          }
        }
      })
      .catch((err) => {
        console.error("Error loading analyze report:", err);
        if (isMounted) {
          setErrorMsg(
            t("qualityGates.analyze.loadError", "No se pudo cargar el reporte de análisis."),
          );
        }
      })
      .finally(() => {
        if (isMounted) setLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [isOpen, token, projectId, docKey, specId, t]);

  const handleRunAnalysis = async () => {
    if (!token || !projectId || analyzing) return;
    setAnalyzing(true);
    setErrorMsg(null);
    try {
      const data = await runAnalyze(token, projectId, docKey, specId);
      setReport(data);
      setDecisions({});
    } catch (err) {
      console.error("Error running analysis:", err);
      setErrorMsg(t("qualityGates.analyze.runError"));
    } finally {
      setAnalyzing(false);
    }
  };

  const handleAcceptFinding = (findingId: string) => {
    setDecisions((prev) => ({ ...prev, [findingId]: "accepted" }));
  };

  const handleDismissFinding = async (findingId: string) => {
    setDecisions((prev) => ({ ...prev, [findingId]: "dismissed" }));
    if (token && report) {
      try {
        await updateFindingStatus(token, findingId, "wont_fix");
      } catch (err) {
        console.error("Error saving dismissed finding status:", err);
      }
    }
  };

  const handleResetFinding = (findingId: string) => {
    setDecisions((prev) => {
      const next = { ...prev };
      delete next[findingId];
      return next;
    });
  };

  const handleSelectAll = () => {
    if (!report?.findings) return;
    const next: Record<string, "accepted" | "dismissed"> = {};
    report.findings.forEach((f) => {
      if (ACTIVE_FINDING_STATUSES.has(f.status)) {
        next[f.id] = "accepted";
      }
    });
    setDecisions(next);
  };

  const handleDeselectAll = () => {
    setDecisions({});
  };

  const openFindings = useMemo(() => {
    if (!report?.findings) return [];
    return report.findings.filter((f) => ACTIVE_FINDING_STATUSES.has(f.status));
  }, [report?.findings]);

  const acceptedFindingIds = useMemo(() => {
    return Object.keys(decisions).filter((id) => decisions[id] === "accepted");
  }, [decisions]);

  const handleApplyBatch = async () => {
    if (!report || !token || acceptedFindingIds.length === 0 || applying) return;

    const remediationsMap: Record<string, string> = {};
    report.findings.forEach((f) => {
      if (acceptedFindingIds.includes(f.id) && f.recommendation) {
        remediationsMap[f.id] = f.recommendation;
      }
    });

    if (onApplyRemediations) {
      onClose();
      onApplyRemediations(report.id, acceptedFindingIds, remediationsMap);
      return;
    }

    setApplying(true);
    setErrorMsg(null);
    try {
      const updatedReport = await applyAnalyzeRemediations(
        token,
        projectId,
        report.id,
        docKey,
        specId,
        acceptedFindingIds,
        remediationsMap,
      );
      setReport(updatedReport);
      setDecisions({});
      if (onDocumentUpdated) {
        onDocumentUpdated(updatedReport.updated_content);
      }
    } catch (err) {
      console.error("Error applying remediations:", err);
      setErrorMsg(t("qualityGates.analyze.applyError"));
    } finally {
      setApplying(false);
    }
  };

  const dynamicMetrics = useMemo(() => {
    const rawMetrics = report?.metrics;
    const critical = openFindings.filter((f) => f.severity === "critical").length;
    const high = openFindings.filter((f) => f.severity === "high").length;
    const medLow = openFindings.filter(
      (f) => f.severity === "medium" || f.severity === "low",
    ).length;
    const coverage = rawMetrics?.coverage_percentage ?? 100.0;

    return { critical, high, medLow, coverage };
  }, [report?.metrics, openFindings]);

  const filteredFindings = openFindings.filter((f) => {
    if (filterSeverity === "all") return true;
    return f.severity === filterSeverity;
  });

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs animate-in fade-in duration-150">
      <div className="relative flex flex-col w-full max-w-4xl max-h-[90vh] bg-white dark:bg-slate-900 rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-800 overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/50">
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-violet-100 dark:bg-violet-950/60 text-violet-600 dark:text-violet-400 shadow-xs">
              <BarChart3 className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  {t(
                    "qualityGates.analyze.fullTitle",
                    "Analyze — Auditoría de Consistencia y Calidad",
                  )}
                </h2>
                {specName && (
                  <span className="text-xs px-2 py-0.5 rounded-full bg-slate-200 dark:bg-slate-800 font-medium text-slate-700 dark:text-slate-300">
                    {specName}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400">{phaseLabel}</p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleRunAnalysis}
              disabled={analyzing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 px-3.5 py-1.5 text-xs font-semibold text-white shadow-xs disabled:opacity-50 transition cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${analyzing ? "animate-spin" : ""}`} />
              {analyzing
                ? t("qualityGates.analyze.running", "Analizando...")
                : report
                  ? t("qualityGates.analyze.reanalyze", "Re-analizar")
                  : t("qualityGates.analyze.run", "Ejecutar Análisis")}
            </button>

            <button
              onClick={onClose}
              className="p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 rounded-lg transition cursor-pointer"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Metric Summary Bar (4 Clean Cards with Live Open Counts) */}
        {report && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 p-4 bg-violet-50/40 dark:bg-violet-950/20 border-b border-violet-100 dark:border-violet-900/30 text-xs">
            <div className="p-2.5 rounded-xl bg-white dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-700/80">
              <span className="text-[11px] font-medium text-slate-500 block">
                {t("qualityGates.analyze.score", "Cobertura General")}
              </span>
              <span className="text-lg font-bold text-violet-600 dark:text-violet-400">
                {dynamicMetrics.coverage.toFixed(1)}%
              </span>
            </div>

            <div className="p-2.5 rounded-xl bg-white dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-700/80">
              <span className="text-[11px] font-medium text-slate-500 block">
                {t("qualityGates.analyze.severities.critical", "Críticos")}
              </span>
              <span
                className={`text-lg font-bold ${dynamicMetrics.critical > 0 ? "text-rose-600" : "text-emerald-600"}`}
              >
                {dynamicMetrics.critical}
              </span>
            </div>

            <div className="p-2.5 rounded-xl bg-white dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-700/80">
              <span className="text-[11px] font-medium text-slate-500 block">
                {t("qualityGates.analyze.severities.high", "Altos")}
              </span>
              <span
                className={`text-lg font-bold ${dynamicMetrics.high > 0 ? "text-orange-600" : "text-emerald-600"}`}
              >
                {dynamicMetrics.high}
              </span>
            </div>

            <div className="p-2.5 rounded-xl bg-white dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-700/80">
              <span className="text-[11px] font-medium text-slate-500 block">
                {t("qualityGates.analyze.severities.medium", "Medios")} /{" "}
                {t("qualityGates.analyze.severities.low", "Bajos")}
              </span>
              <span
                className={`text-lg font-bold ${dynamicMetrics.medLow > 0 ? "text-amber-600" : "text-emerald-600"}`}
              >
                {dynamicMetrics.medLow}
              </span>
            </div>
          </div>
        )}

        {/* Toolbar: Findings count, Filter & Batch selectors */}
        {report && (
          <div className="flex items-center justify-between px-6 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-xs">
            <div className="flex items-center gap-3">
              <span className="font-bold text-slate-800 dark:text-slate-200">
                {t("qualityGates.analyze.findings", "Hallazgos Detectados")} ({openFindings.length})
              </span>

              {openFindings.length > 0 && (
                <div className="flex items-center gap-2 border-l border-slate-200 dark:border-slate-700 pl-3">
                  <button
                    onClick={handleSelectAll}
                    className="text-[11px] font-medium text-violet-600 dark:text-violet-400 hover:underline cursor-pointer inline-flex items-center gap-1"
                  >
                    <CheckCheck className="h-3 w-3" />{" "}
                    {t("qualityGates.analyze.accept", "Aceptar todas")}
                  </button>
                  <span className="text-slate-300 dark:text-slate-700">•</span>
                  <button
                    onClick={handleDeselectAll}
                    className="text-[11px] font-medium text-slate-500 hover:underline cursor-pointer"
                  >
                    {t("qualityGates.analyze.discard", "Deseleccionar")}
                  </button>
                </div>
              )}
            </div>

            <div className="flex items-center gap-1.5 text-xs">
              <Filter className="h-3.5 w-3.5 text-slate-400" />
              <span className="text-slate-400">
                {t("qualityGates.checklist.focus", "Filtrar:")}
              </span>
              <select
                value={filterSeverity}
                onChange={(e) => setFilterSeverity(e.target.value)}
                className="rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-1 text-xs text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                <option value="all">{t("myWorkspace.allTags", "Todas las severidades")}</option>
                <option value="critical">
                  {t("qualityGates.analyze.severities.critical", "Crítico")}
                </option>
                <option value="high">{t("qualityGates.analyze.severities.high", "Alto")}</option>
                <option value="medium">
                  {t("qualityGates.analyze.severities.medium", "Medio")}
                </option>
                <option value="low">{t("qualityGates.analyze.severities.low", "Bajo")}</option>
              </select>
            </div>
          </div>
        )}

        {/* Modal Body: Finding Cards with Actionable Accept/Dismiss */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {errorMsg && (
            <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800/60 text-rose-800 dark:text-rose-200 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 text-xs font-medium">
                <AlertTriangle className="h-4 w-4 text-rose-600 dark:text-rose-400 shrink-0" />
                <span>{errorMsg}</span>
              </div>
              <button
                onClick={() => setErrorMsg(null)}
                className="text-rose-500 hover:text-rose-700 dark:hover:text-rose-300 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}
          {loading ? (
            <div className="flex flex-col items-center justify-center py-16 text-slate-400">
              <RefreshCw className="h-8 w-8 animate-spin mb-3 text-violet-500" />
              <p className="text-sm">{t("qualityGates.analyze.loading")}</p>
            </div>
          ) : analyzing ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <Sparkles className="h-10 w-10 text-violet-500 animate-bounce mb-3" />
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {t(
                  "qualityGates.analyze.auditingTitle",
                  "Auditando coherencia y alineación cross-artifact...",
                )}
              </h3>
              <p className="text-xs text-slate-500 mt-1 max-w-sm">
                {t(
                  "qualityGates.analyze.auditingDesc",
                  "Comparando la especificación actual contra la Constitución técnica y artefactos upstream.",
                )}
              </p>
            </div>
          ) : !report ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <div className="grid h-12 w-12 place-items-center rounded-2xl bg-violet-50 dark:bg-violet-950/40 text-violet-600 dark:text-violet-400 mb-3">
                <BarChart3 className="h-6 w-6" />
              </div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {t("qualityGates.analyze.noReportTitle", "Sin reporte de análisis previo")}
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-sm">
                {t(
                  "qualityGates.analyze.noReportDesc",
                  "Ejecuta Analyze para detectar brechas de cobertura, inconsistencias y desalineaciones con la Constitución técnica.",
                )}
              </p>
              <button
                onClick={handleRunAnalysis}
                className="mt-4 inline-flex items-center gap-2 rounded-lg bg-violet-600 hover:bg-violet-700 px-4 py-2 text-xs font-semibold text-white shadow-sm transition cursor-pointer"
              >
                <Sparkles className="h-4 w-4" />
                <span>{t("qualityGates.analyze.runNow", "Ejecutar Análisis Ahora")}</span>
              </button>
            </div>
          ) : openFindings.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-12 text-center">
              <div className="grid h-12 w-12 place-items-center rounded-full bg-emerald-100 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 mb-3">
                <CheckCircle2 className="h-7 w-7" />
              </div>
              <h3 className="text-sm font-bold text-slate-800 dark:text-slate-200">
                {t("qualityGates.analyze.noFindings", "¡No se encontraron hallazgos pendientes!")}
              </h3>
              <p className="text-xs text-slate-500 mt-1 max-w-md">
                {t(
                  "qualityGates.analyze.noFindingsDesc",
                  "La especificación en esta fase se encuentra consistente y alineada con la Constitución técnica.",
                )}
              </p>
            </div>
          ) : filteredFindings.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-12 text-center">
              <CheckCircle2 className="h-10 w-10 text-emerald-500 mb-2" />
              <p className="text-sm font-bold text-slate-800 dark:text-slate-200">
                {t(
                  "qualityGates.analyze.noFindings",
                  "¡No se encontraron hallazgos con el filtro seleccionado!",
                )}
              </p>
              <p className="text-xs text-slate-500 mt-1">
                {t(
                  "qualityGates.analyze.noFindingsDesc",
                  "La especificación presenta un excelente nivel de consistencia y alineación.",
                )}
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {filteredFindings.map((f) => {
                const sevConfig = SEVERITY_CONFIG[f.severity] || SEVERITY_CONFIG.medium;
                const Icon = sevConfig.icon;
                const userDecision = decisions[f.id];
                const isAccepted = userDecision === "accepted";
                const isDismissed = userDecision === "dismissed";

                return (
                  <div
                    key={f.id}
                    className={`p-4 rounded-xl border transition-all duration-200 space-y-3 ${
                      isAccepted
                        ? "border-emerald-300 dark:border-emerald-700 bg-emerald-50/40 dark:bg-emerald-950/20 shadow-xs ring-1 ring-emerald-500/20"
                        : isDismissed
                          ? "border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-900/30 opacity-60"
                          : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/70 shadow-2xs hover:border-violet-200 dark:hover:border-violet-900"
                    }`}
                  >
                    {/* Header row */}
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-bold border ${sevConfig.badge}`}
                        >
                          <Icon className="h-3 w-3" />
                          {t(`qualityGates.analyze.severities.${f.severity}`, sevConfig.label)}
                        </span>
                        <span className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                          {t(
                            `qualityGates.analyze.categories.${f.category}`,
                            CATEGORY_LABELS[f.category] || f.category,
                          )}
                        </span>
                        <span className="font-mono text-[10px] font-bold text-slate-400">
                          {f.id}
                        </span>
                      </div>

                      <div className="flex items-center gap-2">
                        {isAccepted ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-700">
                            <Check className="h-3 w-3" />{" "}
                            {t("qualityGates.analyze.accepted", "Aceptada")}
                          </span>
                        ) : isDismissed ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
                            <Ban className="h-3 w-3" />{" "}
                            {t("qualityGates.analyze.discarded", "Descartada")}
                          </span>
                        ) : (
                          <span className="text-[11px] text-amber-600 dark:text-amber-400 font-medium">
                            ● {t("qualityGates.analyze.pending", "Pendiente")}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* Locations pill */}
                    {f.locations && f.locations.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {f.locations.map((loc, idx) => (
                          <span
                            key={idx}
                            className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10px] font-mono text-slate-600 dark:text-slate-300"
                          >
                            📍 {loc}
                          </span>
                        ))}
                      </div>
                    )}

                    {/* Summary */}
                    <p className="text-xs font-medium text-slate-800 dark:text-slate-200 leading-relaxed">
                      {f.summary}
                    </p>

                    {/* Recommendation Card & Action Buttons */}
                    {f.recommendation && (
                      <div className="space-y-2.5">
                        <div className="p-3 rounded-lg bg-violet-50/60 dark:bg-violet-950/30 border border-violet-100 dark:border-violet-900/40 text-xs text-slate-700 dark:text-slate-300 leading-relaxed">
                          {f.recommendation}
                        </div>

                        {/* Interactive Buttons for User Decision */}
                        <div className="flex items-center justify-end gap-2 pt-1">
                          {isAccepted ? (
                            <button
                              onClick={() => handleResetFinding(f.id)}
                              className="inline-flex items-center gap-1 text-[11px] text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 font-medium px-2 py-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                            >
                              <RotateCcw className="h-3 w-3" />{" "}
                              {t("qualityGates.analyze.undo", "Deshacer")}
                            </button>
                          ) : isDismissed ? (
                            <button
                              onClick={() => handleAcceptFinding(f.id)}
                              className="inline-flex items-center gap-1 text-[11px] text-violet-600 dark:text-violet-400 hover:underline font-medium px-2 py-1 rounded hover:bg-violet-50 dark:hover:bg-violet-950/50 transition cursor-pointer"
                            >
                              <Check className="h-3 w-3" />{" "}
                              {t("qualityGates.analyze.accept", "Aceptar")}
                            </button>
                          ) : (
                            <>
                              <button
                                onClick={() => handleDismissFinding(f.id)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg transition border border-slate-200 dark:border-slate-700 cursor-pointer"
                              >
                                <Ban className="h-3 w-3 text-slate-400" />
                                {t("qualityGates.analyze.discard", "Descartar")}
                              </button>
                              <button
                                onClick={() => handleAcceptFinding(f.id)}
                                className="inline-flex items-center gap-1.5 px-3 py-1 text-[11px] font-semibold text-white bg-violet-600 hover:bg-violet-700 rounded-lg transition shadow-2xs cursor-pointer"
                              >
                                <Check className="h-3.5 w-3.5" />
                                {t("qualityGates.analyze.accept", "Aceptar")}
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Footer: Summary & Apply Remediations Button */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-slate-900/90 text-xs">
          <div className="flex items-center gap-2 text-slate-600 dark:text-slate-400">
            {acceptedFindingIds.length > 0 && (
              <span className="inline-flex items-center gap-1.5 font-medium text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="h-4 w-4" />
                <strong>{acceptedFindingIds.length}</strong>{" "}
                {t("qualityGates.analyze.accepted", "seleccionadas")}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            <button
              onClick={onClose}
              className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700/80 text-slate-700 dark:text-slate-300 font-medium transition cursor-pointer"
            >
              {t("common.close", "Cerrar")}
            </button>

            <button
              onClick={handleApplyBatch}
              disabled={acceptedFindingIds.length === 0 || applying || applyDisabled}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-bold shadow-sm transition-all cursor-pointer ${
                acceptedFindingIds.length > 0
                  ? "bg-gradient-to-r from-violet-600 via-indigo-600 to-violet-700 hover:from-violet-500 hover:to-indigo-600 text-white shadow-violet-500/25 animate-pulse"
                  : "bg-slate-200 dark:bg-slate-800 text-slate-400 dark:text-slate-500 cursor-not-allowed"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              {applying
                ? t("qualityGates.analyze.applying", "Aplicando...")
                : `${t("qualityGates.analyze.apply", "Aplicar Remediaciones")} (${acceptedFindingIds.length})`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
