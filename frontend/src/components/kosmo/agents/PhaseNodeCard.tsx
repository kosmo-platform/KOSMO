import type { LucideIcon } from "lucide-react";
import { Check, Circle } from "lucide-react";

export type PhaseStatus = "configured" | "partial" | "pending";

export interface PhaseTheme {
  iconBgIdle?: string;
  iconBgActive: string;
  iconBg?: string;
  borderIdle?: string;
  borderHover?: string;
  borderActive?: string;
  bgIdle?: string;
  bgHover?: string;
  bgActive?: string;
  ringActive?: string;
  textAccent?: string;
  glowShadow?: string;
}

interface PhaseNodeCardProps {
  phaseKey: string;
  title: string;
  subtitle: string;
  icon: LucideIcon;
  status: PhaseStatus;
  statusLabel: string;
  isSelected: boolean;
  onClick: () => void;
  variant?: "horizontal" | "vertical";
  theme?: PhaseTheme;
}

export function PhaseNodeCard({
  title,
  subtitle,
  icon: Icon,
  status,
  statusLabel,
  isSelected,
  onClick,
  variant = "horizontal",
  theme,
}: PhaseNodeCardProps) {
  const isConfigured = status === "configured";
  const isPartial = status === "partial";

  // Status Badge Component
  const StatusBadge = (
    <div
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium transition-colors shrink-0 ${
        isConfigured
          ? "bg-emerald-50 text-emerald-700 border border-emerald-200/90 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800/70"
          : isPartial
            ? "bg-amber-50 text-amber-700 border border-amber-200/90 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800/70"
            : "bg-slate-100 text-slate-600 border border-slate-200/90 dark:bg-slate-800/70 dark:text-slate-400 dark:border-slate-700/70"
      }`}
    >
      {isConfigured ? (
        <Check className="h-2.5 w-2.5 stroke-[2.5] text-emerald-600 dark:text-emerald-400 shrink-0" />
      ) : isPartial ? (
        <span className="h-1.5 w-1.5 rounded-full bg-amber-500 dark:bg-amber-400 shrink-0" />
      ) : (
        <Circle className="h-1.5 w-1.5 fill-slate-400 text-slate-400 dark:fill-slate-500 dark:text-slate-500 shrink-0" />
      )}
      <span className="truncate">{statusLabel}</span>
    </div>
  );

  // Dynamic colors from theme with soft, low-intensity defaults
  const iconClass = isSelected
    ? theme?.iconBgActive || theme?.iconBg || "bg-violet-600 text-white shadow-xs"
    : theme?.iconBgIdle ||
      "bg-slate-100/90 text-slate-600 border border-slate-200/70 dark:bg-slate-800/80 dark:text-slate-300 dark:border-slate-700/70";

  const borderHover = theme?.borderHover || "hover:border-violet-300 dark:hover:border-violet-600";
  const bgHover = theme?.bgHover || "hover:bg-slate-50/70 dark:hover:bg-slate-800/40";
  const borderActive = theme?.borderActive || "border-violet-500 dark:border-violet-400";
  const ringActive = theme?.ringActive || "ring-2 ring-violet-500/20 dark:ring-violet-400/25";
  const bgActive = theme?.bgActive || "bg-violet-50/40 dark:bg-violet-950/25";
  const textAccent = theme?.textAccent || "text-violet-700 dark:text-violet-300";

  if (variant === "vertical") {
    return (
      <button
        type="button"
        onClick={onClick}
        className={`group relative flex flex-col items-center justify-between text-center w-full p-2.5 sm:p-3.5 rounded-2xl border transition-all duration-300 cursor-pointer select-none min-w-0 ${
          isSelected
            ? `${borderActive} ${ringActive} ${bgActive} shadow-md -translate-y-0.5`
            : `border-slate-200/90 dark:border-slate-800 bg-card ${borderHover} ${bgHover} shadow-2xs hover:shadow-md hover:-translate-y-1`
        }`}
      >
        {/* Top: Vibrant Icon container */}
        <div
          className={`grid h-8 w-8 sm:h-9 sm:w-9 shrink-0 place-items-center rounded-xl transition-all duration-300 group-hover:scale-110 group-hover:rotate-1 ${iconClass}`}
        >
          <Icon className="h-4 w-4" />
        </div>

        {/* Title */}
        <span
          className={`mt-2 font-semibold text-xs tracking-tight truncate w-full transition-colors ${
            isSelected ? textAccent : "text-foreground group-hover:text-foreground"
          }`}
        >
          {title}
        </span>

        {/* Subtitle */}
        <p className="mt-0.5 text-[10px] sm:text-[11px] text-muted-foreground leading-snug line-clamp-1 w-full">
          {subtitle}
        </p>

        {/* Status Badge at Bottom */}
        <div className="mt-2.5">{StatusBadge}</div>
      </button>
    );
  }

  // Horizontal Card (Global Phases: Discovery, Roadmap, Specs)
  return (
    <button
      type="button"
      onClick={onClick}
      className={`group relative flex items-center justify-between gap-2.5 sm:gap-3 text-left w-full p-3 sm:p-3.5 rounded-2xl border transition-all duration-300 cursor-pointer select-none min-w-0 ${
        isSelected
          ? `${borderActive} ${ringActive} ${bgActive} shadow-md -translate-y-0.5`
          : `border-slate-200/90 dark:border-slate-800 bg-card ${borderHover} ${bgHover} shadow-2xs hover:shadow-md hover:-translate-y-1`
      }`}
    >
      <div className="flex items-center gap-2.5 sm:gap-3.5 min-w-0 w-full">
        <div
          className={`grid h-9 w-9 sm:h-10 sm:w-10 shrink-0 place-items-center rounded-xl transition-all duration-300 group-hover:scale-110 group-hover:rotate-1 ${iconClass}`}
        >
          <Icon className="h-4.5 w-4.5 sm:h-5 sm:w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 sm:gap-2 justify-between">
            <span
              className={`font-semibold text-xs sm:text-sm tracking-tight truncate transition-colors ${
                isSelected ? textAccent : "text-foreground group-hover:text-foreground"
              }`}
            >
              {title}
            </span>
            {StatusBadge}
          </div>
          <p className="mt-0.5 text-[11px] sm:text-xs text-muted-foreground leading-tight truncate">
            {subtitle}
          </p>
        </div>
      </div>
    </button>
  );
}
