import * as React from "react";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";
import { useState, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { specDisplayName } from "@/lib/spec-labels";
import {
  ChevronRight,
  ChevronDown,
  Settings,
  Layers,
  Loader2,
  Github,
  Cpu,
  AlertTriangle,
  Wrench,
  BarChart3,
  Box,
  GitBranch,
  Bot,
  Folder,
  FolderOpen,
  Lock,
} from "lucide-react";
import type { DocKey, ProjectMeta, ProjectStatus, View } from "@/lib/types";
import { DOCS } from "@/lib/constants";
import {
  getLatestSddWorkflowCatalog,
  getUserFacingGlobalPhases,
  getUserFacingSpecificationDocumentKeys,
  useSddWorkflowCatalog,
} from "@/hooks/use-sdd-workflow-catalog";
import { docKey } from "@/lib/storage";
import { useLocal } from "@/hooks/use-local";
import { useGenerated, useProjectDisplayName, useProjectSpecs } from "@/hooks/use-project";

const TRUNCATED_TOOLTIP_DELAY_MS = 280;

/**
 * Renders a single-line truncated label and displays a floating popover with
 * the full text only when the text is visually overflowing with ellipsis.
 */
export function TruncatedTooltipText({
  text,
  className = "",
}: {
  text: string;
  className?: string;
}) {
  const textRef = useRef<HTMLSpanElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [popupPos, setPopupPos] = useState<{
    left: number;
    top: number;
    placement: "right" | "below";
  } | null>(null);

  useEffect(() => {
    const el = textRef.current;
    if (!el) return;
    // Bind hover to the full parent row so padding/icon edges around "..." keep the popup active.
    const trigger = el.parentElement ?? el;

    const clearTimer = () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };

    const hidePopup = () => {
      clearTimer();
      setPopupPos(null);
    };

    const schedulePopup = () => {
      if (el.scrollWidth <= el.clientWidth) return;
      clearTimer();
      timerRef.current = setTimeout(() => {
        if (el.scrollWidth <= el.clientWidth) return;
        const textRect = el.getBoundingClientRect();
        const triggerRect = trigger.getBoundingClientRect();
        const maxWidth = 280;
        const fitsRight = triggerRect.right + 10 + 180 <= window.innerWidth;
        setPopupPos(
          fitsRight
            ? {
                left: triggerRect.right + 10,
                top: Math.max(
                  12,
                  Math.min(textRect.top + textRect.height / 2, window.innerHeight - 24),
                ),
                placement: "right",
              }
            : {
                left: Math.max(8, Math.min(textRect.left, window.innerWidth - maxWidth - 8)),
                top: Math.min(triggerRect.bottom + 6, window.innerHeight - 40),
                placement: "below",
              },
        );
      }, TRUNCATED_TOOLTIP_DELAY_MS);
    };

    trigger.addEventListener("mouseenter", schedulePopup);
    trigger.addEventListener("mouseleave", hidePopup);
    trigger.addEventListener("mousedown", hidePopup);

    return () => {
      trigger.removeEventListener("mouseenter", schedulePopup);
      trigger.removeEventListener("mouseleave", hidePopup);
      trigger.removeEventListener("mousedown", hidePopup);
      clearTimer();
    };
  }, [text]);

  useEffect(() => {
    if (!popupPos) return;
    const close = () => setPopupPos(null);
    window.addEventListener("scroll", close, true);
    return () => window.removeEventListener("scroll", close, true);
  }, [popupPos]);

  return (
    <>
      <span ref={textRef} className={`truncate ${className}`.trim()}>
        {text}
      </span>
      {popupPos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            role="tooltip"
            style={{
              left: `${popupPos.left}px`,
              top: `${popupPos.top}px`,
              transform: popupPos.placement === "right" ? "translateY(-50%)" : undefined,
            }}
            className="fixed z-[10000] pointer-events-none max-w-[280px] break-words rounded-lg border border-border bg-popover px-2.5 py-1.5 text-xs font-medium leading-snug text-popover-foreground shadow-lg"
          >
            {text}
          </div>,
          document.body,
        )}
    </>
  );
}

