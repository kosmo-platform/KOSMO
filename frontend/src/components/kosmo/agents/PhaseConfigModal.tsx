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
  Compass,
  Map,
  Layers,
  Search,
  ListChecks,
  Wrench,
  CheckSquare,
  Code2,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type { AgentsConfig, AgentSpec, AgentSlotKey, ApiKeys, StageKey } from "@/lib/types";
import { AgentConfigCard } from "./AgentConfigCard";
import type { FlowPhaseKey } from "./FlowCanvas";

interface PhaseConfigModalProps {
  selectedPhase: FlowPhaseKey;
  agents: AgentsConfig;
  setAgents: (next: AgentsConfig) => void;
  keys: ApiKeys;
  onOpenApiKeys: () => void;
  onEditPrompt: (slot: AgentSlotKey) => void;
  onClose: () => void;
}

export function PhaseConfigModal({
  selectedPhase,
  agents,
  setAgents,
  keys,
  onOpenApiKeys,
  onEditPrompt,
  onClose,
}: PhaseConfigModalProps) {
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

  const getPhaseMeta = (phase: FlowPhaseKey) => {
    switch (phase) {
      case "discovery":
        return {
          title: t("workspace.discovery"),
          subtitle: t("agentFlow.discoveryModalSubtitle"),
          icon: Compass,
          assignedCount: 3,
        };
      case "roadmap":
        return {
          title: t("workspace.roadmap"),
          subtitle: t("agentFlow.roadmapModalSubtitle"),
          icon: Map,
          assignedCount: 4,
        };
      case "specs":
        return {
          title: t("workspace.specs"),
          subtitle: t("agentFlow.specsModalSubtitle"),
          icon: Layers,
          assignedCount: 2,
        };
      case "overview":
        return {
          title: t("workspace.overview"),
          subtitle: t("agentFlow.overviewModalSubtitle"),
          icon: Search,
          assignedCount: 4,
        };
      case "requirements":
        return {
          title: t("workspace.requirements"),
          subtitle: t("agentFlow.requirementsModalSubtitle"),
          icon: ListChecks,
          assignedCount: 5,
        };
      case "design":
        return {
          title: t("workspace.design"),
          subtitle: t("agentFlow.designModalSubtitle"),
          icon: Wrench,
          assignedCount: 2,
        };
      case "tasks":
        return {
          title: t("workspace.tasks"),
          subtitle: t("agentFlow.tasksModalSubtitle"),
          icon: CheckSquare,
          assignedCount: 4,
        };
      case "code":
        return {
          title: t("workspace.code"),
          subtitle: t("agentFlow.codeModalSubtitle"),
          icon: Code2,
          assignedCount: 3,
        };
    }
  };

  const meta = getPhaseMeta(selectedPhase);
  const PhaseIcon = meta.icon;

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
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-sm animate-in fade-in duration-200">
      {/* Click outside backdrop to close */}
      <div className="fixed inset-0" onClick={onClose} aria-hidden="true" />

      {/* Modal Dialog Card */}
      <div className="relative z-10 w-full max-w-xl sm:max-w-2xl rounded-3xl bg-card border border-border/90 shadow-2xl flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-200 my-auto">
        {/* Modal Header */}
        <div className="border-b border-border/80 px-6 pt-5 pb-4 bg-slate-50/50 dark:bg-slate-900/40">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-violet-600 dark:text-violet-400">
              {t("agentFlow.phaseConfiguration")}
            </span>

            <div className="flex items-center gap-2.5">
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

              {/* Close Button */}
              <button
                type="button"
                onClick={onClose}
                title={t("agentFlow.closeModal")}
                className="grid h-8 w-8 place-items-center rounded-xl text-slate-400 hover:text-foreground hover:bg-slate-200/60 dark:hover:bg-slate-800 transition-colors cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Phase Title & Icon */}
          <div className="flex items-center gap-3.5 mt-3">
            <div className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300 border border-violet-200/80 dark:border-violet-800/60 shadow-xs">
              <PhaseIcon className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-xl font-bold tracking-tight text-foreground">{meta.title}</h3>
              <p className="text-xs text-muted-foreground mt-0.5">{meta.subtitle}</p>
            </div>
          </div>

          {/* Subheader info */}
          <div className="flex items-center justify-between mt-4 pt-3 border-t border-border/50">
            <span className="text-xs font-medium text-muted-foreground">
              {t("agentFlow.assignedAgentsAndModels", { count: meta.assignedCount })}
            </span>
            <div className="flex items-center gap-1.5 text-xs text-violet-600 dark:text-violet-400 font-medium">
              <Sparkles className="h-3.5 w-3.5" />
              <span>{t("agentFlow.autoOptimization")}</span>
            </div>
          </div>
        </div>

        {/* Scrollable Agent Cards List */}
        <div className="p-6 space-y-3.5 overflow-y-auto max-h-[60vh] overscroll-contain [scrollbar-width:thin] [scrollbar-color:rgba(139,92,246,0.3)_transparent] [&::-webkit-scrollbar]:w-1.5 [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-violet-300 dark:[&::-webkit-scrollbar-thumb]:bg-violet-700 [&::-webkit-scrollbar-track]:bg-transparent">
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

        {/* Modal Footer */}
        <div className="flex items-center justify-between border-t border-border/80 px-6 py-3.5 bg-slate-50/50 dark:bg-slate-900/40">
          <span className="text-xs text-muted-foreground">{t("agentFlow.autoSaveHint")}</span>
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl bg-violet-600 hover:bg-violet-700 text-white font-medium text-xs px-5 py-2 transition-colors cursor-pointer shadow-xs"
          >
            {t("common.done")}
          </button>
        </div>
      </div>
    </div>
  );
}
