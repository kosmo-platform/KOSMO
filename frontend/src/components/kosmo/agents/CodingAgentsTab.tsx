import { useState } from "react";
import { GitBranch, ChevronRight } from "lucide-react";
import type { AgentSlotKey, AgentsConfig } from "@/lib/types";
import { useApiKeys } from "@/hooks/use-api-keys";
import { PromptEditorModal } from "@/components/kosmo/agents/PromptEditorModal";
import { FlowCanvas, type FlowPhaseKey } from "./FlowCanvas";
import { PhaseInspector } from "./PhaseInspector";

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
  const { keys } = useApiKeys();
  const promptScope: "global" | string = scope === "global" ? "global" : scopeId;

  // Selected phase in the interactive visual flow canvas
  const [selectedPhase, setSelectedPhase] = useState<FlowPhaseKey>("code");

  // State to toggle the right-side inspector panel
  const [isPanelOpen, setIsPanelOpen] = useState(true);

  // Modals state
  const [editingSlot, setEditingSlot] = useState<AgentSlotKey | null>(null);

  const handleSelectPhase = (phase: FlowPhaseKey) => {
    setSelectedPhase(phase);
    setIsPanelOpen(true); // Open panel when a phase is clicked
  };

  return (
    <div className="space-y-6">
      {/* Top Header matching media_1788660152099.png */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-violet-600 dark:text-violet-400">
            <GitBranch className="h-3.5 w-3.5" />
            <span>ARQUITECTURA DE AGENTES</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground mt-1">
            Agentes por fase
          </h1>
          <p className="text-xs sm:text-sm text-muted-foreground mt-0.5">
            Selecciona una fase del flujo SDD para configurar sus agentes y modelos de IA.
          </p>
        </div>

        {/* Legend on the right */}
        <div className="flex items-center gap-4 text-xs shrink-0 self-start sm:self-center">
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            <span>Configurado</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="h-2 w-2 rounded-full bg-amber-500" />
            <span>En configuración</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="h-2 w-2 rounded-full bg-slate-300 dark:bg-slate-600" />
            <span>Pendiente</span>
          </span>

          {/* Reopen button if panel was closed */}
          {!isPanelOpen && (
            <button
              type="button"
              onClick={() => setIsPanelOpen(true)}
              className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 dark:border-violet-800 dark:bg-violet-950/60 px-3 py-1 text-xs font-semibold text-violet-700 dark:text-violet-300 hover:bg-violet-100 transition-colors cursor-pointer shadow-2xs ml-2"
            >
              <span>Ver configuración</span>
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Main Container: Flow Canvas + Right Inspector */}
      <div
        className={`grid gap-6 items-stretch w-full ${
          isPanelOpen ? "grid-cols-1 xl:grid-cols-[1fr_390px]" : "grid-cols-1"
        }`}
      >
        {/* Left / Main: Flow Canvas */}
        <div className="w-full min-w-0 flex xl:h-[620px]">
          <FlowCanvas
            selectedPhase={selectedPhase}
            onSelectPhase={handleSelectPhase}
            agents={agents}
            keys={keys}
          />
        </div>

        {/* Right: Inspector Panel (closable, isolated internal scroll) */}
        {isPanelOpen && (
          <div className="w-full min-w-0 flex xl:h-[620px] xl:max-h-[620px]">
            <PhaseInspector
              selectedPhase={selectedPhase}
              agents={agents}
              setAgents={setAgents}
              keys={keys}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={(slot) => setEditingSlot(slot)}
              onClose={() => setIsPanelOpen(false)}
            />
          </div>
        )}
      </div>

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
