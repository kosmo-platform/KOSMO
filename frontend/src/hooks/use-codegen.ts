import { useState, useEffect, useCallback, useRef } from "react";

export const MOCK_GENERATION_DURATION_SECONDS = 15; // Fácilmente configurable para pruebas

export interface CodeGenStep {
  id: string;
  label: string;
  detail?: string;
  status: "completed" | "running" | "pending";
}

export interface CodeGenState {
  isGenerating: boolean;
  progress: number; // 0 to 100
  elapsedSeconds: number;
  totalDurationSeconds: number;
  currentStepIndex: number;
  activeStepTitle: string;
  steps: CodeGenStep[];
  logs: string[];
  specId: string | null;
  specName: string | null;
  projectId: string | null;
  projectName: string;
  status: "idle" | "generating" | "completed" | "cancelled" | "error";
  widgetOpen: boolean;
  isMinimized: boolean;
  showDetailModal: boolean;
  previewUrl: string | null;
  backendUrl: string | null;
  repoUrl: string | null;
  runId: string | null;
}

const DEFAULT_STEPS: Omit<CodeGenStep, "status">[] = [
  {
    id: "step_1",
    label: "Leyendo requirements.md y design.md",
    detail: "Extrayendo contratos de API y modelos de datos EARS",
  },
  {
    id: "step_2",
    label: "Planificando arquitectura del módulo",
    detail: "Estructurando rutas FastAPI y componentes React",
  },
  {
    id: "step_3",
    label: "Generando backend (FastAPI · SQLAlchemy)",
    detail: "Creando routers, schemas Pydantic y modelos DB",
  },
  {
    id: "step_4",
    label: "Generando frontend (React · Vite · TS)",
    detail: "Implementando UI, hooks TanStack y componentes Tailwind",
  },
  {
    id: "step_5",
    label: "Ejecutando pruebas y verificando sintaxis",
    detail: "Validando tipado TypeScript y linters",
  },
  {
    id: "step_6",
    label: "Empaquetando artefactos y persistiendo",
    detail: "Sincronizando sandbox local y repositorio",
  },
];

const INITIAL_STATE: CodeGenState = {
  isGenerating: false,
  progress: 0,
  elapsedSeconds: 0,
  totalDurationSeconds: MOCK_GENERATION_DURATION_SECONDS,
  currentStepIndex: 0,
  activeStepTitle: "",
  steps: DEFAULT_STEPS.map((s) => ({ ...s, status: "pending" })),
  logs: [],
  specId: null,
  specName: null,
  projectId: null,
  projectName: "",
  status: "idle",
  widgetOpen: false,
  isMinimized: false,
  showDetailModal: false,
  previewUrl: null,
  backendUrl: null,
  repoUrl: null,
  runId: null,
};

// Global singleton state listener for cross-component synchronization
type Listener = (state: CodeGenState) => void;
let globalState: CodeGenState = INITIAL_STATE;
const listeners = new Set<Listener>();

function emitChange() {
  listeners.forEach((l) => l(globalState));
}

function updateGlobalState(
  updater: Partial<CodeGenState> | ((prev: CodeGenState) => CodeGenState),
) {
  if (typeof updater === "function") {
    globalState = updater(globalState);
  } else {
    globalState = { ...globalState, ...updater };
  }
  emitChange();
}

let activeInterval: ReturnType<typeof setInterval> | null = null;

