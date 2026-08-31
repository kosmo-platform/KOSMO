import { useState, useEffect, useCallback, useRef } from "react";
import { streamCodeGen, cancelCodeGen } from "@/lib/api/api";

export const MOCK_GENERATION_DURATION_SECONDS = 15; // solo por compatibilidad con llamadores legacy

export interface CodeGenStep {
  id: string;
  label: string;
  detail?: string;
  status: "completed" | "running" | "pending";
}

export interface CodeGenState {
  isGenerating: boolean;
  progress: number; // legado del mock: ya no se usa (barra indeterminada)
  elapsedSeconds: number; // legado: sin uso
  totalDurationSeconds: number; // legado: sin uso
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
  commitSha: string | null;
  filesCount: number | null;
  lastError: string | null;
  lastErrorCode: string | null;
  runId: string | null;
}

const DEFAULT_STEPS: Omit<CodeGenStep, "status">[] = [
  {
    id: "step_1",
    label: "Leyendo specs y verificando credenciales",
    detail: "Preflight: keys LLM, slot code, GitHub y binario opencode",
  },
  {
    id: "step_2",
    label: "Preparando workspace del proyecto",
    detail: "AGENTS.md, opencode.json, specs/ y .gitignore",
  },
  {
    id: "step_3",
    label: "Generando código con opencode",
    detail: "Bucle del agente: edición de archivos y verificación",
  },
  {
    id: "step_4",
    label: "Ejecutando verificación (full)",
    detail: "Installs, tests y correcciones dinámicas",
  },
  {
    id: "step_5",
    label: "Sincronizando con GitHub",
    detail: "Commit feat(spec) — spec_id (si aplica)",
  },
  {
    id: "step_6",
    label: "Persistiendo resultado",
    detail: "doc_key=code y limpieza según retención",
  },
];

const INITIAL_STATE: CodeGenState = {
  isGenerating: false,
  progress: 0,
  elapsedSeconds: 0,
  totalDurationSeconds: 0,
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
  commitSha: null,
  filesCount: null,
  lastError: null,
  lastErrorCode: null,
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

let activeAbort: AbortController | null = null;
let lastToken: string | null = null;
const MAX_LOGS = 300;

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

  const pushLog = useCallback((line: string) => {
    updateGlobalState((prev) => ({ ...prev, logs: [...prev.logs, line].slice(-MAX_LOGS) }));
  }, []);

  const startGeneration = useCallback(
    (opts: {
      projectId: string;
      projectName: string;
      specId?: string | null;
      specName?: string | null;
      token?: string | null;
      level?: string;
      retention?: string;
      syncGithub?: boolean;
      durationSeconds?: number; // ignorado (compat con el mock)
      onDone?: () => void;
    }) => {
      activeAbort?.abort();
      if (!opts.token) {
        updateGlobalState({
          isGenerating: false,
          status: "error",
          lastError: "No hay sesión activa. Inicia sesión para generar código.",
        });
        return;
      }
      lastToken = opts.token;
      onDoneCallbackRef.current = opts.onDone || null;

      const runId = `run_${Date.now().toString(36)}`;
      const initialSteps: CodeGenStep[] = DEFAULT_STEPS.map((s, idx) => ({
        ...s,
        status: idx === 0 ? "running" : "pending",
      }));

      updateGlobalState({
        isGenerating: true,
        progress: 0,
        elapsedSeconds: 0,
        totalDurationSeconds: 0,
        currentStepIndex: 0,
        activeStepTitle: initialSteps[0].label,
        steps: initialSteps,
        logs: [
          "Iniciando generación de código con opencode…",
          `Proyecto: ${opts.projectName}`,
          `Módulo / Spec: ${opts.specName || "Scaffold"}`,
        ],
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
        commitSha: null,
        filesCount: null,
        lastError: null,
        lastErrorCode: null,
        runId,
      });

      const markStep = (idx: number) => {
        updateGlobalState((prev) => {
          const steps = prev.steps.map((s, i) => ({
            ...s,
            status:
              i < idx
                ? ("completed" as const)
                : i === idx
                  ? ("running" as const)
                  : ("pending" as const),
          }));
          return {
            ...prev,
            steps,
            currentStepIndex: idx,
            activeStepTitle: steps[idx]?.label || "",
          };
        });
      };

      activeAbort = streamCodeGen(
        opts.token,
        opts.projectId,
        {
          spec_id: opts.specId ?? null,
          level: opts.level,
          retention: opts.retention,
          sync_github: opts.syncGithub,
        },
        {
          onStatus: (phase, detail) => {
            const stepMap: Record<string, number> = {
              queued: 0,
              preparing: 1,
              cloning: 1,
              running: 2,
              pushing: 4,
              cleaning: 5,
            };
            markStep(stepMap[phase] ?? 2);
            pushLog(`• ${phase}${detail ? ` — ${detail}` : ""}`);
          },
          onText: () => {},
          onToolCall: ({ tool, output }) => {
            pushLog(`>_ ${tool}${output ? `\n   └─ ${output.slice(0, 400)}` : ""}`);
          },
          onFileWritten: (path) => {
            pushLog(`✓ ${path}`);
          },
          onDone: (p) => {
            updateGlobalState((prev) => ({
              ...prev,
              isGenerating: false,
              status: "completed",
              progress: 100,
              repoUrl: p.repo_url ?? prev.repoUrl,
              commitSha: p.commit_sha ?? null,
              filesCount: p.files_count ?? null,
              steps: prev.steps.map((s) => ({ ...s, status: "completed" as const })),
              activeStepTitle: "¡Código generado exitosamente!",
              logs: [
                ...prev.logs,
                "✓ Generación de código finalizada.",
                ...(p.files_count ? [`   └─ Archivos generados: ${p.files_count}`] : []),
                ...(p.commit_sha ? [`   └─ Commit: ${p.commit_sha.slice(0, 7)} en GitHub`] : []),
              ],
            }));
            onDoneCallbackRef.current?.();
          },
          onError: ({ code, message }) => {
            if (code === "cancelled") {
              updateGlobalState((prev) => ({
                ...prev,
                isGenerating: false,
                status: "cancelled",
                logs: [...prev.logs, "⚠ Generación cancelada por el usuario."],
              }));
              return;
            }
            updateGlobalState((prev) => ({
              ...prev,
              isGenerating: false,
              status: "error",
              lastError: message,
              lastErrorCode: code,
              logs: [...prev.logs, `✗ ${message}`],
            }));
          },
        },
      );
    },
    [pushLog],
  );

  const cancelGeneration = useCallback(async () => {
    activeAbort?.abort();
    const current = globalState;
    if (current.runId && current.projectId && lastToken) {
      try {
        await cancelCodeGen(lastToken, current.projectId, current.runId);
      } catch {
        /* el backend ya habrá terminado o el abort cerró el stream */
      }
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
    activeAbort?.abort();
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
