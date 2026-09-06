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
          title: "Discovery",
          subtitle: "Contexto, problema y objetivos",
          assignedCount: 3,
        };
      case "roadmap":
        return {
          title: "Roadmap",
          subtitle: "Estrategia, prioridades y plan",
          assignedCount: 4,
        };
      case "specs":
        return {
          title: "Specs",
          subtitle: "Especificaciones implementables",
          assignedCount: 2,
        };
      case "overview":
        return {
          title: "Overview",
          subtitle: "Visión y alcance",
          assignedCount: 4,
        };
      case "requirements":
        return {
          title: "Requirements",
          subtitle: "Requisitos detallados y criterios EARS",
          assignedCount: 5,
        };
      case "design":
        return {
          title: "Design",
          subtitle: "Solución y arquitectura",
          assignedCount: 2,
        };
      case "tasks":
        return {
          title: "Tasks",
          subtitle: "Desglose ejecutable",
          assignedCount: 4,
        };
      case "code":
        return {
          title: "Code",
          subtitle: "Implementación y pruebas",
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
            FASE SELECCIONADA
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
                  <span>Configurado</span>
                </>
              ) : (
                <>
                  <Circle className="h-1.5 w-1.5 fill-slate-400 text-slate-400 dark:fill-slate-500" />
                  <span>Pendiente</span>
                </>
              )}
            </div>

            {/* Close Button as requested by user */}
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                title="Cerrar panel"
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
            Configuración de fase
          </h4>
          <span className="text-[11px] text-muted-foreground">
            {meta.assignedCount} agentes asignados
          </span>
        </div>

        <button
          type="button"
          className="grid h-7 w-7 place-items-center rounded-lg text-violet-600 hover:bg-violet-50 dark:hover:bg-violet-950/50 transition-colors cursor-pointer"
          title="Optimizar agentes"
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
              roleTitle="Creador"
              roleIcon={Terminal}
              description="Genera el código ejecutable de la solución con opencode."
              spec={agents.code}
              keys={keys}
              onChange={updateCode}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt("code")}
            />

            {/* Revisor de Código */}
            <AgentConfigCard
              roleTitle="Revisor"
              roleIcon={ShieldCheck}
              description="Valida precisión, coherencia y cobertura de pruebas."
              spec={agents.tasks?.reviewer}
              keys={keys}
              onChange={(p) => updateStage("tasks", "reviewer", p)}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt("tasks.reviewer")}
            />

            {/* Checklist de Entrega */}
            <AgentConfigCard
              roleTitle="Checklist"
              roleIcon={ClipboardCheck}
              description="Genera criterios verificables de calidad y despliegue."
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
              roleTitle="Creador"
              roleIcon={Wand2}
              description="Redacta el contenido inicial de la fase."
              spec={agents[selectedPhase]?.creator}
              keys={keys}
              onChange={(p) => updateStage(selectedPhase as StageKey, "creator", p)}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt(`${selectedPhase}.creator` as AgentSlotKey)}
            />

            {/* Revisor de Fase */}
            <AgentConfigCard
              roleTitle="Revisor"
              roleIcon={ShieldCheck}
              description="Valida precisión, coherencia y cobertura."
              spec={agents[selectedPhase]?.reviewer}
              keys={keys}
              onChange={(p) => updateStage(selectedPhase as StageKey, "reviewer", p)}
              onOpenApiKeys={onOpenApiKeys}
              onEditPrompt={() => onEditPrompt(`${selectedPhase}.reviewer` as AgentSlotKey)}
            />

            {/* Clarificador (Aclarar) para fases que lo soportan */}
            {["discovery", "roadmap", "requirements"].includes(selectedPhase) && (
              <AgentConfigCard
                roleTitle="Clarificador"
                roleIcon={HelpCircle}
                iconBgColor="bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                description={
                  selectedPhase === "discovery"
                    ? "Detecta vacíos y formula preguntas clave sobre la visión."
                    : selectedPhase === "roadmap"
                      ? "Resuelve dudas tempranas de producto y prioridades."
                      : "Resuelve ambigüedades e incertidumbres en requisitos."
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
                roleTitle="Analizador"
                roleIcon={BarChart3}
                iconBgColor="bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300"
                description={
                  selectedPhase === "roadmap"
                    ? "Audita consistencia y trazabilidad con Discovery."
                    : selectedPhase === "overview"
                      ? "Audita consistencia y trazabilidad con Specs y Roadmap."
                      : selectedPhase === "requirements"
                        ? "Audita consistencia cruzada y trazabilidad EARS."
                        : "Asegura 100% de cobertura sin tareas huérfanas."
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
                roleTitle="Checklist"
                roleIcon={ClipboardCheck}
                iconBgColor="bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300"
                description={
                  selectedPhase === "overview"
                    ? "Valida completitud y límites del módulo."
                    : selectedPhase === "requirements"
                      ? "Valida calidad, completitud y criterios de aceptación."
                      : "Valida criterios de terminado y orden de ejecución."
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
