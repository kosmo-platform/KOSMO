import { useState, useEffect, useCallback } from "react";
import {
  streamCodegenEvents,
  attachCodegenStream,
  cancelCodeGen,
  getCodegenRun,
  listCodegenRuns,
} from "@/lib/api/api";
import { apiClient } from "@/lib/api/client";
import i18n from "@/i18n";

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
  userId?: string | null;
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
  durationMinutes: number | null;
  lastError: string | null;
  lastErrorCode: string | null;
  runId: string | null;
}

const DEFAULT_STEPS: Omit<CodeGenStep, "status">[] = [
  {
    id: "step_1",
    label: i18n.t("codegen.stepPreflight"),
    detail: i18n.t("codegen.stepPreflightDetail"),
  },
  {
    id: "step_2",
    label: i18n.t("codegen.stepPrepareWorkspace"),
    detail: i18n.t("codegen.stepPrepareWorkspaceDetail"),
  },
  {
    id: "step_3",
    label: i18n.t("codegen.stepGenerate"),
    detail: i18n.t("codegen.stepGenerateDetail"),
  },
  {
    id: "step_4",
    label: i18n.t("codegen.stepVerify"),
    detail: i18n.t("codegen.stepVerifyDetail"),
  },
  {
    id: "step_5",
    label: i18n.t("codegen.stepSyncGithub"),
    detail: i18n.t("codegen.stepSyncGithubDetail"),
  },
  {
    id: "step_6",
    label: i18n.t("codegen.stepPersist"),
    detail: i18n.t("codegen.stepPersistDetail"),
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
  userId: null,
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
  durationMinutes: null,
  lastError: null,
  lastErrorCode: null,
  runId: null,
};

// ---------------------------------------------------------------------------
// Singleton global + persistencia en localStorage (reconexión tras reload)
// ---------------------------------------------------------------------------
type Listener = (state: CodeGenState) => void;
let globalState: CodeGenState = INITIAL_STATE;
const listeners = new Set<Listener>();

const SNAPSHOT_KEY = "kosmo.codegen.run";
const MAX_LOGS = 300;

let lastSeq = 0;
let startedAtRef: number | null = null;

function persist() {
  try {
    const snapshot = {
      userId: globalState.userId,
      runId: globalState.runId,
      projectId: globalState.projectId,
      projectName: globalState.projectName,
      specId: globalState.specId,
      specName: globalState.specName,
      status: globalState.status,
      logs: globalState.logs.slice(-80),
      steps: globalState.steps,
      repoUrl: globalState.repoUrl,
      commitSha: globalState.commitSha,
      filesCount: globalState.filesCount,
      durationMinutes: globalState.durationMinutes,
      widgetOpen: globalState.widgetOpen,
      isMinimized: globalState.isMinimized,
      lastSeq,
      lastError: globalState.lastError,
      lastErrorCode: globalState.lastErrorCode,
      startedAt: startedAtRef,
    };
    localStorage.setItem(SNAPSHOT_KEY, JSON.stringify(snapshot));
  } catch {
    /* storage lleno o bloqueado: la reconexión se degrada sin persistir */
  }
}

export function clearPersisted() {
  try {
    localStorage.removeItem(SNAPSHOT_KEY);
  } catch {
    /* noop */
  }
}

export function hydrate(currentUserId?: string | null) {
  try {
    const raw = localStorage.getItem(SNAPSHOT_KEY);
    if (!raw) return;
    const snap = JSON.parse(raw) as Partial<CodeGenState> & {
      lastSeq?: number;
      startedAt?: number | null;
      userId?: string | null;
    };
    if (!snap.runId || !snap.projectId) return;

    // Si se pasa currentUserId y el snapshot pertenece a otro usuario, limpiar y arrancar limpios
    if (currentUserId && snap.userId && snap.userId !== currentUserId) {
      clearPersisted();
      globalState = INITIAL_STATE;
      emitChange();
      return;
    }

    const status = snap.status ?? "idle";
    if (status !== "idle" && snap.widgetOpen !== false) {
      globalState = {
        ...INITIAL_STATE,
        ...snap,
        status: status,
        isGenerating: status === "generating",
        widgetOpen: true,
        steps: snap.steps?.length ? snap.steps : INITIAL_STATE.steps,
      };
      lastSeq = snap.lastSeq ?? 0;
      startedAtRef = snap.startedAt ?? null;
      emitChange();
    }
  } catch {
    /* snapshot corrupto: arranque limpio */
  }
}
hydrate();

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
  persist();
  emitChange();
}