export function useCodeGen() {
  const [state, setState] = useState<CodeGenState>(globalState);
  const onDoneCallbackRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    const listener: Listener = (newState) => {
      setState(newState);
    };
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  const startGeneration = useCallback(
    (opts: {
      projectId: string;
      projectName: string;
      specId?: string | null;
      specName?: string | null;
      durationSeconds?: number;
      onDone?: () => void;
    }) => {
      if (activeInterval) {
        clearInterval(activeInterval);
        activeInterval = null;
      }

      onDoneCallbackRef.current = opts.onDone || null;
      const duration = opts.durationSeconds || MOCK_GENERATION_DURATION_SECONDS;
      const initialLogs = [
        "Iniciando sandbox local para generación de código...",
        `Proyecto: ${opts.projectName}`,
        `Módulo / Spec: ${opts.specName || "Root"}`,
        "Cargando especificaciones y diagramas UML...",
      ];

      const initialSteps: CodeGenStep[] = DEFAULT_STEPS.map((s, idx) => ({
        ...s,
        status: idx === 0 ? "running" : "pending",
      }));

      updateGlobalState({
        isGenerating: true,
        progress: 2,
        elapsedSeconds: 0,
        totalDurationSeconds: duration,
        currentStepIndex: 0,
        activeStepTitle: initialSteps[0].label,
        steps: initialSteps,
        logs: initialLogs,
        projectId: opts.projectId,
        projectName: opts.projectName,
        specId: opts.specId ?? null,
        specName: opts.specName ?? null,
        status: "generating",
        widgetOpen: true,
        isMinimized: false,
        showDetailModal: false,
        previewUrl: null,
        backendUrl: null,
        repoUrl: null,
        runId: `run_${Date.now().toString(36)}`,
      });

      const tickMs = 250;
      const totalTicks = (duration * 1000) / tickMs;
      let currentTick = 0;

      activeInterval = setInterval(() => {
        currentTick++;
        const progressRaw = Math.min(100, Math.round((currentTick / totalTicks) * 100));
        const elapsedSec = Math.round((currentTick * tickMs) / 1000);

        // Calculate current step index based on progress
        const totalSteps = DEFAULT_STEPS.length;
        const stepIndex = Math.min(totalSteps - 1, Math.floor((progressRaw / 100) * totalSteps));

        updateGlobalState((prev) => {
          const updatedSteps = prev.steps.map((step, idx) => {
            if (idx < stepIndex) return { ...step, status: "completed" as const };
            if (idx === stepIndex && progressRaw < 100)
              return { ...step, status: "running" as const };
            if (idx === stepIndex && progressRaw >= 100)
              return { ...step, status: "completed" as const };
            return { ...step, status: "pending" as const };
          });

          // Add log messages as steps progress
          const currentLogs = [...prev.logs];
          if (stepIndex > prev.currentStepIndex) {
            const completedStep = prev.steps[prev.currentStepIndex];
            if (completedStep) {
              currentLogs.push(`✓ Completado: ${completedStep.label}`);
            }
            const nextStep = updatedSteps[stepIndex];
            if (nextStep) {
              currentLogs.push(`>_ ${nextStep.label}`);
              if (nextStep.detail) {
                currentLogs.push(`   └─ ${nextStep.detail}`);
              }
            }
          }

          if (progressRaw >= 100) {
            if (activeInterval) {
              clearInterval(activeInterval);
              activeInterval = null;
            }
            currentLogs.push("✓ Generación de código finalizada con éxito.");
            currentLogs.push("   └─ Servidor backend listo en http://localhost:8000");
            currentLogs.push("   └─ Aplicación frontend lista en http://localhost:5173");

            if (onDoneCallbackRef.current) {
              onDoneCallbackRef.current();
            }

            return {
              ...prev,
              progress: 100,
              elapsedSeconds: duration,
              currentStepIndex: totalSteps - 1,
              activeStepTitle: "¡Código generado exitosamente!",
              steps: updatedSteps.map((s) => ({ ...s, status: "completed" as const })),
              logs: currentLogs,
              isGenerating: false,
              status: "completed",
              previewUrl: "http://localhost:5173",
              backendUrl: "http://localhost:8000/docs",
              repoUrl: "https://github.com",
            };
          }

          return {
            ...prev,
            progress: progressRaw,
            elapsedSeconds: elapsedSec,
            currentStepIndex: stepIndex,
            activeStepTitle: updatedSteps[stepIndex]?.label || prev.activeStepTitle,
            steps: updatedSteps,
            logs: currentLogs,
          };
        });
      }, tickMs);
    },
    [],
  );

  const cancelGeneration = useCallback(() => {
    if (activeInterval) {
      clearInterval(activeInterval);
      activeInterval = null;
    }
    updateGlobalState((prev) => ({
      ...prev,
      isGenerating: false,
      status: "cancelled",
      widgetOpen: false,
      logs: [...prev.logs, "⚠ Generación de código cancelada por el usuario."],
    }));
  }, []);

  const toggleWidget = useCallback(() => {
    updateGlobalState((prev) => ({ ...prev, widgetOpen: !prev.widgetOpen }));
  }, []);

  const openWidget = useCallback(() => {
    updateGlobalState({ widgetOpen: true });
  }, []);

  const closeWidget = useCallback(() => {
    updateGlobalState({ widgetOpen: false });
  }, []);

  const toggleMinimize = useCallback(() => {
    updateGlobalState((prev) => ({ ...prev, isMinimized: !prev.isMinimized }));
  }, []);

  const openDetailModal = useCallback(() => {
    updateGlobalState({ showDetailModal: true });
  }, []);

  const closeDetailModal = useCallback(() => {
    updateGlobalState({ showDetailModal: false });
  }, []);

  const resetState = useCallback(() => {
    if (activeInterval) {
      clearInterval(activeInterval);
      activeInterval = null;
    }
    updateGlobalState(INITIAL_STATE);
  }, []);

  return {
    ...state,
    startGeneration,
    cancelGeneration,
    toggleWidget,
    openWidget,
    closeWidget,
    toggleMinimize,
    openDetailModal,
    closeDetailModal,
    resetState,
  };
}
