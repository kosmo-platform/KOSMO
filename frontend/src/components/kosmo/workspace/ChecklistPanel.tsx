import React, { useState, useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  ClipboardCheck,
  X,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Clock,
  Shield,
  Layers,
  Sparkles,
  ChevronDown,
  ChevronRight,
  Filter,
  Wand2,
  Loader2,
  CheckSquare,
  Square,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import {
  generateChecklist,
  getLatestChecklist,
  updateChecklistItems,
  applyChecklistRemediations,
} from "@/lib/api/api";
import type {
  ChecklistItem,
  ChecklistResponse,
  ChecklistFocus,
  ChecklistItemStatus,
} from "@/lib/types";

interface ChecklistPanelProps {
  isOpen: boolean;
  onClose: () => void;
  projectId: string;
  docKey: string;
  specId?: string | null;
  specName?: string | null;
  phaseLabel: string;
  onApplyRemediations?: (checklistId: string, failedItemIds: string[]) => void;
  onDocumentUpdated?: (newMarkdownContent?: string) => void;
  applyDisabled?: boolean;
}

export function ChecklistPanel({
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
}: ChecklistPanelProps) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const FOCUS_OPTIONS: { id: ChecklistFocus; label: string }[] = useMemo(
    () => [
      { id: "general", label: t("qualityGates.checklist.focusAreas.general", "General") },
      {
        id: "security",
        label: t("qualityGates.checklist.focusAreas.security", "Seguridad y Privacidad"),
      },
      { id: "ux", label: t("qualityGates.checklist.focusAreas.ux", "UX y Flujos de Usuario") },
      {
        id: "data",
        label: t("qualityGates.checklist.focusAreas.data", "Modelo de Datos y Reglas"),
      },
      {
        id: "performance",
        label: t("qualityGates.checklist.focusAreas.performance", "Rendimiento y Escalabilidad"),
      },
      { id: "api", label: t("qualityGates.checklist.focusAreas.api", "APIs e Integración") },
      {
        id: "accessibility",
        label: t("qualityGates.checklist.focusAreas.accessibility", "Accesibilidad"),
      },
    ],
    [t],
  );

  const [checklist, setChecklist] = useState<ChecklistResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [generating, setGenerating] = useState<boolean>(false);
  const [remediating, setRemediating] = useState<boolean>(false);
  const [selectedFocus, setSelectedFocus] = useState<ChecklistFocus>("general");
  const [collapsedDimensions, setCollapsedDimensions] = useState<Record<string, boolean>>({});
  const [selectedForRemediation, setSelectedForRemediation] = useState<Record<string, boolean>>({});
  const [remediationToast, setRemediationToast] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [activeTabFilter, setActiveTabFilter] = useState<"all" | ChecklistItemStatus>("all");

  // Load latest checklist on mount / open
  useEffect(() => {
    if (!isOpen || !token || !projectId) return;

    let isMounted = true;
    setLoading(true);
    setErrorMsg(null);
    getLatestChecklist(token, projectId, docKey, specId)
      .then((data) => {
        if (isMounted) {
          setChecklist(data);
          if (data?.focus) {
            setSelectedFocus(data.focus as ChecklistFocus);
          }
          // Auto-select all failed items for remediation
          const failedMap: Record<string, boolean> = {};
          data?.items?.forEach((it) => {
            if (it.status === "failed") {
              failedMap[it.id] = true;
            }
          });
          setSelectedForRemediation(failedMap);
        }
      })
      .catch((err) => {
        console.error("Error loading checklist:", err);
        if (isMounted) {
          setErrorMsg(t("qualityGates.checklist.loadError", "No se pudo cargar el checklist."));
        }
      })
      .finally(() => {
        if (isMounted) setLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [isOpen, token, projectId, docKey, specId, t]);

  const handleGenerate = async (focusToUse = selectedFocus) => {
    if (!token || !projectId || generating) return;
    setGenerating(true);
    setErrorMsg(null);
    try {
      const data = await generateChecklist(token, projectId, docKey, specId, focusToUse);
      setChecklist(data);
      setSelectedForRemediation({});
    } catch (err) {
      console.error("Error generating checklist:", err);
      setErrorMsg(t("qualityGates.checklist.generateError"));
    } finally {
      setGenerating(false);
    }
  };

  const handleToggleItemStatus = async (itemId: string, newStatus: ChecklistItemStatus) => {
    if (!checklist || !token) return;

    const updatedItems = checklist.items.map((it) => {
      if (it.id === itemId) {
        return { ...it, status: newStatus };
      }
      return it;
    });

    const satisfiedCount = updatedItems.filter((it) => it.status === "satisfied").length;
    setChecklist({
      ...checklist,
      items: updatedItems,
      satisfied_items: satisfiedCount,
    });

    // Auto-update remediation selection
    if (newStatus === "failed") {
      setSelectedForRemediation((prev) => ({ ...prev, [itemId]: true }));
    } else {
      setSelectedForRemediation((prev) => {
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
    }

    try {
      await updateChecklistItems(token, checklist.id, updatedItems);
    } catch (err) {
      console.error("Error saving checklist status:", err);
    }
  };

  const handleToggleRemediationSelect = (itemId: string) => {
    setSelectedForRemediation((prev) => ({
      ...prev,
      [itemId]: !prev[itemId],
    }));
  };

  const handleApplyRemediations = async () => {
    if (!checklist || !token || remediating) return;
    const failedIds = Object.keys(selectedForRemediation).filter(
      (id) => selectedForRemediation[id],
    );
    if (failedIds.length === 0) return;

    if (onApplyRemediations) {
      onClose();
      onApplyRemediations(checklist.id, failedIds);
      return;
    }

    setRemediating(true);
    setErrorMsg(null);
    try {
      const updatedChecklist = await applyChecklistRemediations(
        token,
        projectId,
        checklist.id,
        docKey,
        specId,
        failedIds,
      );
      setChecklist(updatedChecklist);
      setSelectedForRemediation({});
      setRemediationToast(
        t("qualityGates.checklist.remediateAppliedCount", { count: failedIds.length }),
      );
      setTimeout(() => setRemediationToast(null), 4000);

      // Notify parent to refresh document in PhaseEditor / Workspace
      if (onDocumentUpdated) {
        onDocumentUpdated(updatedChecklist.updated_content || undefined);
      }
    } catch (err) {
      console.error("Error applying checklist remediations:", err);
      setErrorMsg(t("qualityGates.checklist.applyError"));
    } finally {
      setRemediating(false);
    }
  };

  // Group items by dimension
  const groupedItems = useMemo(() => {
    if (!checklist?.items) return {};
    const groups: Record<string, ChecklistItem[]> = {};

    const filtered = checklist.items.filter((it) => {
      if (activeTabFilter === "all") return true;
      return it.status === activeTabFilter;
    });

    filtered.forEach((it) => {
      const dim = it.dimension || "Completeness";
      if (!groups[dim]) groups[dim] = [];
      groups[dim].push(it);
    });
    return groups;
  }, [checklist?.items, activeTabFilter]);

  const totalItems = checklist?.items?.length || 0;
  const satisfiedItems = checklist?.items?.filter((it) => it.status === "satisfied").length || 0;
  const failedItems = checklist?.items?.filter((it) => it.status === "failed").length || 0;
  const deferredItems = checklist?.items?.filter((it) => it.status === "deferred").length || 0;
  const pendingItems = checklist?.items?.filter((it) => it.status === "pending").length || 0;
  const progressPercent = totalItems > 0 ? Math.round((satisfiedItems / totalItems) * 100) : 0;

  if (!isOpen) return null;

  return (
    <div className="fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col bg-white dark:bg-slate-900 shadow-2xl border-l border-slate-200 dark:border-slate-800 animate-in slide-in-from-right duration-200">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/50">
        <div className="flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-blue-100 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400">
            <ClipboardCheck className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
              {t("qualityGates.checklist.fullTitle", "Checklist de Calidad")}
              {specName && (
                <span className="text-xs px-2 py-0.5 rounded-full bg-slate-200/80 dark:bg-slate-800 font-normal text-slate-600 dark:text-slate-300">
                  {specName}
                </span>
              )}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">{phaseLabel}</p>
          </div>
        </div>
        <button
          onClick={onClose}
          className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:text-slate-200 transition"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      {/* Focus selector bar */}
      <div className="flex items-center justify-between gap-2 px-5 py-3 border-b border-slate-100 dark:border-slate-800 bg-white dark:bg-slate-900 text-xs">
        <div className="flex items-center gap-2">
          <Filter className="h-3.5 w-3.5 text-slate-400" />
          <span className="font-medium text-slate-600 dark:text-slate-400">
            {t("qualityGates.checklist.focus", "Foco:")}
          </span>
          <select
            value={selectedFocus}
            onChange={(e) => setSelectedFocus(e.target.value as ChecklistFocus)}
            className="rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1 text-xs text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500"
          >
            {FOCUS_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        <button
          onClick={() => handleGenerate(selectedFocus)}
          disabled={generating}
          className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 hover:bg-blue-700 px-3 py-1.5 font-semibold text-white shadow-xs disabled:opacity-50 transition"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${generating ? "animate-spin" : ""}`} />
          {generating
            ? t("qualityGates.checklist.generating", "Generando...")
            : checklist
              ? t("qualityGates.checklist.regenerate", "Regenerar")
              : t("qualityGates.checklist.generate", "Generar Checklist")}
        </button>
      </div>

      {/* Progress & Stats Bar */}
      {checklist && (
        <div className="px-5 py-3.5 bg-slate-50/80 dark:bg-slate-800/40 border-b border-slate-100 dark:border-slate-800">
          <div className="flex items-center justify-between text-xs mb-1.5">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              {t("qualityGates.checklist.progress", "Progreso")}
            </span>
            <span className="font-bold text-blue-600 dark:text-blue-400">
              {satisfiedItems} / {totalItems} ({progressPercent}%)
            </span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
            <div
              className={`h-full transition-all duration-300 ${
                progressPercent === 100
                  ? "bg-emerald-500"
                  : progressPercent > 50
                    ? "bg-blue-600"
                    : "bg-amber-500"
              }`}
              style={{ width: `${progressPercent}%` }}
            />
          </div>

          {/* Filter tabs */}
          <div className="flex gap-2 mt-3 text-xs">
            <button
              onClick={() => setActiveTabFilter("all")}
              className={`px-2.5 py-1 rounded-md font-medium transition ${
                activeTabFilter === "all"
                  ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                  : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400"
              }`}
            >
              {t("myWorkspace.allTags", "Todos")} ({totalItems})
            </button>
            <button
              onClick={() => setActiveTabFilter("pending")}
              className={`px-2.5 py-1 rounded-md font-medium transition ${
                activeTabFilter === "pending"
                  ? "bg-amber-600 text-white"
                  : "bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300"
              }`}
            >
              {t("qualityGates.checklist.pending", "Pendientes")} ({pendingItems})
            </button>
            <button
              onClick={() => setActiveTabFilter("satisfied")}
              className={`px-2.5 py-1 rounded-md font-medium transition ${
                activeTabFilter === "satisfied"
                  ? "bg-emerald-600 text-white"
                  : "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300"
              }`}
            >
              {t("qualityGates.checklist.passed", "Pasaron")} ({satisfiedItems})
            </button>
            {failedItems > 0 && (
              <button
                onClick={() => setActiveTabFilter("failed")}
                className={`px-2.5 py-1 rounded-md font-medium transition ${
                  activeTabFilter === "failed"
                    ? "bg-rose-600 text-white"
                    : "bg-rose-50 text-rose-700 dark:bg-rose-950/40 dark:text-rose-300"
                }`}
              >
                {t("qualityGates.checklist.failed", "Fallaron")} ({failedItems})
              </button>
            )}
            {deferredItems > 0 && (
              <button
                onClick={() => setActiveTabFilter("deferred")}
                className={`px-2.5 py-1 rounded-md font-medium transition ${
                  activeTabFilter === "deferred"
                    ? "bg-slate-600 text-white"
                    : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                {t("qualityGates.checklist.deferred", "Diferidos")} ({deferredItems})
              </button>
            )}
          </div>
        </div>
      )}

      {/* Content List */}
      <div className="flex-1 overflow-y-auto p-5 space-y-5">
        {errorMsg && (
          <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800/60 text-rose-800 dark:text-rose-200 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs font-medium">
              <AlertCircle className="h-4 w-4 text-rose-600 dark:text-rose-400 shrink-0" />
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
            <RefreshCw className="h-8 w-8 animate-spin mb-3 text-blue-500" />
            <p className="text-sm">
              {t("qualityGates.checklist.loading", "Cargando checklist...")}
            </p>
          </div>
        ) : generating ? (
          <div className="flex flex-col items-center justify-center py-16 text-slate-400 text-center">
            <Sparkles className="h-10 w-10 animate-bounce mb-3 text-blue-500" />
            <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
              {t("qualityGates.checklist.generating", "Auditando requisitos...")}
            </p>
          </div>
        ) : !checklist || checklist.items.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-center">
            <div className="grid h-12 w-12 place-items-center rounded-2xl bg-blue-50 dark:bg-blue-950/40 text-blue-600 dark:text-blue-400 mb-3">
              <ClipboardCheck className="h-6 w-6" />
            </div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
              {t("qualityGates.checklist.emptyTitle", "No hay checklist generado aún")}
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-sm">
              {t(
                "qualityGates.checklist.emptyDesc",
                "Genera un checklist personalizado para validar la calidad de los requisitos.",
              )}
            </p>
            <button
              onClick={() => handleGenerate()}
              className="mt-4 inline-flex items-center gap-2 rounded-lg bg-blue-600 hover:bg-blue-700 px-4 py-2 text-xs font-semibold text-white shadow-sm transition"
            >
              <Sparkles className="h-4 w-4" />
              {t("qualityGates.checklist.generateNow", "Generar Checklist Ahora")}
            </button>
          </div>
        ) : Object.keys(groupedItems).length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-500">
            {t("myWorkspace.noMatches", "Sin criterios con el filtro seleccionado.")}
          </div>
        ) : (
          Object.entries(groupedItems).map(([dimension, items]) => {
            const isCollapsed = collapsedDimensions[dimension];
            const dimSatisfied = items.filter((i) => i.status === "satisfied").length;

            return (
              <div
                key={dimension}
                className="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900/60 shadow-2xs overflow-hidden"
              >
                {/* Dimension Header */}
                <button
                  onClick={() =>
                    setCollapsedDimensions((prev) => ({
                      ...prev,
                      [dimension]: !prev[dimension],
                    }))
                  }
                  className="flex w-full items-center justify-between px-4 py-2.5 bg-slate-50/80 dark:bg-slate-800/60 border-b border-slate-100 dark:border-slate-800 hover:bg-slate-100/60 dark:hover:bg-slate-800 transition text-left"
                >
                  <div className="flex items-center gap-2">
                    {isCollapsed ? (
                      <ChevronRight className="h-4 w-4 text-slate-400" />
                    ) : (
                      <ChevronDown className="h-4 w-4 text-slate-400" />
                    )}
                    <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
                      {dimension}
                    </span>
                  </div>
                  <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                    {dimSatisfied}/{items.length}
                  </span>
                </button>

                {/* Dimension Items */}
                {!isCollapsed && (
                  <div className="divide-y divide-slate-100 dark:divide-slate-800/60">
                    {items.map((item) => {
                      const isSatisfied = item.status === "satisfied";
                      const isFailed = item.status === "failed";
                      const isDeferred = item.status === "deferred";
                      const isPending = item.status === "pending";

                      return (
                        <div
                          key={item.id}
                          className={`p-3.5 transition flex items-start gap-3 ${
                            isSatisfied
                              ? "bg-emerald-50/20 dark:bg-emerald-950/10"
                              : isFailed
                                ? "bg-rose-50/20 dark:bg-rose-950/10"
                                : isDeferred
                                  ? "bg-slate-50/60 dark:bg-slate-800/20 opacity-80"
                                  : "hover:bg-slate-50/50 dark:hover:bg-slate-800/30"
                          }`}
                        >
                          {/* Checkbox */}
                          <button
                            onClick={() =>
                              handleToggleItemStatus(item.id, isSatisfied ? "pending" : "satisfied")
                            }
                            className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded border transition ${
                              isSatisfied
                                ? "bg-emerald-600 border-emerald-600 text-white"
                                : isFailed
                                  ? "bg-rose-600 border-rose-600 text-white"
                                  : "border-slate-300 dark:border-slate-600 hover:border-blue-500 bg-white dark:bg-slate-800"
                            }`}
                          >
                            {isSatisfied && <CheckCircle2 className="h-3.5 w-3.5 stroke-[3]" />}
                            {isFailed && <AlertCircle className="h-3.5 w-3.5 stroke-[3]" />}
                          </button>

                          {/* Item Body */}
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2 mb-1">
                              <span className="font-mono text-[10px] font-bold text-slate-400">
                                {item.id}
                              </span>
                              {item.reference && (
                                <span className="inline-block rounded px-1.5 py-0.2 bg-slate-100 dark:bg-slate-800 text-[10px] font-medium text-slate-600 dark:text-slate-300">
                                  {item.reference}
                                </span>
                              )}
                              {item.scenario_type && item.scenario_type !== "primary" && (
                                <span className="inline-block rounded px-1.5 py-0.2 bg-blue-50 dark:bg-blue-950/40 text-[10px] font-medium text-blue-600 dark:text-blue-400">
                                  {item.scenario_type}
                                </span>
                              )}
                            </div>

                            <p
                              className={`text-xs leading-relaxed ${
                                isSatisfied
                                  ? "line-through text-slate-400 dark:text-slate-500"
                                  : "text-slate-800 dark:text-slate-200"
                              }`}
                            >
                              {item.question}
                            </p>

                            {/* Quick status actions */}
                            <div className="flex items-center justify-between mt-2 pt-1">
                              <div className="flex items-center gap-2">
                                <button
                                  onClick={() => handleToggleItemStatus(item.id, "satisfied")}
                                  className={`text-[11px] font-medium transition ${
                                    isSatisfied
                                      ? "text-emerald-600 font-bold"
                                      : "text-slate-400 hover:text-emerald-600"
                                  }`}
                                >
                                  ✓ {t("qualityGates.checklist.satisfied", "Satisfecho")}
                                </button>
                                <span className="text-slate-300 dark:text-slate-700">·</span>
                                <button
                                  onClick={() => handleToggleItemStatus(item.id, "failed")}
                                  className={`text-[11px] font-medium transition ${
                                    isFailed
                                      ? "text-rose-600 font-bold"
                                      : "text-slate-400 hover:text-rose-600"
                                  }`}
                                >
                                  ✗ {t("qualityGates.checklist.failed", "No cumple")}
                                </button>
                                <span className="text-slate-300 dark:text-slate-700">·</span>
                                <button
                                  onClick={() => handleToggleItemStatus(item.id, "pending")}
                                  className={`text-[11px] font-medium transition ${
                                    isPending
                                      ? "text-blue-600 font-bold"
                                      : "text-slate-400 hover:text-blue-600"
                                  }`}
                                >
                                  ↺ {t("qualityGates.checklist.pending", "Pendiente")}
                                </button>
                                <span className="text-slate-300 dark:text-slate-700">·</span>
                                <button
                                  onClick={() => handleToggleItemStatus(item.id, "deferred")}
                                  className={`text-[11px] font-medium transition ${
                                    isDeferred
                                      ? "text-slate-700 dark:text-slate-200 font-bold"
                                      : "text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                                  }`}
                                >
                                  ↳ {t("qualityGates.checklist.defer", "Diferir")}
                                </button>
                              </div>

                              {isFailed && (
                                <button
                                  onClick={() => handleToggleRemediationSelect(item.id)}
                                  className={`inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded border transition cursor-pointer ${
                                    selectedForRemediation[item.id]
                                      ? "bg-rose-100 dark:bg-rose-950/60 border-rose-300 dark:border-rose-800 text-rose-800 dark:text-rose-300 font-semibold"
                                      : "bg-slate-50 dark:bg-slate-800/80 border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-700"
                                  }`}
                                >
                                  {selectedForRemediation[item.id] ? (
                                    <CheckSquare className="h-3 w-3 text-rose-600" />
                                  ) : (
                                    <Square className="h-3 w-3 text-slate-400" />
                                  )}
                                  <span>
                                    {selectedForRemediation[item.id]
                                      ? t("qualityGates.checklist.selected", "Seleccionado")
                                      : t(
                                          "qualityGates.checklist.selectToRemediate",
                                          "Seleccionar",
                                        )}
                                  </span>
                                </button>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Batch Remediation Bar (PoC) */}
      {failedItems > 0 && (
        <div className="p-3.5 border-t border-rose-200 dark:border-rose-900/60 bg-rose-50/70 dark:bg-rose-950/30 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs text-rose-900 dark:text-rose-200">
            <Wand2 className="h-4 w-4 text-rose-600 dark:text-rose-400 shrink-0" />
            <span>
              <strong>{failedItems}</strong>{" "}
              {t("qualityGates.checklist.criteriaFailed", {
                count: failedItems,
                defaultValue: "{{count}} criterio(s) no cumplen",
              })}
              .{" "}
              <span className="text-rose-700/80 dark:text-rose-300/80">
                ({Object.values(selectedForRemediation).filter(Boolean).length})
              </span>
            </span>
          </div>

          <button
            onClick={handleApplyRemediations}
            disabled={
              remediating ||
              applyDisabled ||
              Object.values(selectedForRemediation).filter(Boolean).length === 0
            }
            title={applyDisabled ? t("codegen.readOnlyWhileGenerating") : undefined}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 disabled:opacity-50 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition"
          >
            {remediating ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{t("qualityGates.checklist.remediating", "Aplicando correcciones...")}</span>
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5" />
                <span>
                  {t("qualityGates.checklist.remediate", "Corregir con IA")} (
                  {Object.values(selectedForRemediation).filter(Boolean).length})
                </span>
              </>
            )}
          </button>
        </div>
      )}

      {/* Toast Notification */}
      {remediationToast && (
        <div className="absolute bottom-16 left-1/2 -translate-x-1/2 z-50 rounded-full bg-emerald-700 text-white px-4 py-2 text-xs shadow-lg flex items-center gap-2 animate-in fade-in slide-in-from-bottom-4 duration-300">
          <CheckCircle2 className="h-4 w-4 text-white" />
          <span>{remediationToast}</span>
        </div>
      )}

      {/* Footer info */}
      <div className="p-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 text-xs text-slate-500 dark:text-slate-400 flex items-center justify-between">
        <span>
          {t(
            "qualityGates.checklist.savedAuto",
            "Los cambios de estado se guardan automáticamente.",
          )}
        </span>
        <button
          onClick={onClose}
          className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 font-medium transition"
        >
          {t("common.close", "Cerrar")}
        </button>
      </div>
    </div>
  );
}
