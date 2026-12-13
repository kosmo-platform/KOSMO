import { useState, useEffect, useRef } from "react";
import {
  Compass,
  Map,
  Layers,
  Search,
  ListChecks,
  Wrench,
  CheckSquare,
  Code2,
  ArrowRight,
  type LucideIcon,
} from "lucide-react";
import type { AgentsConfig, ApiKeys } from "@/lib/types";
import {
  useProviderCatalog,
  catalogEntryForSlot,
  isCatalogModelUnavailable,
} from "@/hooks/use-provider-catalog";
import {
  getUserFacingGlobalPhases,
  getUserFacingSpecificationPhases,
  useSddWorkflowCatalog,
} from "@/hooks/use-sdd-workflow-catalog";
import { PhaseNodeCard, type PhaseStatus, type PhaseTheme } from "./PhaseNodeCard";
import { useTranslation } from "react-i18next";

export type FlowPhaseKey =
  | "discovery"
  | "roadmap"
  | "specs"
  | "overview"
  | "requirements"
  | "design"
  | "tasks"
  | "code";

// Distinctive, soft pastel color palettes per phase (visible color identity with pleasant, non-neon intensity)
const PHASE_THEMES: Record<FlowPhaseKey, PhaseTheme> = {
  discovery: {
    iconBgIdle:
      "bg-indigo-50 text-indigo-600 border border-indigo-200/80 dark:bg-indigo-950/60 dark:text-indigo-400 dark:border-indigo-800/60",
    iconBgActive: "bg-indigo-600 text-white shadow-xs",
    borderActive: "border-indigo-500/80 dark:border-indigo-400",
    bgActive: "bg-indigo-50/40 dark:bg-indigo-950/25",
    ringActive: "ring-2 ring-indigo-500/20 dark:ring-indigo-400/25",
    textAccent: "text-indigo-700 dark:text-indigo-300 font-semibold",
    borderHover: "hover:border-indigo-300 dark:hover:border-indigo-600",
    bgHover: "hover:bg-indigo-50/30 dark:hover:bg-indigo-950/20",
  },
  roadmap: {
    iconBgIdle:
      "bg-sky-50 text-sky-600 border border-sky-200/80 dark:bg-sky-950/60 dark:text-sky-400 dark:border-sky-800/60",
    iconBgActive: "bg-sky-600 text-white shadow-xs",
    borderActive: "border-sky-500/80 dark:border-sky-400",
    bgActive: "bg-sky-50/40 dark:bg-sky-950/25",
    ringActive: "ring-2 ring-sky-500/20 dark:ring-sky-400/25",
    textAccent: "text-sky-700 dark:text-sky-300 font-semibold",
    borderHover: "hover:border-sky-300 dark:hover:border-sky-600",
    bgHover: "hover:bg-sky-50/30 dark:hover:bg-sky-950/20",
  },
  specs: {
    iconBgIdle:
      "bg-violet-50 text-violet-600 border border-violet-200/80 dark:bg-violet-950/60 dark:text-violet-400 dark:border-violet-800/60",
    iconBgActive: "bg-violet-600 text-white shadow-xs",
    borderActive: "border-violet-500/80 dark:border-violet-400",
    bgActive: "bg-violet-50/40 dark:bg-violet-950/25",
    ringActive: "ring-2 ring-violet-500/20 dark:ring-violet-400/25",
    textAccent: "text-violet-700 dark:text-violet-300 font-semibold",
    borderHover: "hover:border-violet-300 dark:hover:border-violet-600",
    bgHover: "hover:bg-violet-50/30 dark:hover:bg-violet-950/20",
  },
  overview: {
    iconBgIdle:
      "bg-amber-50 text-amber-600 border border-amber-200/80 dark:bg-amber-950/60 dark:text-amber-400 dark:border-amber-800/60",
    iconBgActive: "bg-amber-600 text-white shadow-xs",
    borderActive: "border-amber-500/80 dark:border-amber-400",
    bgActive: "bg-amber-50/40 dark:bg-amber-950/25",
    ringActive: "ring-2 ring-amber-500/20 dark:ring-amber-400/25",
    textAccent: "text-amber-700 dark:text-amber-300 font-semibold",
    borderHover: "hover:border-amber-300 dark:hover:border-amber-600",
    bgHover: "hover:bg-amber-50/30 dark:hover:bg-amber-950/20",
  },
  requirements: {
    iconBgIdle:
      "bg-teal-50 text-teal-600 border border-teal-200/80 dark:bg-teal-950/60 dark:text-teal-400 dark:border-teal-800/60",
    iconBgActive: "bg-teal-600 text-white shadow-xs",
    borderActive: "border-teal-500/80 dark:border-teal-400",
    bgActive: "bg-teal-50/40 dark:bg-teal-950/25",
    ringActive: "ring-2 ring-teal-500/20 dark:ring-teal-400/25",
    textAccent: "text-teal-700 dark:text-teal-300 font-semibold",
    borderHover: "hover:border-teal-300 dark:hover:border-teal-600",
    bgHover: "hover:bg-teal-50/30 dark:hover:bg-teal-950/20",
  },
  design: {
    iconBgIdle:
      "bg-emerald-50 text-emerald-600 border border-emerald-200/80 dark:bg-emerald-950/60 dark:text-emerald-400 dark:border-emerald-800/60",
    iconBgActive: "bg-emerald-600 text-white shadow-xs",
    borderActive: "border-emerald-500/80 dark:border-emerald-400",
    bgActive: "bg-emerald-50/40 dark:bg-emerald-950/25",
    ringActive: "ring-2 ring-emerald-500/20 dark:ring-emerald-400/25",
    textAccent: "text-emerald-700 dark:text-emerald-300 font-semibold",
    borderHover: "hover:border-emerald-300 dark:hover:border-emerald-600",
    bgHover: "hover:bg-emerald-50/30 dark:hover:bg-emerald-950/20",
  },
  tasks: {
    iconBgIdle:
      "bg-blue-50 text-blue-600 border border-blue-200/80 dark:bg-blue-950/60 dark:text-blue-400 dark:border-blue-800/60",
    iconBgActive: "bg-blue-600 text-white shadow-xs",
    borderActive: "border-blue-500/80 dark:border-blue-400",
    bgActive: "bg-blue-50/40 dark:bg-blue-950/25",
    ringActive: "ring-2 ring-blue-500/20 dark:ring-blue-400/25",
    textAccent: "text-blue-700 dark:text-blue-300 font-semibold",
    borderHover: "hover:border-blue-300 dark:hover:border-blue-600",
    bgHover: "hover:bg-blue-50/30 dark:hover:bg-blue-950/20",
  },
  code: {
    iconBgIdle:
      "bg-purple-50 text-purple-600 border border-purple-200/80 dark:bg-purple-950/60 dark:text-purple-400 dark:border-purple-800/60",
    iconBgActive: "bg-purple-600 text-white shadow-xs",
    borderActive: "border-purple-500/80 dark:border-purple-400",
    bgActive: "bg-purple-50/40 dark:bg-purple-950/25",
    ringActive: "ring-2 ring-purple-500/20 dark:ring-purple-400/25",
    textAccent: "text-violet-700 dark:text-violet-300 font-semibold",
    borderHover: "hover:border-purple-300 dark:hover:border-purple-600",
    bgHover: "hover:bg-purple-50/30 dark:hover:bg-purple-950/20",
  },
};