// ---------------------------------------------------------------------------
// Streaming: run inicial + re-attach estándar con dedupe por seq
// ---------------------------------------------------------------------------
let activeAbort: AbortController | null = null;
let lastToken: string | null = null;
let onDoneCallback: (() => void) | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let backoffMs = 2000;
let reconnectAttempts = 0;
const MAX_RECONNECT_ATTEMPTS = 5;
// El stream POST inicial está sano y abierto: NO re-conectarse (se auto-mataría).
let initialStreamOpen = false;

const STEP_MAP: Record<string, number> = {
  queued: 0,
  preparing: 1,
  cloning: 1,
  running: 2,
  verifying: 3,
  pushing: 4,
  cleaning: 5,
};

function markStep(idx: number) {
  updateGlobalState((prev) => {
    const steps = prev.steps.map((s, i) => ({
      ...s,
      status:
        i < idx ? ("completed" as const) : i === idx ? ("running" as const) : ("pending" as const),
    }));
    return {
      ...prev,
      steps,
      currentStepIndex: idx,
      activeStepTitle: steps[idx]?.label || "",
    };
  });
}

function pushLog(line: string) {
  updateGlobalState((prev) => ({ ...prev, logs: [...prev.logs, line].slice(-MAX_LOGS) }));
}

function applyEvent(kind: string, data: Record<string, unknown>) {
  const seq = typeof data.seq === "number" ? data.seq : null;
  if (seq !== null) {
    if (seq <= lastSeq) return;
    lastSeq = seq;
  }

  switch (kind) {
    case "status": {
      const phase = String(data.phase ?? "running");
      const detail = typeof data.detail === "string" && data.detail ? data.detail : null;
      markStep(STEP_MAP[phase] ?? 2);
      pushLog(`• ${phase}${detail ? ` — ${detail}` : ""}`);
      return;
    }
    case "text": {
      const text = String(data.text ?? "").trim();
      if (text) pushLog(`▸ ${text.slice(0, 500)}`);
      return;
    }
    case "tool_call": {
      const tool = String(data.tool ?? "");
      const output = typeof data.output === "string" ? data.output.slice(0, 400) : "";
      pushLog(`>_ ${tool}${output ? `\n   └─ ${output}` : ""}`);
      return;
    }
    case "file_written":
      pushLog(`✓ ${String(data.path ?? "")}`);
      return;
    case "done": {
      initialStreamOpen = false;
      updateGlobalState((prev) => ({
        ...prev,
        isGenerating: false,
        status: "completed",
        progress: 100,
        repoUrl: typeof data.repo_url === "string" ? data.repo_url : prev.repoUrl,
        commitSha: typeof data.commit_sha === "string" ? data.commit_sha : null,
        filesCount: typeof data.files_count === "number" ? data.files_count : null,
        durationMinutes: typeof data.duration_minutes === "number" ? data.duration_minutes : null,
        steps: prev.steps.map((s) => ({ ...s, status: "completed" as const })),
        activeStepTitle: i18n.t("codegen.successTitle"),
        logs: [
          ...prev.logs,
          `✓ ${i18n.t("codegen.generationCompletedLog")}`,
          ...(typeof data.duration_minutes === "number"
            ? [
                `   └─ ${i18n.t("codegen.durationLog", { duration: formatMinutes(data.duration_minutes) })}`,
              ]
            : []),
          ...(typeof data.files_count === "number"
            ? [`   └─ ${i18n.t("codegen.filesGeneratedLog", { count: data.files_count })}`]
            : []),
          ...(typeof data.commit_sha === "string"
            ? [`   └─ ${i18n.t("codegen.commitLog", { commit: data.commit_sha.slice(0, 7) })}`]
            : []),
        ],
      }));
      const cb = onDoneCallback;
      onDoneCallback = null;
      cb?.();
      return;
    }
    case "error": {
      const code = String(data.code ?? "unknown");
      let message = i18n.t("codegen.unknownError");
      const rawMsg = data.message;
      if (typeof rawMsg === "string") {
        message = rawMsg;
      } else if (Array.isArray(rawMsg)) {
        message = rawMsg
          .map((m) => {
            if (typeof m === "object" && m !== null) {
              const e = m as Record<string, unknown>;
              return typeof e.msg === "string" ? e.msg : JSON.stringify(e);
            }
            return String(m);
          })
          .join("; ");
      } else if (typeof rawMsg === "object" && rawMsg !== null) {
        const d = rawMsg as Record<string, unknown>;
        message =
          (typeof d.message === "string" && d.message) ||
          (typeof d.detail === "string" && d.detail) ||
          (typeof d.error === "string" && d.error) ||
          JSON.stringify(d);
      } else if (rawMsg !== undefined && rawMsg !== null) {
        message = String(rawMsg);
      }
      if (code === "cancelled") {
        initialStreamOpen = false;
        updateGlobalState((prev) => ({
          ...prev,
          isGenerating: false,
          status: "cancelled",
          logs: [...prev.logs, `⚠ ${i18n.t("codegen.cancelledByUser")}`],
        }));
        return;
      }
      if (code === "run_not_found") {
        // El run ya no existe en memoria: recuperar del documento durable.
        initialStreamOpen = false;
        void fallbackToDocument();
        return;
      }
      initialStreamOpen = false;
      updateGlobalState((prev) => ({
        ...prev,
        isGenerating: false,
        status: "error",
        lastError: message,
        lastErrorCode: code,
        logs: [...prev.logs, `✗ ${message}`],
      }));
      return;
    }
  }
}

