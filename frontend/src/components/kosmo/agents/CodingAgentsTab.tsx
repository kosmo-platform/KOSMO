import { useState } from "react";
import { GitBranch } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { AgentSlotKey, AgentsConfig } from "@/lib/types";
import { useApiKeys } from "@/hooks/use-api-keys";
import { PromptEditorModal } from "@/components/kosmo/agents/PromptEditorModal";
import { FlowCanvas, type FlowPhaseKey } from "./FlowCanvas";
import { PhaseConfigModal } from "./PhaseConfigModal";
import { TranslatorConfigCard } from "./TranslatorConfigCard";

export function CodingAgentsTab({
  agents,
  setAgents,
  scope,
  scopeId,
  onOpenApiKeys,
}: {
  agents: AgentsConfig;
  setAgents: (a: AgentsConfig) => void;
  scope: "project" | "global";
  scopeId: string;
  onOpenApiKeys: () => void;
}) {
  const { t } = useTranslation();
  const { keys } = useApiKeys();
  const promptScope: "global" | string = scope === "global" ? "global" : scopeId;

  // Selected phase opened in the modal
  const [modalPhase, setModalPhase] = useState<FlowPhaseKey | null>(null);

  // Selected phase tracked on the visual canvas
  const [selectedPhase, setSelectedPhase] = useState<FlowPhaseKey>("code");

  // Prompt editing modal state
  const [editingSlot, setEditingSlot] = useState<AgentSlotKey | null>(null);

  const handleSelectPhase = (phase: FlowPhaseKey) => {
    setSelectedPhase(phase);
    setModalPhase(phase); // Open modal when phase is clicked
  };

  return (
    <div className="space-y-6">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-violet-600 dark:text-violet-400">
            <GitBranch className="h-3.5 w-3.5" />
            <span>{t("agentFlow.architectureLabel")}</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground mt-1">
            {t("agentFlow.title")}
          </h1>
          <p className="text-xs sm:text-sm text-muted-foreground mt-0.5">
            {t("agentFlow.description")}
          </p>
        </div>

        {/* Legend on the right */}
        <div className="flex items-center gap-4 text-xs shrink-0 self-start sm:self-center">
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            <span>{t("globalSettings.configured")}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="h-2 w-2 rounded-full bg-amber-500" />
            <span>{t("globalSettings.inProgress")}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="h-2 w-2 rounded-full bg-slate-300 dark:bg-slate-600" />
            <span>{t("globalSettings.pending")}</span>
          </span>
        </div>
      </div>

      {/* Main Container: Full-width Flow Canvas */}
      <div className="w-full">
        <FlowCanvas
          selectedPhase={selectedPhase}
          onSelectPhase={handleSelectPhase}
          agents={agents}
          keys={keys}
        />
      </div>

      <TranslatorConfigCard
        projectId={scope === "project" ? scopeId : undefined}
        onOpenApiKeys={onOpenApiKeys}
      />

      {/* Phase Configuration Modal (Opens upon phase click) */}
      {modalPhase && (
        <PhaseConfigModal
          selectedPhase={modalPhase}
          agents={agents}
          setAgents={setAgents}
          keys={keys}
          onOpenApiKeys={onOpenApiKeys}
          onEditPrompt={(slot) => setEditingSlot(slot)}
          onClose={() => setModalPhase(null)}
        />
      )}

      {/* Prompt Editor Modal */}
      {editingSlot && (
        <PromptEditorModal
          scope={promptScope}
          slot={editingSlot}
          onClose={() => setEditingSlot(null)}
        />
      )}
    </div>
  );
}