interface FlowCanvasProps {
  selectedPhase: FlowPhaseKey;
  onSelectPhase: (phase: FlowPhaseKey) => void;
  agents: AgentsConfig;
  keys: ApiKeys;
}

export function FlowCanvas({ selectedPhase, onSelectPhase, agents, keys }: FlowCanvasProps) {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();
  const sddCatalog = useSddWorkflowCatalog();

  // Refs to measure exact pixel geometry of Specs card and Subflow container
  const canvasRef = useRef<HTMLDivElement>(null);
  const specsCardRef = useRef<HTMLDivElement>(null);
  const subflowRef = useRef<HTMLDivElement>(null);

  const [conduitCoords, setConduitCoords] = useState<{
    startX: number;
    startY: number;
    cornerY: number;
    targetX: number;
    endY: number;
  } | null>(null);

  useEffect(() => {
    const updateCoords = () => {
      if (!canvasRef.current || !specsCardRef.current || !subflowRef.current) return;
      const canvasRect = canvasRef.current.getBoundingClientRect();
      const specsRect = specsCardRef.current.getBoundingClientRect();
      const subflowRect = subflowRef.current.getBoundingClientRect();

      // Start at bottom center of the Specs card
      const startX = specsRect.left + specsRect.width / 2 - canvasRect.left;
      const startY = specsRect.bottom - canvasRect.top;
      // End at top border of the Subflow container
      const endY = subflowRect.top - canvasRect.top;
      // Midway horizontal step
      const cornerY = startY + (endY - startY) * 0.48;
      // Target horizontal position ~56% of canvas width (between Roadmap and Specs)
      const targetX = canvasRect.width * 0.56;

      setConduitCoords({
        startX,
        startY,
        cornerY,
        targetX,
        endY,
      });
    };

    updateCoords();

    const ro = new ResizeObserver(() => {
      updateCoords();
    });

    if (canvasRef.current) ro.observe(canvasRef.current);
    if (specsCardRef.current) ro.observe(specsCardRef.current);
    if (subflowRef.current) ro.observe(subflowRef.current);
    window.addEventListener("resize", updateCoords);

    return () => {
      ro.disconnect();
      window.removeEventListener("resize", updateCoords);
    };
  }, []);

  // Helper to compute dynamic phase status
  const getPhaseStatus = (phase: FlowPhaseKey): PhaseStatus => {
    if (phase === "code") {
      const p = agents.code?.provider;
      const m = agents.code?.model;
      const codeEntry = p ? catalogEntryForSlot(catalog, p, true) : undefined;
      const validCodeModel =
        Boolean(p && m && keys[p]?.trim()) &&
        !isCatalogModelUnavailable(catalog, p!, m) &&
        (!codeEntry?.models?.length || codeEntry.models.includes(m!));
      if (validCodeModel) return "configured";
      if (p || m) return "partial";
      return "pending";
    }

    const stageAgents = agents[phase];
    if (!stageAgents) return "pending";

    const creatorConfigured =
      Boolean(stageAgents.creator?.provider && stageAgents.creator?.model) &&
      Boolean(keys[stageAgents.creator.provider]) &&
      !isCatalogModelUnavailable(catalog, stageAgents.creator.provider, stageAgents.creator.model);

    const reviewerConfigured =
      Boolean(stageAgents.reviewer?.provider && stageAgents.reviewer?.model) &&
      Boolean(keys[stageAgents.reviewer.provider]) &&
      !isCatalogModelUnavailable(
        catalog,
        stageAgents.reviewer.provider,
        stageAgents.reviewer.model,
      );

    if (creatorConfigured && reviewerConfigured) {
      return "configured";
    }
    if (
      (stageAgents.creator?.provider && stageAgents.creator?.model) ||
      (stageAgents.reviewer?.provider && stageAgents.reviewer?.model)
    ) {
      return "partial";
    }
    return "pending";
  };

  const getStatusLabel = (status: PhaseStatus) => {
    switch (status) {
      case "configured":
        return t("globalSettings.configured", "Configurado");
      case "partial":
        return t("globalSettings.inProgress", "En configuración");
      case "pending":
      default:
        return t("globalSettings.pending", "Pendiente");
    }
  };

  const PHASE_PRESENTATION_BY_ID: Record<
    string,
    { title: string; subtitle: string; icon: LucideIcon }
  > = {
    discovery: {
      title: t("workspace.discovery"),
      subtitle: t("agentFlow.discoverySubtitle"),
      icon: Compass,
    },
    roadmap: {
      title: t("workspace.roadmap"),
      subtitle: t("agentFlow.roadmapSubtitle"),
      icon: Map,
    },
    specs: {
      title: t("workspace.specs"),
      subtitle: t("agentFlow.specsSubtitle"),
      icon: Layers,
    },
    overview: {
      title: t("workspace.overview"),
      subtitle: t("agentFlow.overviewSubtitle"),
      icon: Search,
    },
    requirements: {
      title: t("workspace.requirements"),
      subtitle: t("agentFlow.requirementsSubtitle"),
      icon: ListChecks,
    },
    design: {
      title: t("workspace.design"),
      subtitle: t("agentFlow.designModalSubtitle"),
      icon: Wrench,
    },
    tasks: {
      title: t("workspace.tasks"),
      subtitle: t("agentFlow.tasksModalSubtitle"),
      icon: CheckSquare,
    },
    code: {
      title: t("workspace.code"),
      subtitle: t("agentFlow.codeSubtitle"),
      icon: Code2,
    },
  };

  const GLOBAL_PHASES = getUserFacingGlobalPhases(sddCatalog).map((phase) => {
    const presentation = PHASE_PRESENTATION_BY_ID[phase.phase_id];
    return {
      key: phase.phase_id as FlowPhaseKey,
      title: presentation?.title ?? phase.phase_id,
      subtitle: presentation?.subtitle ?? "",
      icon: presentation?.icon ?? Layers,
    };
  });

  const SPEC_PHASES = getUserFacingSpecificationPhases(sddCatalog).map((phase) => {
    const presentation = PHASE_PRESENTATION_BY_ID[phase.phase_id];
    return {
      key: phase.phase_id as FlowPhaseKey,
      title: presentation?.title ?? phase.phase_id,
      subtitle: presentation?.subtitle ?? "",
      icon: presentation?.icon ?? Code2,
    };
  });

  const totalVisiblePhasesCount = GLOBAL_PHASES.length + SPEC_PHASES.length;

  return (
    <div
      ref={canvasRef}
      className="relative w-full h-full flex flex-col justify-between rounded-3xl border border-slate-200/90 dark:border-slate-800 bg-white/80 dark:bg-slate-900/50 p-5 sm:p-6 lg:p-7 shadow-xs backdrop-blur-xs bg-[radial-gradient(#cbd5e1_1px,transparent_1px)] dark:bg-[radial-gradient(#334155_1px,transparent_1px)] [background-size:20px_20px]"
    >
      {/* SVG Stepped Conduit Overlay connecting Specs directly into Subflow */}
      <svg className="pointer-events-none absolute inset-0 h-full w-full overflow-visible z-10 hidden sm:block">
        <defs>
          <linearGradient id="flowConduitGrad" x1="100%" y1="0%" x2="50%" y2="100%">
            <stop offset="0%" stopColor="#8b5cf6" />
            <stop offset="100%" stopColor="#7c3aed" />
          </linearGradient>
        </defs>
        {conduitCoords && (
          <g>
            {/* Continuous stepped dashed conduit */}
            <path
              d={`M ${conduitCoords.startX} ${conduitCoords.startY} 
                  L ${conduitCoords.startX} ${conduitCoords.cornerY} 
                  L ${conduitCoords.targetX} ${conduitCoords.cornerY} 
                  L ${conduitCoords.targetX} ${conduitCoords.endY}`}
              fill="none"
              stroke="url(#flowConduitGrad)"
              strokeWidth="2"
              strokeDasharray="4 3"
            />
            {/* Origin Pin at bottom center of Specs */}
            <circle
              cx={conduitCoords.startX}
              cy={conduitCoords.startY}
              r="3"
              className="fill-violet-600 dark:fill-violet-400"
            />
            {/* Architectural junction node (solid circuit dot, eliminates confusing 'O' appearance) */}
            <circle
              cx={conduitCoords.targetX}
              cy={conduitCoords.cornerY}
              r="3.5"
              className="fill-violet-600 dark:fill-violet-400"
            />
            {/* Terminal Pin on top border of "Dentro de cada Spec" */}
            <circle
              cx={conduitCoords.targetX}
              cy={conduitCoords.endY}
              r="3.5"
              className="fill-violet-600 dark:fill-violet-400"
            />
          </g>
        )}
      </svg>

      {/* Canvas Top Bar */}
      <div className="flex items-center justify-between gap-3 pb-5">
        <div>
          <h2 className="font-semibold text-sm tracking-tight text-foreground">
            {t("agentFlow.canvasTitle")}
          </h2>
          <p className="text-xs text-muted-foreground mt-0.5">{t("agentFlow.canvasSubtitle")}</p>
        </div>

        <span className="rounded-full bg-white dark:bg-slate-800 px-3 py-1 text-xs font-medium text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700 shadow-2xs">
          {t("agentFlow.phaseCount", { count: totalVisiblePhasesCount })}
        </span>
      </div>

      {/* Row 1: Global Phases (Discovery -> Roadmap -> Specs) */}
      <div className="flex flex-col sm:flex-row items-center gap-2 sm:gap-3 w-full">
        {GLOBAL_PHASES.map((p, idx) => {
          const status = getPhaseStatus(p.key);
          const isSelected = selectedPhase === p.key;
          const theme = PHASE_THEMES[p.key];

          return (
            <div
              key={p.key}
              ref={p.key === "specs" ? specsCardRef : undefined}
              className="flex-1 flex items-center gap-2 sm:gap-3 w-full min-w-0"
            >
              <div className="flex-1 min-w-0">
                <PhaseNodeCard
                  phaseKey={p.key}
                  title={p.title}
                  subtitle={p.subtitle}
                  icon={p.icon}
                  status={status}
                  statusLabel={getStatusLabel(status)}
                  isSelected={isSelected}
                  onClick={() => onSelectPhase(p.key)}
                  variant="horizontal"
                  theme={theme}
                />
              </div>
              {idx < GLOBAL_PHASES.length - 1 && (
                <div className="hidden sm:flex items-center justify-center shrink-0">
                  <div className="grid h-7 w-7 sm:h-8 sm:w-8 place-items-center rounded-full bg-violet-100/90 dark:bg-violet-950/70 border border-violet-200/90 dark:border-violet-800/80 text-violet-600 dark:text-violet-400 shadow-2xs">
                    <ArrowRight className="h-4 w-4 stroke-[2.5]" />
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Spacing gap between Row 1 and Row 2 for the conduit line */}
      <div className="hidden sm:block h-16 w-full" aria-hidden="true" />

      {/* Row 2: Subflow "Dentro de cada Spec" */}
      <div
        ref={subflowRef}
        className="w-full mt-4 sm:mt-0 rounded-2xl border border-violet-200/80 bg-violet-50/40 dark:border-violet-900/50 dark:bg-violet-950/20 p-4 sm:p-5 space-y-4 relative"
      >
        {/* Header of Subflow matching prototype */}
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="grid h-8 w-8 place-items-center rounded-xl bg-violet-600 text-white shadow-xs">
              <Layers className="h-4 w-4" />
            </div>
            <div>
              <h3 className="font-semibold text-xs tracking-tight text-foreground">
                {t("agentFlow.tierSubflow")}
              </h3>
              <p className="text-[11px] text-muted-foreground">{t("agentFlow.tierSubflowDesc")}</p>
            </div>
          </div>
        </div>

        {/* 5 Vertical Subflow Cards with Prominent Arrows */}
        <div className="flex flex-col sm:flex-row items-stretch gap-1.5 sm:gap-2.5 w-full">
          {SPEC_PHASES.map((p, idx) => {
            const status = getPhaseStatus(p.key);
            const isSelected = selectedPhase === p.key;
            const theme = PHASE_THEMES[p.key];

            return (
              <div key={p.key} className="flex-1 flex items-center gap-1.5 sm:gap-2.5 min-w-0">
                <div className="flex-1 min-w-0 h-full flex">
                  <PhaseNodeCard
                    phaseKey={p.key}
                    title={p.title}
                    subtitle={p.subtitle}
                    icon={p.icon}
                    status={status}
                    statusLabel={getStatusLabel(status)}
                    isSelected={isSelected}
                    onClick={() => onSelectPhase(p.key)}
                    variant="vertical"
                    theme={theme}
                  />
                </div>
                {idx < SPEC_PHASES.length - 1 && (
                  <div className="hidden sm:flex items-center justify-center shrink-0">
                    <div className="grid h-6 w-6 sm:h-7 sm:w-7 place-items-center rounded-full bg-violet-100/90 dark:bg-violet-950/70 border border-violet-200/90 dark:border-violet-800/80 text-violet-600 dark:text-violet-400 shadow-2xs">
                      <ArrowRight className="h-3 w-3 stroke-[2.5]" />
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