export function SidebarProjectRow({
  project,
  isOpen,
  onToggle,
  isGenerating = false,
  onBlockedClick,
  isActive = false,
}: {
  project: ProjectMeta;
  isOpen: boolean;
  onToggle: () => void;
  isGenerating?: boolean;
  onBlockedClick?: () => void;
  isActive?: boolean;
}) {
  const name = useProjectDisplayName(project);
  const { t } = useTranslation();
  return (
    <button
      onClick={() => {
        if (isGenerating) {
          onBlockedClick?.();
          return;
        }
        onToggle();
      }}
      className={`group flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-sm font-medium transition ${
        isGenerating
          ? "bg-amber-50/70 text-amber-900 border border-amber-200 shadow-2xs cursor-not-allowed"
          : isActive
            ? "bg-indigo-50/80 text-indigo-900 font-semibold"
            : "text-slate-700 hover:bg-white hover:shadow-sm"
      }`}
      title={isGenerating ? t("codegen.projectGeneratingLocked", { name }) : undefined}
    >
      {isGenerating ? (
        <Loader2 className="h-3.5 w-3.5 text-amber-600 animate-spin shrink-0" />
      ) : isOpen ? (
        <ChevronDown className={`h-3.5 w-3.5 ${isActive ? "text-indigo-600" : "text-slate-400"}`} />
      ) : (
        <ChevronRight
          className={`h-3.5 w-3.5 ${isActive ? "text-indigo-600" : "text-slate-400"}`}
        />
      )}
      {isOpen && !isGenerating ? (
        <FolderOpen
          className={`h-4 w-4 shrink-0 ${isActive ? "text-indigo-600" : "text-indigo-500"}`}
        />
      ) : (
        <Folder
          className={`h-4 w-4 shrink-0 ${
            isGenerating ? "text-amber-500" : isActive ? "text-indigo-600" : "text-slate-400"
          }`}
        />
      )}
      <TruncatedTooltipText text={name} className="flex-1 text-left" />
      {isGenerating && (
        <span className="text-[10px] font-semibold text-amber-700 bg-amber-100/90 px-1.5 py-0.5 rounded shrink-0">
          {t("codegen.generatingShort")}
        </span>
      )}
    </button>
  );
}