export function formatMinutes(minutes: number): string {
  if (minutes < 1) {
    return `${Math.max(1, Math.round(minutes * 60))} s`;
  }
  const m = Math.floor(minutes);
  const s = Math.round((minutes - m) * 60);
  return s > 0 ? `${m} min ${s} s` : `${m} min`;
}

/**
 * Reanudación robusta desde el SERVIDOR (protección ante Ctrl+Shift+R / storage limpio):
 * si el estado global está idle, busca runs activos del proyecto y rehidrata + conecta.
 * El snapshot de localStorage queda como vía rápida; la verdad es el backend.
 */
export async function resumeFromServer(projectId?: string): Promise<boolean> {
  if (globalState.status !== "idle") return false;
  const token = await ensureToken();
  if (!token) return false;
  try {
    const runs = await listCodegenRuns(token, projectId);
    const active = runs.find((r) => r.active);
    if (!active) return false;
    const targetProjectId = projectId || active.project_id;
    if (!targetProjectId) return false;

    lastSeq = 0;
    lastToken = token;
    startedAtRef = active.started_at ? Date.parse(active.started_at) : Date.now();
    updateGlobalState({
      isGenerating: true,
      status: "generating",
      widgetOpen: true,
      isMinimized: false,
      showDetailModal: false,
      projectId: targetProjectId,
      projectName: active.project_name || globalState.projectName || targetProjectId,
      specId: active.spec_id ?? null,
      specName: active.spec_name ?? null,
      runId: active.run_id,
      currentStepIndex: 2,
      activeStepTitle: i18n.t("codegen.stepGenerate"),
      steps: INITIAL_STATE.steps.map((s, i) => ({
        ...s,
        status:
          i < 2 ? ("completed" as const) : i === 2 ? ("running" as const) : ("pending" as const),
      })),
      logs: [i18n.t("codegen.resumingFromServer")],
    });
    connect();
    return true;
  } catch {
    return false;
  }
}

function stopReconnect() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

function scheduleReconnect() {
  if (globalState.status !== "generating" || !globalState.runId) return;
  stopReconnect();
  reconnectAttempts += 1;
  if (reconnectAttempts > MAX_RECONNECT_ATTEMPTS) {
    applyEvent("error", {
      code: "connection_lost",
      message: i18n.t("codegen.serverRestarted"),
    });
    return;
  }
  const delay = backoffMs;
  backoffMs = Math.min(backoffMs * 2, 30000);
  reconnectTimer = setTimeout(() => {
    if (globalState.status === "generating" && document.visibilityState === "visible") {
      connect();
    }
  }, delay);
}

