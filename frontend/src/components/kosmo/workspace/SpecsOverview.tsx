import { useState } from "react";
import { specDisplayName } from "@/lib/spec-labels";
import {
  Layers,
  Sparkles,
  ArrowRight,
  CheckCircle2,
  Circle,
  ClipboardList,
  Terminal,
  Compass,
  GitFork,
  Lock,
  MessageSquare,
} from "lucide-react";
import type { DocKey, SpecRef } from "@/lib/types";
import { DOCS } from "@/lib/constants";
import {
  getUserFacingSpecificationDocumentKeys,
  getUserFacingSpecificationPhases,
  useSddWorkflowCatalog,
} from "@/hooks/use-sdd-workflow-catalog";
import { docKey } from "@/lib/storage";
import { Badge, isSpecOrderUnlocked } from "@/components/kosmo/common";

import { useTranslation } from "react-i18next";

/* ── Helpers ── */

function getDependencies(spec: SpecRef, allSpecs: SpecRef[] = []): string | null {
  const idToName: Record<string, string> = {};
  for (const s of allSpecs) {
    if (s.id) idToName[s.id] = specDisplayName(s);
    idToName[s.name] = specDisplayName(s);
  }

  const resolveName = (val: string): string => idToName[val.trim()] ?? val;

  if (spec.dependencies) {
    if (Array.isArray(spec.dependencies) && spec.dependencies.length > 0) {
      const names = spec.dependencies
        .map((d: unknown) => {
          const raw =
            typeof d === "string" ? d : (d as { name?: string })?.name || JSON.stringify(d);
          return resolveName(raw);
        })
        .filter(Boolean);
      if (names.length > 0) return names.join(", ");
    }
    if (typeof spec.dependencies === "string" && spec.dependencies.trim()) {
      const parts = spec.dependencies.split(",").map((p) => resolveName(p.trim()));
      return parts.join(", ");
    }
  }
  if (spec.description && typeof spec.description === "string") {
    const match =
      spec.description.match(/-\s*\*\*Dependencias:\*\*\s*([^\n]+)/i) ||
      spec.description.match(/\*\*Dependencias:\*\*\s*([^\n]+)/i) ||
      spec.description.match(/Dependencias:\s*([^\n]+)/i);
    if (match) return match[1].trim();
  }
  return null;
}

function getCleanDescription(description?: string): string {
  if (!description) return "";
  return description
    .replace(/-\s*\*\*Dependencias:\*\*\s*([^\n]+)/gi, "")
    .replace(/\*\*Dependencias:\*\*\s*([^\n]+)/gi, "")
    .trim();
}

const INDICATOR_BADGE_CLASSES: Record<string, string> = {
  overview:
    "bg-orange-100 dark:bg-orange-950/60 text-orange-700 dark:text-orange-300 ring-1 ring-orange-200 dark:ring-orange-800",
  requirements:
    "bg-indigo-100 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 ring-1 ring-indigo-200 dark:ring-indigo-800",
  code: "bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 ring-1 ring-emerald-200 dark:ring-emerald-800",
};

/* ── Main Component ── */