export function SidebarItem({
  icon: Icon,
  label,
  active,
  collapsed,
  onClick,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  active?: boolean;
  collapsed?: boolean;
  onClick?: () => void;
}) {
  if (collapsed) {
    return (
      <button
        onClick={onClick}
        title={label}
        className={`grid h-8 w-8 place-items-center rounded-lg mx-auto transition-all ${
          active
            ? "bg-card text-indigo-700 font-medium shadow-sm border border-border"
            : "text-slate-600 hover:bg-slate-200/60 hover:text-slate-900"
        }`}
      >
        <Icon className={`h-4 w-4 ${active ? "text-indigo-600" : "text-slate-500"}`} />
      </button>
    );
  }

  return (
    <button
      onClick={onClick}
      className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm ${
        active ? "bg-card text-indigo-700 font-medium shadow-sm" : "text-slate-700 hover:bg-white"
      }`}
    >
      <Icon className={`h-4 w-4 ${active ? "text-indigo-600" : "text-muted-foreground"}`} />
      <span>{label}</span>
    </button>
  );
}

export function MenuItem({
  icon: Icon,
  label,
  onClick,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  onClick?: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
    >
      <Icon className="h-4 w-4 text-muted-foreground" />
      <span>{label}</span>
    </button>
  );
}

export function KpiCard({
  icon: Icon,
  label,
  value,
  sub,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string;
  sub?: string;
}) {
  return (
    <Card>
      <div className="flex items-center gap-2 text-muted-foreground text-xs">
        <Icon className="h-3.5 w-3.5" /> {label}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight">{value}</div>
      {sub && <div className="mt-1 text-[11px] text-muted-foreground">{sub}</div>}
    </Card>
  );
}

export function Donut({
  size,
  stroke,
  segments,
  centerLabel,
}: {
  size: number;
  stroke: number;
  segments: { start: number; end: number; color: string; label?: string; cost?: number }[];
  centerLabel?: string;
}) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const r = (size - stroke) / 2;
  const c = size / 2;
  const circ = 2 * Math.PI * r;
  const toDash = (start: number, end: number) => {
    const len = ((end - start) / 360) * circ;
    return `${len} ${circ - len}`;
  };

  const totalVal = segments.reduce((a, b) => a + (b.cost || 0), 0);

  // Active slice pointer coordinates
  let pointerInfo: {
    pInnerX?: number;
    pInnerY?: number;
    pOuterX: number;
    pOuterY: number;
    isRight: boolean;
    isBottom: boolean;
    seg: (typeof segments)[0];
  } | null = null;

  if (hoveredIdx !== null && segments[hoveredIdx]) {
    const s = segments[hoveredIdx];
    const midAngle = (s.start + s.end) / 2;
    const rad = (midAngle - 90) * (Math.PI / 180);
    const pOuterX = c + (r + 14) * Math.cos(rad);
    const pOuterY = c + (r + 14) * Math.sin(rad);

    pointerInfo = {
      pOuterX,
      pOuterY,
      isRight: Math.cos(rad) >= 0,
      isBottom: Math.sin(rad) >= 0,
      seg: s,
    };
  }

  return (
    <div
      className="relative flex items-center justify-center"
      style={{ width: size, height: size }}
    >
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        className="-rotate-90 overflow-visible"
      >
        <circle
          cx={c}
          cy={c}
          r={r}
          fill="none"
          stroke="currentColor"
          className="text-slate-100 dark:text-slate-800"
          strokeWidth={stroke}
        />
        {segments.map((s, i) => {
          const isHovered = hoveredIdx === i;
          return (
            <circle
              key={i}
              cx={c}
              cy={c}
              r={r}
              fill="none"
              stroke={s.color}
              strokeWidth={isHovered ? stroke + 6 : stroke}
              strokeDasharray={toDash(s.start, s.end)}
              strokeDashoffset={-(s.start / 360) * circ}
              strokeLinecap="butt"
              className="transition-all duration-200 cursor-pointer origin-center hover:opacity-95"
              onMouseEnter={() => setHoveredIdx(i)}
              onMouseLeave={() => setHoveredIdx(null)}
            />
          );
        })}
      </svg>

      {/* Center Label always fixed */}
      <div className="absolute inset-0 flex items-center justify-center text-center pointer-events-none">
        <div className="text-sm font-semibold tracking-tight text-slate-900 dark:text-slate-100">
          {centerLabel}
        </div>
      </div>

      {/* Floating Callout Mini Modal Tooltip */}
      {pointerInfo && (
        <div
          className="absolute z-40 pointer-events-none transition-all duration-200 ease-out"
          style={{
            left: `${(pointerInfo.pOuterX / size) * 100}%`,
            top: `${(pointerInfo.pOuterY / size) * 100}%`,
            transform: `translate(${pointerInfo.isRight ? "8px" : "calc(-100% - 8px)"}, ${pointerInfo.isBottom ? "0px" : "-100%"})`,
          }}
        >
          <div className="flex items-center gap-2.5 rounded-lg border border-slate-200/90 dark:border-slate-700 bg-white/95 dark:bg-slate-900/95 px-3 py-2 text-xs shadow-xl backdrop-blur-md whitespace-nowrap">
            <span
              className="h-2.5 w-2.5 rounded-full ring-2 ring-white dark:ring-slate-800 shadow-sm flex-shrink-0"
              style={{ background: pointerInfo.seg.color }}
            />
            <div className="flex flex-col">
              <span className="font-semibold text-slate-800 dark:text-slate-200 text-[11px] leading-tight">
                {pointerInfo.seg.label}
              </span>
              <div className="flex items-center gap-1.5 mt-0.5">
                <span className="font-bold text-slate-900 dark:text-slate-100 text-xs">
                  {fmtCost(pointerInfo.seg.cost || 0)}
                </span>
                {totalVal > 0 && pointerInfo.seg.cost ? (
                  <span className="rounded bg-indigo-50 dark:bg-indigo-950/60 px-1.5 py-0.2 text-[10px] font-semibold text-indigo-600 dark:text-indigo-300">
                    {((pointerInfo.seg.cost / totalVal) * 100).toFixed(0)}%
                  </span>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export function fmtTokens(n: number) {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return String(n);
}

export function fmtCost(val: number): string {
  if (!val || val === 0) return "$0.00";
  if (val < 0.01) {
    return `$${val.toFixed(4)}`;
  }
  return `$${val.toFixed(2)}`;
}

export function isSpecOrderUnlocked(
  specs: Array<{ id: string }>,
  generated: Record<string, boolean>,
  generatedLoaded: boolean,
  specId: string,
  strictSpecOrder = true,
): boolean {
  if (!strictSpecOrder) return true;
  const idx = specs.findIndex((s) => s.id === specId);
  if (idx <= 0) return true;
  if (!generatedLoaded) return false;
  return specs.slice(0, idx).every((s) => Boolean(generated[docKey(s.id, "code")]));
}

export function isSpecPhaseUnlockedFor(
  specs: Array<{ id: string }>,
  generated: Record<string, boolean>,
  generatedLoaded: boolean,
  specId: string,
  doc: DocKey,
  strictSpecOrder = true,
  specificationDocumentKeys?: DocKey[],
): boolean {
  if (!isSpecOrderUnlocked(specs, generated, generatedLoaded, specId, strictSpecOrder)) {
    return false;
  }
  const orderedSpecDocs =
    specificationDocumentKeys ??
    getUserFacingSpecificationDocumentKeys(getLatestSddWorkflowCatalog());
  const phaseIndex = orderedSpecDocs.indexOf(doc);
  if (phaseIndex <= 0) return true;
  if (!generatedLoaded) return false;
  return orderedSpecDocs
    .slice(0, phaseIndex)
    .every((phase) => Boolean(generated[docKey(specId, phase)]));
}

export function ProjectTree({
  projectId,
  view,
  onPick,
  onSettings,
  disabled = false,
  strictSpecOrder = true,
}: {
  projectId: string;
  view: View;
  onPick: (specId: string | null, doc: DocKey) => void;
  onSettings: () => void;
  disabled?: boolean;
  strictSpecOrder?: boolean;
}) {
  const { t } = useTranslation();
  const sddCatalog = useSddWorkflowCatalog();
  const userFacingGlobalDocs = getUserFacingGlobalPhases(sddCatalog).map(
    (phase) => phase.document_key as DocKey,
  );
  const userFacingSpecDocs = getUserFacingSpecificationDocumentKeys(sddCatalog);
  const [specs] = useProjectSpecs(projectId);
  const [generated, , { isLoaded: generatedLoaded }] = useGenerated(projectId);
  const [specsRootOpen, setSpecsRootOpen] = useState(true);
  const [openSpecs, setOpenSpecs] = useLocal<Record<string, boolean>>(
    `kosmo.project.${projectId}.openSpecs`,
    {},
  );
  const isActive = (specId: string | null, doc: DocKey) =>
    view.kind === "workspace" &&
    view.projectId === projectId &&
    view.specId === specId &&
    view.doc === doc;
  const activeSettings = view.kind === "project-settings" && view.projectId === projectId;

  const viewSpecId = view.kind === "workspace" ? view.specId : null;
  useEffect(() => {
    if (view.kind === "workspace" && viewSpecId) {
      setSpecsRootOpen(true);
      setOpenSpecs((prev) => ({ ...prev, [viewSpecId]: true }));
    }
  }, [view.kind, viewSpecId, setOpenSpecs]);

  // Orden spec-por-spec (strictSpecOrder) + orden interno de fases dentro de la spec.
  const isSpecPhaseUnlocked = (specId: string, doc: DocKey) =>
    isSpecPhaseUnlockedFor(specs, generated, generatedLoaded, specId, doc, strictSpecOrder);

  const disabledCls = "opacity-40 cursor-not-allowed pointer-events-none";
  const globalItemClasses: Partial<Record<DocKey, string>> = {
    brief: "bg-indigo-50 text-indigo-700 font-medium",
    roadmap: "bg-sky-50 text-sky-700 font-medium",
  };
  const globalHoverClasses: Partial<Record<DocKey, string>> = {
    brief: "text-slate-600 hover:bg-indigo-50/80 hover:text-indigo-700",
    roadmap: "text-slate-600 hover:bg-sky-50/80 hover:text-sky-700",
  };

  return (
    <div className="ml-5 mt-0.5 border-l border-border pl-2">
      {userFacingGlobalDocs.map((d) => {
        if (d === "specs") {
          return (
            <div key={d} className={`mt-0.5 ${disabled ? disabledCls : ""}`}>
              <button
                onClick={() => {
                  if (disabled) return;
                  setSpecsRootOpen(!specsRootOpen);
                  onPick(null, "specs");
                }}
                disabled={disabled}
                className={`group flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-[13px] transition-colors ${
                  isActive(null, "specs")
                    ? "bg-violet-50 text-violet-700 font-medium"
                    : "text-slate-700 hover:bg-violet-50/80 hover:text-violet-700"
                }`}
              >
                {specsRootOpen ? (
                  <ChevronDown className="h-3 w-3 text-slate-400" />
                ) : (
                  <ChevronRight className="h-3 w-3 text-slate-400" />
                )}
                <Layers className="h-3.5 w-3.5 text-violet-500" />
                <TruncatedTooltipText text={t("workspace.specs")} className="text-left" />
                <span className="ml-auto text-[10px] text-slate-400 group-hover:text-slate-500">
                  {specs.length > 0 ? `${specs.length}` : ""}
                </span>
              </button>

              {specsRootOpen && (
                <div className="ml-4 border-l border-border pl-2">
                  {specs.length === 0 && (
                    <div className="px-2 py-1.5 text-[11px] italic text-slate-400">
                      {t("workspace.generateFromSpecs", "Genera specs desde Especificaciones")}
                    </div>
                  )}
                  {specs.map((s) => {
                    const open = openSpecs[s.id] ?? false;
                    return (
                      <div key={s.id} className="mt-0.5">
                        <button
                          onClick={() => setOpenSpecs((prev) => ({ ...prev, [s.id]: !open }))}
                          className="flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-[13px] text-slate-700 hover:bg-slate-100 hover:text-slate-900 transition-colors"
                        >
                          {open ? (
                            <ChevronDown className="h-3 w-3 shrink-0 text-slate-400" />
                          ) : (
                            <ChevronRight className="h-3 w-3 shrink-0 text-slate-400" />
                          )}
                          <Box className="h-3 w-3 shrink-0 text-violet-500" />
                          <TruncatedTooltipText text={specDisplayName(s)} className="text-left" />
                        </button>
                        {open && (
                          <div className="ml-4 border-l border-border pl-2">
                            {userFacingSpecDocs.map((specDoc) => {
                              const D = DOCS[specDoc];
                              const Icon = D.icon;
                              const active = isActive(s.id, specDoc);
                              const isGen = generatedLoaded && !!generated[docKey(s.id, specDoc)];
                              const specUnlocked = isSpecOrderUnlocked(
                                specs,
                                generated,
                                generatedLoaded,
                                s.id,
                                strictSpecOrder,
                              );
                              const phaseUnlocked = isSpecPhaseUnlocked(s.id, specDoc);
                              return (
                                <button
                                  key={specDoc}
                                  onClick={() =>
                                    phaseUnlocked && !disabled && onPick(s.id, specDoc)
                                  }
                                  disabled={disabled || !phaseUnlocked}
                                  title={
                                    !specUnlocked
                                      ? t("apiErrors.spec_out_of_order")
                                      : !phaseUnlocked
                                        ? t("workspace.completePreviousPhaseFirst")
                                        : undefined
                                  }
                                  className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-[12.5px] transition-colors ${
                                    active
                                      ? "bg-indigo-50 text-indigo-700 font-medium"
                                      : !phaseUnlocked
                                        ? "cursor-not-allowed text-slate-400 opacity-60"
                                        : isGen
                                          ? "text-slate-600 hover:bg-indigo-50/70 hover:text-indigo-700"
                                          : "text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                                  }`}
                                >
                                  {!phaseUnlocked && !active ? (
                                    <Lock className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                                  ) : (
                                    <Icon
                                      className={`h-3.5 w-3.5 shrink-0 ${isGen || active ? "" : "text-slate-300"}`}
                                    />
                                  )}
                                  <TruncatedTooltipText
                                    text={t(`workspace.${specDoc}`, D.label)}
                                    className="text-left"
                                  />
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        }

        const D = DOCS[d];
        const Icon = D?.icon ?? Layers;
        const labelKey = d === "brief" ? "discovery" : d;
        const activeCls = globalItemClasses[d] ?? "bg-indigo-50 text-indigo-700 font-medium";
        const idleCls =
          globalHoverClasses[d] ?? "text-slate-600 hover:bg-indigo-50/80 hover:text-indigo-700";

        return (
          <button
            key={d}
            onClick={() => !disabled && onPick(null, d)}
            disabled={disabled}
            className={`mt-0.5 first:mt-0 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-[13px] transition-colors ${
              disabled ? disabledCls : isActive(null, d) ? activeCls : idleCls
            }`}
          >
            <Icon className="h-3.5 w-3.5" />
            <TruncatedTooltipText
              text={t(`workspace.${labelKey}`, D?.label ?? d)}
              className="text-left"
            />
          </button>
        );
      })}

      {disabled && (
        <div className="mt-3 mx-1 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2">
          <div className="flex items-center gap-1.5 text-[11px] text-amber-800 font-medium">
            <AlertTriangle className="h-3 w-3 text-amber-600 shrink-0" />
            {t("workspace.configureAgentsToEnable")}
          </div>
        </div>
      )}

      <button
        onClick={onSettings}
        className={`mt-2 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-[13px] ${activeSettings ? "bg-indigo-50 text-indigo-700 font-medium" : "text-muted-foreground hover:bg-white"}`}
      >
        <Settings className="h-3.5 w-3.5" />
        <span>{t("sidebar.settings")}</span>
      </button>
    </div>
  );
}

