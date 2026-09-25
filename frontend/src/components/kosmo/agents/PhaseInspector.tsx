import {
  Wand2,
  ShieldCheck,
  HelpCircle,
  ClipboardCheck,
  Terminal,
  Sparkles,
  X,
  Check,
  Circle,
  BarChart3,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type { AgentsConfig, AgentSpec, AgentSlotKey, ApiKeys, StageKey } from "@/lib/types";
import { AgentConfigCard } from "./AgentConfigCard";
import type { FlowPhaseKey } from "./FlowCanvas";

interface PhaseInspectorProps {
  selectedPhase: FlowPhaseKey;
  agents: AgentsConfig;
  setAgents: (next: AgentsConfig) => void;
  keys: ApiKeys;
  onOpenApiKeys: () => void;
  onEditPrompt: (slot: AgentSlotKey) => void;
  onClose?: () => void;
}

export function PhaseInspector({
  selectedPhase,
  agents,
  setAgents,
  keys,
  onOpenApiKeys,
  onEditPrompt,
  onClose,
}: PhaseInspectorProps) {
  const { t } = useTranslation();
  // Helper updaters
  const updateClarifier = (patch: Partial<AgentSpec>) => {
    setAgents({ ...agents, clarifier: { ...agents.clarifier, ...patch }, configured: true });
  };

  const updateCode = (patch: Partial<AgentSpec>) => {
    setAgents({ ...agents, code: { ...agents.code, ...patch }, configured: true });
  };

  const updateStage = (
    stage: StageKey,
    which: "creator" | "reviewer",
    patch: Partial<AgentSpec>,
  ) => {
    setAgents({
      ...agents,
      [stage]: { ...agents[stage], [which]: { ...agents[stage][which], ...patch } },
      configured: true,
    });
  };

  // Phase metadata matching architecture and skills
  const getPhaseMeta = (phase: FlowPhaseKey) => {
    switch (phase) {
      case "discovery":
        return {
          title: t("workspace.discovery"),
          subtitle: t("agentFlow.discoverySubtitle"),
          assignedCount: 3,
        };
      case "roadmap":
        return {
          title: t("workspace.roadmap"),
          subtitle: t("agentFlow.roadmapSubtitle"),
          assignedCount: 4,
        };
      case "specs":
        return {
          title: t("workspace.specs"),
          subtitle: t("agentFlow.specsSubtitle"),
          assignedCount: 2,
        };
      case "overview":
        return {
          title: t("workspace.overview"),
          subtitle: t("agentFlow.overviewSubtitle"),
          assignedCount: 4,
        };
      case "requirements":
        return {
          title: t("workspace.requirements"),
          subtitle: t("agentFlow.requirementsModalSubtitle"),
          assignedCount: 5,
        };
      case "design":
        return {
          title: t("workspace.design"),
          subtitle: t("agentFlow.designSubtitle"),
          assignedCount: 2,
        };
      case "tasks":
        return {
          title: t("workspace.tasks"),
          subtitle: t("agentFlow.tasksSubtitle"),
          assignedCount: 4,
        };
      case "code":
        return {
          title: t("workspace.code"),
          subtitle: t("agentFlow.codeSubtitle"),
          assignedCount: 3,
        };
    }
  };

  const meta = getPhaseMeta(selectedPhase);

  // Compute status of current phase
  const isPhaseConfigured = () => {
    if (selectedPhase === "code") {
      return Boolean(agents.code?.provider && agents.code?.model);
    }
    const stage = agents[selectedPhase];
    if (!stage) return false;
    return Boolean(
      stage.creator?.provider &&
      stage.creator?.model &&
      stage.reviewer?.provider &&
      stage.reviewer?.model,
    );
  };

  const isConfigured = isPhaseConfigured();

  return (
    <div className="w-full h-full rounded-3xl border border-slate-200/90 dark:border-slate-800 bg-white/90 dark:bg-slate-900/80 p-5 sm:p-6 shadow-xs backdrop-blur-xs flex flex-col overflow-hidden animate-in fade-in-50 duration-200">
      {/* Top: Header of Phase */}
      <div className="border-b border-slate-100 dark:border-slate-800/80 pb-4 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] font-bold uppercase tracking-wider text-violet-600 dark:text-violet-400">
            {t("phaseInspector.selectedPhase")}
          </span>

          <div className="flex items-center gap-2">
            {/* Status pill badge */}
            <div
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                isConfigured
                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800"
                  : "bg-slate-100 text-slate-600 border border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700"
              }`}
            >
              {isConfigured ? (
                <>
                  <Check className="h-3 w-3 stroke-[2.5] text-emerald-600 dark:text-emerald-400" />
                  <span>{t("globalSettings.configured")}</span>
                </>
              ) : (
                <>
                  <Circle className="h-1.5 w-1.5 fill-slate-400 text-slate-400 dark:fill-slate-500" />
                  <span>{t("globalSettings.pending")}</span>
                </>
              )}
            </div>

            {/* Close Button as requested by user */}
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                title={t("common.close")}
                className="grid h-7 w-7 place-items-center rounded-lg text-slate-400 hover:text-foreground hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>

        {/* Big Phase Title & Subtitle */}
        <h3 className="mt-1.5 text-xl font-bold tracking-tight text-foreground">{meta.title}</h3>
        <p className="text-xs text-muted-foreground mt-0.5">{meta.subtitle}</p>
      </div>

      {/* Section Title: Configuración de fase */}
      <div className="flex items-center justify-between pt-4 pb-3 shrink-0">
        <div>
          <h4 className="font-semibold text-xs text-foreground tracking-tight">
            {t("agentFlow.phaseConfiguration")}
          </h4>
          <span className="text-[11px] text-muted-foreground">
            {t("phaseInspector.agentsAssigned", { count: meta.assignedCount })}
          </span>
        </div>

        <button
          type="button"
          className="grid h-7 w-7 place-items-center rounded-lg text-violet-600 hover:bg-violet-50 dark:hover:bg-violet-950/50 transition-colors cursor-pointer"
          title={t("agentFlow.autoOptimization")}
        >
          <Sparkles className="h-4 w-4" />
        </button>
      </div>

      {/* Scrollable Stack of Agent Cards */}
      <div className="flex-1 min-h-0 overflow-y-auto pr-1.5 space-y-3 overscroll-contain [scrollbar-width:thin] [scrollbar-color:rgba(139,92,246,0.3)_transparent] [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-violet-300 dark:[&::-webkit-scrollbar-thumb]:bg-violet-700 [&::-webkit-scrollbar-track]:bg-transparent">
        {selectedPhase === "code" ? (
          <>
            {/* Creador de Código */}
            <AgentConfigCard
              roleTitle={t("globalSettings.creator")}
              roleIcon={Terminal}
              description={t("agentFlow.codeCreatorDescription")}
              spec={agents.code}
              keys={keys}
              onChange={updateCode}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt("code")}
            />

            {/* Revisor de Código */}
            <AgentConfigCard
              roleTitle={t("globalSettings.reviewer")}
              roleIcon={ShieldCheck}
              description={t("agentFlow.codeReviewerDescription")}
              spec={agents.tasks?.reviewer}
              keys={keys}
              onChange={(p) => updateStage("tasks", "reviewer", p)}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt("tasks.reviewer")}
            />

            {/* Checklist de Entrega */}
            <AgentConfigCard
              roleTitle={t("agentFlow.checklist")}
              roleIcon={ClipboardCheck}
              description={t("agentFlow.deliveryChecklistDescription")}
              spec={agents.clarifier}
              keys={keys}
              onChange={updateClarifier}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt("clarifier")}
            />
          </>
        ) : (
          <>
            {/* Creador de Fase */}
            <AgentConfigCard
              roleTitle={t("globalSettings.creator")}
              roleIcon={Wand2}
              description={t("agentFlow.creatorDescription")}
              spec={agents[selectedPhase]?.creator}
              keys={keys}
              onChange={(p) => updateStage(selectedPhase as StageKey, "creator", p)}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt(`${selectedPhase}.creator` as AgentSlotKey)}
            />

            {/* Revisor de Fase */}
            <AgentConfigCard
              roleTitle={t("globalSettings.reviewer")}
              roleIcon={ShieldCheck}
              description={t("agentFlow.reviewerDescription")}
              spec={agents[selectedPhase]?.reviewer}
              keys={keys}
              onChange={(p) => updateStage(selectedPhase as StageKey, "reviewer", p)}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt(`${selectedPhase}.reviewer` as AgentSlotKey)}
            />

            {/* Clarificador (Aclarar) para fases que lo soportan */}
            {["discovery", "roadmap", "requirements"].includes(selectedPhase) && (
              <AgentConfigCard
                roleTitle={t("globalSettings.clarifier")}
                roleIcon={HelpCircle}
                iconBgColor="bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                description={
                  selectedPhase === "discovery"
                    ? t("agentFlow.discoveryClarifierDescription")
                    : selectedPhase === "roadmap"
                      ? t("agentFlow.roadmapClarifierDescription")
                      : t("agentFlow.requirementsClarifierDescription")
                }
                spec={agents.clarifier}
                keys={keys}
                onChange={updateClarifier}
                onOpenApiKeys={onOpenApiKeys}
                onEditPrompt={() => onEditPrompt("clarifier")}
              />
            )}

            {/* Analizador de Coherencia y Trazabilidad */}
            {["roadmap", "overview", "requirements", "tasks"].includes(selectedPhase) && (
              <AgentConfigCard
                roleTitle={t("agentFlow.analyzer")}
                roleIcon={BarChart3}
                iconBgColor="bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300"
                description={
                  selectedPhase === "roadmap"
                    ? t("agentFlow.roadmapAnalyzerDescription")
                    : selectedPhase === "overview"
                      ? t("agentFlow.overviewAnalyzerDescription")
                      : selectedPhase === "requirements"
                        ? t("agentFlow.requirementsAnalyzerDescription")
                        : t("agentFlow.tasksAnalyzerDescription")
                }
                spec={agents[selectedPhase]?.reviewer}
                keys={keys}
                onChange={(p) => updateStage(selectedPhase as StageKey, "reviewer", p)}
                onOpenApiKeys={onOpenApiKeys}
                onEditPrompt={() => onEditPrompt(`${selectedPhase}.reviewer` as AgentSlotKey)}
              />
            )}

            {/* Checklist de Calidad */}
            {["overview", "requirements", "tasks"].includes(selectedPhase) && (
              <AgentConfigCard
                roleTitle={t("agentFlow.checklist")}
                roleIcon={ClipboardCheck}
                iconBgColor="bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300"
                description={
                  selectedPhase === "overview"
                    ? t("agentFlow.overviewChecklistDescription")
                    : selectedPhase === "requirements"
                      ? t("agentFlow.requirementsChecklistDescription")
                      : t("agentFlow.tasksChecklistDescription")
                }
                spec={agents[selectedPhase]?.reviewer}
                keys={keys}
                onChange={(p) => updateStage(selectedPhase as StageKey, "reviewer", p)}
                onOpenApiKeys={onOpenApiKeys}
                onEditPrompt={() => onEditPrompt(`${selectedPhase}.reviewer` as AgentSlotKey)}
              />
            )}
          </>
        )}
      </div>
    </div>
  );
}