export function SpecsOverview({
  projectId,
  specs,
  generated,
  generatedLoaded,
  locked = false,
  strictSpecOrder = true,
  onNavigateSpec,
  onGenerateSpecs,
  chatOpen,
  onToggleChat,
}: {
  projectId: string;
  specs: SpecRef[];
  generated: Record<string, boolean>;
  generatedLoaded: boolean;
  locked?: boolean;
  strictSpecOrder?: boolean;
  onNavigateSpec: (specId: string, doc: DocKey) => void;
  onGenerateSpecs?: () => void;
  chatOpen?: boolean;
  onToggleChat?: () => void;
}) {
  const { t } = useTranslation();
  const sddCatalog = useSddWorkflowCatalog();
  const userFacingSpecPhases = getUserFacingSpecificationPhases(sddCatalog);
  const userFacingSpecDocKeys = getUserFacingSpecificationDocumentKeys(sddCatalog);
  const hasSpecs = specs.length > 0;

  /* ── Empty State ── */
  if (!hasSpecs) {
    return (
      <div className="flex flex-col items-center justify-center h-full text-center px-6 py-16">
        {/* Decorative icon */}
        <div className="relative mb-6">
          <div className="h-20 w-20 rounded-2xl bg-gradient-to-br from-indigo-100 to-violet-100 grid place-items-center shadow-sm">
            <Layers className="h-10 w-10 text-indigo-500" />
          </div>
          <div className="absolute -bottom-1 -right-1 h-7 w-7 rounded-lg bg-emerald-100 grid place-items-center shadow-sm border-2 border-white">
            <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
          </div>
        </div>

        <h2 className="text-xl font-semibold text-slate-800 tracking-tight">
          {t("workspace.specsTitle")}
        </h2>
        <p className="mt-2 max-w-md text-sm text-muted-foreground leading-relaxed">
          {t("workspace.specsDesc")}
        </p>

        <p className="mt-8 text-xs text-slate-400">{t("workspace.specsFooter")}</p>
      </div>
    );
  }

  /* ── Cards Grid ── */
  return (
    <div className="h-full overflow-y-auto kosmo-scroll px-4 sm:px-6 py-6 w-full">
      <div className="w-full transition-all duration-300">
        {/* Header */}
        <div className="mb-6 px-1 flex items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-800 tracking-tight">
              {t("workspace.productSpecs")}
            </h2>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("workspace.modulesIdentified", { count: specs.length })}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {onToggleChat && (
              <button
                onClick={onToggleChat}
                className={`inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs font-medium transition-colors ${
                  chatOpen
                    ? "bg-indigo-50 text-indigo-700 border-indigo-200"
                    : "bg-card text-slate-600 hover:bg-slate-50 hover:border-slate-300"
                }`}
              >
                <MessageSquare className="h-3.5 w-3.5" />
                <span>{t("workspace.chat")}</span>
              </button>
            )}
            {onGenerateSpecs && specs.length > 0 && (
              <button
                onClick={onGenerateSpecs}
                disabled={locked}
                title={
                  locked
                    ? "Solo lectura durante la generación de código"
                    : t(
                        "workspace.regenerateSpecsTooltip",
                        "Regenerate product specifications with AI",
                      )
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/90 dark:bg-indigo-950/80 px-3 py-1.5 text-xs font-semibold text-indigo-700 dark:text-indigo-300 shadow-2xs hover:bg-indigo-100 dark:hover:bg-indigo-900 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
                <span>{t("workspace.regenerate", "Regenerar")}</span>
              </button>
            )}
          </div>
        </div>

        {/* List Layout (Rows) */}
        <div className="flex flex-col space-y-4">
          {specs.map((spec) => {
            const completedPhases = userFacingSpecDocKeys.filter(
              (dk) => generatedLoaded && !!generated[docKey(spec.id, dk)],
            ).length;
            const totalPhases = userFacingSpecDocKeys.length;
            const allDone = completedPhases === totalPhases;
            const progressPercent = Math.round((completedPhases / totalPhases) * 100);
            const deps = getDependencies(spec, specs);
            const specUnlocked = isSpecOrderUnlocked(
              specs,
              generated,
              generatedLoaded,
              spec.id,
              strictSpecOrder,
            );

            const handleSpecClick = () => {
              if (!specUnlocked) return;
              // Expand the spec folder in the sidebar
              const storageKey = `kosmo.project.${projectId}.openSpecs`;
              try {
                const current = JSON.parse(localStorage.getItem(storageKey) || "{}");
                const next = { ...current, [spec.id]: true };
                localStorage.setItem(storageKey, JSON.stringify(next));
                window.dispatchEvent(
                  new CustomEvent("kosmo:local", { detail: { key: storageKey, value: next } }),
                );
              } catch (err) {
                console.error("Failed to update openSpecs", err);
              }
              // Navigate to overview
              onNavigateSpec(spec.id, "overview");
            };

            return (
              <button
                key={spec.id}
                onClick={handleSpecClick}
                disabled={!specUnlocked}
                title={!specUnlocked ? t("apiErrors.spec_out_of_order") : undefined}
                className={`group relative flex flex-col sm:flex-row sm:items-center justify-between text-left rounded-2xl border border-border bg-card p-5 shadow-sm transition-all duration-200 gap-6 w-full ${
                  specUnlocked
                    ? "hover:shadow-md hover:border-indigo-200 hover:ring-1 hover:ring-indigo-100 active:scale-[0.99] cursor-pointer"
                    : "opacity-60 cursor-not-allowed"
                }`}
              >
                {/* Left side: Icon + Title + Description + Dependencies */}
                <div className="flex items-start gap-4 flex-1 min-w-0">
                  <div
                    className={`grid h-12 w-12 shrink-0 place-items-center rounded-xl transition ${
                      !specUnlocked
                        ? "bg-slate-100 text-slate-400"
                        : allDone
                          ? "bg-emerald-100 text-emerald-600"
                          : "bg-indigo-50 text-indigo-600 group-hover:bg-indigo-100"
                    }`}
                  >
                    {!specUnlocked ? (
                      <Lock className="h-6 w-6" />
                    ) : allDone ? (
                      <CheckCircle2 className="h-6 w-6" />
                    ) : (
                      <ClipboardList className="h-6 w-6" />
                    )}
                  </div>
                  <div className="flex-1 min-w-0">
                    <h3 className="text-base font-semibold text-slate-800 group-hover:text-indigo-700 transition-colors">
                      {specDisplayName(spec)}
                    </h3>
                    {getCleanDescription(spec.description) && (
                      <p className="mt-1.5 text-sm text-muted-foreground leading-relaxed">
                        {getCleanDescription(spec.description)}
                      </p>
                    )}
                    {deps && (
                      <div className="mt-2.5 flex items-center gap-1.5 text-xs font-medium">
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-indigo-50/90 dark:bg-indigo-950/70 border border-indigo-200/90 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300 font-semibold shadow-2xs">
                          <GitFork className="h-3.5 w-3.5 text-indigo-500" />
                          <span>
                            {t("workspace.dependencies", "Dependencias")}: {deps}
                          </span>
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Right side: Progress + Indicators */}
                <div className="flex flex-col sm:items-end shrink-0 w-full sm:w-64 gap-3 border-t sm:border-t-0 sm:border-l border-border pt-4 sm:pt-0 sm:pl-6 mt-2 sm:mt-0">
                  {/* Progress bar */}
                  <div className="w-full">
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
                        {t("workspace.progress", "Progreso")}
                      </span>
                      <span
                        className={`text-[11px] font-bold ${
                          allDone ? "text-emerald-600" : "text-slate-600"
                        }`}
                      >
                        {completedPhases}/{totalPhases} {t("workspace.phases", "Fases")}
                      </span>
                    </div>
                    <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          allDone ? "bg-emerald-500" : "bg-indigo-500"
                        }`}
                        style={{ width: `${progressPercent}%` }}
                      />
                    </div>
                  </div>

                  {/* Phase indicators */}
                  <div className="flex items-center gap-1.5 justify-end">
                    {userFacingSpecPhases.map((phase) => {
                      const key = phase.document_key as DocKey;
                      const label = phase.short_indicator || phase.phase_id[0]?.toUpperCase() || "";
                      const activeClass =
                        INDICATOR_BADGE_CLASSES[key] ?? INDICATOR_BADGE_CLASSES.overview;
                      const isGen = generatedLoaded && !!generated[docKey(spec.id, key)];
                      return (
                        <div
                          key={key}
                          title={`${t(`workspace.${key}`, DOCS[key].label)}: ${isGen ? t("workspace.generated", "Generado") : t("workspace.pending", "Pendiente")}`}
                          className={`grid h-7 w-7 place-items-center rounded-lg text-xs font-bold transition ${
                            isGen
                              ? activeClass
                              : "bg-slate-50 dark:bg-slate-900/50 text-slate-300 dark:text-slate-600 border border-slate-100 dark:border-slate-800"
                          }`}
                        >
                          {label}
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Arrow indicator on hover */}
                {specUnlocked && (
                  <div className="absolute right-5 top-1/2 -translate-y-1/2 opacity-0 group-hover:opacity-100 group-hover:translate-x-1 transition-all duration-200 hidden sm:block pointer-events-none">
                    <ArrowRight className="h-5 w-5 text-indigo-400" />
                  </div>
                )}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