export function IconBtn({
  children,
  title,
  onClick,
}: {
  children: React.ReactNode;
  title: string;
  onClick?: () => void;
}) {
  return (
    <button
      title={title}
      onClick={onClick}
      className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground hover:bg-slate-100 hover:text-slate-800"
    >
      {children}
    </button>
  );
}
export function ToolBtn({
  children,
  title,
  onClick,
  active,
  disabled,
}: {
  children: React.ReactNode;
  title: string;
  onClick?: () => void;
  active?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      title={title}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      disabled={disabled}
      className={`grid h-7 w-7 place-items-center rounded-md transition-colors ${active ? "bg-indigo-100 text-indigo-700" : "text-slate-600 hover:bg-white hover:text-slate-900 hover:shadow-sm"} ${disabled ? "opacity-50 cursor-not-allowed" : ""}`}
    >
      {children}
    </button>
  );
}
export function ToolDiv() {
  return <span className="mx-1 h-5 w-px bg-slate-200" />;
}

/* ============== PRIMITIVES ============== */
export function InnerSidebar({
  title,
  tabs,
  active,
  onSelect,
  tabLabels,
}: {
  title: string;
  tabs: string[];
  active: string;
  onSelect: (t: string) => void;
  tabLabels?: Record<string, string>;
}) {
  return (
    <div className="w-60 shrink-0 border-r border-border bg-slate-50 px-3 py-6">
      <div className="px-2 mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
        {title}
      </div>
      <nav className="space-y-0.5">
        {tabs.map((t) => (
          <button
            key={t}
            onClick={() => onSelect(t)}
            className={`flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-sm ${active === t ? "bg-card text-indigo-700 font-medium shadow-sm border border-border" : "text-slate-600 hover:bg-white"}`}
          >
            {iconFor(t)}
            <span>{tabLabels?.[t] ?? t}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}

function iconFor(t: string) {
  const map: Record<string, React.ComponentType<{ className?: string }>> = {
    General: Wrench,
    Standards: Box,
    Integrations: Github,
    "Global Monitoring": BarChart3,
    Monitoring: BarChart3,
    "API Keys": Cpu,
    "Danger Zone": AlertTriangle,
    Repository: GitBranch,
    "Coding Agents": Bot,
  };
  const I = map[t] || Settings;
  return <I className="h-4 w-4 text-muted-foreground" />;
}

export function Card({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`rounded-xl border border-border bg-card p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04)] ${className}`}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  title,
  hint,
  icon: Icon,
}: {
  title: string;
  hint?: string;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  return (
    <div className="flex items-center justify-between">
      <div className="flex items-center gap-2">
        {Icon && <Icon className="h-4 w-4 text-indigo-500" />}
        <h3 className="font-semibold">{title}</h3>
      </div>
      {hint && <span className="text-xs text-slate-400">{hint}</span>}
    </div>
  );
}

export function Badge({
  children,
  tone = "slate",
}: {
  children: React.ReactNode;
  tone?: "slate" | "green" | "red" | "amber" | "indigo";
}) {
  const tones: Record<string, string> = {
    slate: "bg-slate-100 text-slate-600 border-border",
    green: "bg-emerald-50 text-emerald-700 border-emerald-200",
    red: "bg-red-50 text-red-700 border-red-200",
    amber: "bg-amber-50 text-amber-700 border-amber-200",
    indigo: "bg-indigo-50 text-indigo-700 border-indigo-200",
  };
  return (
    <span
      className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11px] font-medium ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function Stat({ label, value, trend }: { label: string; value: string; trend?: string }) {
  return (
    <Card>
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      <div className="mt-2 flex items-end gap-2">
        <div className="text-2xl font-semibold tracking-tight">{value}</div>
        {trend ? <div className="text-xs text-emerald-600 mb-1">{trend}</div> : null}
      </div>
    </Card>
  );
}

export const inputCls =
  "w-full rounded-md border border-border bg-card px-3 py-2 text-sm placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 focus:border-indigo-500";
export function PField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div role="group" className="block">
      <span className="text-xs font-medium text-slate-600 dark:text-slate-300">{label}</span>
      <div className="mt-1">{children}</div>
    </div>
  );
}

/* ============== HOME ============== */
export function timeAgo(iso: string) {
  const diff = Date.now() - new Date(iso).getTime();
  const m = Math.round(diff / 60000);
  if (m < 60) return i18n.t("timeAgo.minutes", { count: m });
  const h = Math.round(m / 60);
  if (h < 24) return i18n.t("timeAgo.hours", { count: h });
  const d = Math.round(h / 24);
  return i18n.t("timeAgo.days", { count: d });
}

export function StatusBadge({ status }: { status: ProjectStatus }) {
  const { t } = useTranslation();
  if (status === "active") return <Badge tone="green">{t("projectStatus.active")}</Badge>;
  if (status === "paused") return <Badge tone="amber">{t("projectStatus.paused")}</Badge>;
  return <Badge tone="slate">{t("projectStatus.archived")}</Badge>;
}