/** Último recurso: el run expiró en el backend → leer el documento durable doc_key=code. */
async function fallbackToDocument() {
  const { projectId, specId, status } = globalState;
  if (!projectId || status !== "generating") return;
  const token = await ensureToken();
  if (!token) {
    applyEvent("error", {
      code: "auth",
      message: i18n.t("codegen.noSessionToRestore"),
    });
    return;
  }
  try {
    const doc = await apiClient.get<{ content?: string }>(
      `/projects/${projectId}/documents/code${specId ? `?spec_id=${specId}` : ""}`,
      token,
    );
    if (doc?.content) {
      const parsed = JSON.parse(doc.content) as {
        status?: string;
        files_count?: number;
        commit_sha?: string;
        repo_url?: string;
        duration_minutes?: number;
        error?: string;
      };
      if (parsed.status === "completed") {
        applyEvent("done", {
          repo_url: parsed.repo_url,
          commit_sha: parsed.commit_sha,
          files_count: parsed.files_count,
          duration_minutes: parsed.duration_minutes,
        });
      } else if (parsed.status === "cancelled") {
        applyEvent("error", { code: "cancelled", message: i18n.t("codegen.cancelledDescription") });
      } else if (parsed.status === "running") {
        applyEvent("error", {
          code: "run_interrupted",
          message: i18n.t("codegen.serverRestarted"),
        });
      } else {
        applyEvent("error", {
          code: parsed.status || "error",
          message: parsed.error || i18n.t("codegen.endedWithoutResult"),
        });
      }
      return;
    }
    applyEvent("error", { code: "error", message: i18n.t("codegen.noStoredResult") });
  } catch {
    applyEvent("error", {
      code: "error",
      message: i18n.t("codegen.restoreResultError"),
    });
  }
}

/** Cierre de stream sin frame terminal: consultar el estado del run en el backend. */
async function handleStreamClosed() {
  if (globalState.status !== "generating") return;
  const { runId } = globalState;
  if (!runId) {
    applyEvent("error", {
      code: "error",
      message: i18n.t("codegen.connectionLostBeforeStart"),
    });
    return;
  }
  const token = await ensureToken();
  if (!token) {
    applyEvent("error", { code: "auth", message: i18n.t("codegen.sessionExpired") });
    return;
  }
  try {
    const st = await getCodegenRun(token, runId);
    if (st.active) {
      scheduleReconnect();
      return;
    }
    if (st.status === "completed") {
      applyEvent("done", {
        repo_url: st.repo_url,
        commit_sha: st.commit_sha,
        files_count: st.files_count,
        duration_minutes: st.duration_minutes,
      });
      return;
    }
    if (st.status === "cancelled") {
      applyEvent("error", { code: "cancelled", message: i18n.t("codegen.cancelledDescription") });
      return;
    }
    applyEvent("error", {
      code: st.status || "error",
      message: i18n.t("codegen.endedWithoutResult"),
    });
  } catch {
    // 404 (gracia expirada) u otra falla → documento durable.
    void fallbackToDocument();
  }
}

function handleStreamError(code: string, message: string) {
  initialStreamOpen = false;
  if (code === "auth") {
    applyEvent("error", { code: "auth", message });
    return;
  }
  if (code === "run_not_found") {
    void fallbackToDocument();
    return;
  }
  if (code === "stream_closed") {
    void handleStreamClosed();
    return;
  }
  if (globalState.status === "generating") {
    if (!globalState.runId) {
      applyEvent("error", { code, message });
      return;
    }
    scheduleReconnect();
  }
}

async function ensureToken(): Promise<string | null> {
  if (lastToken) return lastToken;
  try {
    const raw = typeof window !== "undefined" ? localStorage.getItem("kosmo_auth_session") : null;
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed?.access_token) {
        lastToken = parsed.access_token;
        return lastToken;
      }
    }
    return null;
  } catch {
    return null;
  }
}

function connect() {
  if (globalState.status !== "generating" || !globalState.runId) return;
  if (initialStreamOpen) return; // el stream POST inicial sigue sano
  void ensureToken().then((token) => {
    if (!token || globalState.status !== "generating" || initialStreamOpen) return;
    activeAbort?.abort();
    stopReconnect();
    activeAbort = attachCodegenStream(token, globalState.runId as string, lastSeq, {
      onEvent: (kind, data) => {
        reconnectAttempts = 0;
        backoffMs = 2000;
        applyEvent(kind, data);
      },
      onError: ({ code, message }) => handleStreamError(code, message),
    });
  });
}

export function resetCodeGenState() {
  activeAbort?.abort();
  stopReconnect();
  lastSeq = 0;
  startedAtRef = null;
  onDoneCallback = null;
  initialStreamOpen = false;
  lastToken = null;
  reconnectAttempts = 0;
  backoffMs = 2000;
  clearPersisted();
  updateGlobalState(INITIAL_STATE);
}

export function useCodeGen() {
  const [state, setState] = useState<CodeGenState>(globalState);

  useEffect(() => {
    const listener: Listener = (newState) => {
      setState(newState);
    };
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  // Re-attach automático: al hidratar un run "generating" (reload) o al cambiar de
  // estado. NUNCA mientras el stream POST inicial siga abierto (se auto-mataría).
  useEffect(() => {
    if (state.status === "generating" && state.runId && !initialStreamOpen) {
      backoffMs = 2000;
      connect();
    } else {
      stopReconnect();
    }
  }, [state.status, state.runId]);

  useEffect(() => {
    const onVisibility = () => {
      if (
        document.visibilityState === "visible" &&
        globalState.status === "generating" &&
        !initialStreamOpen
      ) {
        backoffMs = 2000;
        connect();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  const startGeneration = useCallback(
    (opts: {
      projectId: string;
      projectName: string;
      userId?: string | null;
      specId?: string | null;
      specName?: string | null;
      token?: string | null;
      level?: string;
      retention?: string;
      syncGithub?: boolean;
      publishOnly?: boolean;
      durationSeconds?: number; // ignorado (compat con el mock)
      onDone?: () => void;
    }) => {
      activeAbort?.abort();
      stopReconnect();
      if (!opts.token) {
        updateGlobalState({
          isGenerating: false,
          status: "error",
          lastError: i18n.t("codegen.noSessionToGenerate"),
          lastErrorCode: "auth",
        });
        return;
      }
      lastToken = opts.token;
      lastSeq = 0;
      reconnectAttempts = 0;
      backoffMs = 2000;
      initialStreamOpen = true;
      onDoneCallback = opts.onDone || null;
      startedAtRef = Date.now();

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
          i18n.t(opts.publishOnly ? "codegen.publishingExisting" : "codegen.startingWithOpencode"),
          i18n.t("codegen.projectLog", { name: opts.projectName }),
          i18n.t("codegen.moduleLog", { name: opts.specName || i18n.t("codegen.scaffold") }),
        ],
        projectId: opts.projectId,
        projectName: opts.projectName,
        userId: opts.userId ?? null,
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
        durationMinutes: null,
        lastError: null,
        lastErrorCode: null,
        runId: null, // el servidor lo entrega en el primer frame `run`
      });

      activeAbort = streamCodegenEvents(
        opts.token,
        opts.projectId,
        {
          spec_id: opts.specId ?? null,
          level: opts.level,
          retention: opts.retention,
          sync_github: opts.syncGithub,
          publish_only: opts.publishOnly,
        },
        {
          onRun: (runId) => {
            updateGlobalState((prev) => ({ ...prev, runId }));
          },
          onEvent: (kind, data) => {
            reconnectAttempts = 0;
            backoffMs = 2000;
            applyEvent(kind, data);
          },
          onError: ({ code, message }) => handleStreamError(code, message),
        },
      );
    },
    [],
  );

  const cancelGeneration = useCallback(async () => {
    if (!window.confirm(i18n.t("codegen.cancelDeletesAll"))) {
      return;
    }
    activeAbort?.abort();
    stopReconnect();
    initialStreamOpen = false;
    const current = globalState;
    if (current.runId && current.projectId) {
      const token = await ensureToken();
      if (token) {
        try {
          await cancelCodeGen(token, current.projectId, current.runId);
        } catch {
          /* el backend ya habrá terminado o el abort cerró el stream */
        }
      }
    }
    updateGlobalState((prev) => ({
      ...prev,
      isGenerating: false,
      status: "cancelled",
      widgetOpen: false,
      logs: [...prev.logs, `⚠ ${i18n.t("codegen.cancelledByUser")}`],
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
    resetCodeGenState();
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
