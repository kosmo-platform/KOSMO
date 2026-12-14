import { useState, useEffect, useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  streamCodegenEvents,
  attachCodegenStream,
  cancelCodeGen,
  getCodegenRun,
  listCodegenRuns,
} from "@/lib/api/api";
import { apiClient } from "@/lib/api/client";
import type { CodegenSettings } from "@/lib/api/api";
import { getLatestCodegenSettings } from "./use-codegen-settings";
import i18n from "@/i18n";
import { toast } from "sonner";

export interface CodeGenStep {
  id: string;
  label: string;
  detail?: string;
  status: "completed" | "running" | "pending";
}

export interface CodeGenState {
  isGenerating: boolean;
  progress: number;
  elapsedSeconds: number;
  totalDurationSeconds: number;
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
  warnings: string[] | null;
  lastError: string | null;
  lastErrorCode: string | null;
  runId: string | null;
}

interface CodeGenRunSummary {
  key: string;
  runId: string | null;
  projectId: string;
  projectName: string;
  specId: string | null;
  specName: string | null;
  status: CodeGenState["status"];
  isGenerating: boolean;
  activeStepTitle: string;
  startedAt: number | null;
  lastError: string | null;
}

interface CodeGenSnapshot {
  state: CodeGenState;
  runs: CodeGenRunSummary[];
  selectedKey: string | null;
  activeCount: number;
}

interface CodeGenRun extends CodeGenState {
  key: string;
  startedAt: number | null;
  lastSeq: number;
  reconnectAttempts: number;
  backoffMs: number;
  initialStreamOpen: boolean;
}

const EXECUTION_STEP_KEYS_BY_ID: Record<string, { labelKey: string; detailKey: string }> = {
  step_1: { labelKey: "codegen.stepPreflight", detailKey: "codegen.stepPreflightDetail" },
  step_2: {
    labelKey: "codegen.stepPrepareWorkspace",
    detailKey: "codegen.stepPrepareWorkspaceDetail",
  },
  step_3: { labelKey: "codegen.stepGenerate", detailKey: "codegen.stepGenerateDetail" },
  step_4: { labelKey: "codegen.stepVerify", detailKey: "codegen.stepVerifyDetail" },
  step_5: { labelKey: "codegen.stepSyncGithub", detailKey: "codegen.stepSyncGithubDetail" },
};

const EXECUTION_STEP_CATALOG_BY_ORDER: Record<number, Omit<CodeGenStep, "status">> = {
  0: {
    id: "step_1",
    label: i18n.t("codegen.stepPreflight"),
    detail: i18n.t("codegen.stepPreflightDetail"),
  },
  1: {
    id: "step_2",
    label: i18n.t("codegen.stepPrepareWorkspace"),
    detail: i18n.t("codegen.stepPrepareWorkspaceDetail"),
  },
  2: {
    id: "step_3",
    label: i18n.t("codegen.stepGenerate"),
    detail: i18n.t("codegen.stepGenerateDetail"),
  },
  3: {
    id: "step_4",
    label: i18n.t("codegen.stepVerify"),
    detail: i18n.t("codegen.stepVerifyDetail"),
  },
  4: {
    id: "step_5",
    label: i18n.t("codegen.stepSyncGithub"),
    detail: i18n.t("codegen.stepSyncGithubDetail"),
  },
};

function buildExecutionStepsFromSettings(settings: CodegenSettings): Omit<CodeGenStep, "status">[] {
  const configuredPhases = settings.execution_phases ?? [];
  if (!configuredPhases.length) {
    return Object.values(EXECUTION_STEP_CATALOG_BY_ORDER);
  }
  const githubRequired = settings.sync_github || settings.retention === "delete";
  const seenOrders = new Set<number>();
  const resolvedSteps: Omit<CodeGenStep, "status">[] = [];
  for (const phase of [...configuredPhases].sort((a, b) => a.order - b.order)) {
    if (phase.requires_github_sync && !githubRequired) continue;
    if (seenOrders.has(phase.order)) continue;
    seenOrders.add(phase.order);
    const descriptor = EXECUTION_STEP_CATALOG_BY_ORDER[phase.order];
    if (descriptor) {
      resolvedSteps.push(descriptor);
    } else {
      resolvedSteps.push({ id: phase.phase_id, label: phase.phase_id });
    }
  }
  return resolvedSteps;
}

function resolveExecutionStepIndex(phaseId: string, stepsLength: number): number {
  const configuredPhases = getLatestCodegenSettings().execution_phases ?? [];
  const matched = configuredPhases.find((phase) => phase.phase_id === phaseId);
  const rawIndex = matched ? matched.order : 2;
  if (stepsLength <= 0) return 0;
  return Math.min(rawIndex, stepsLength - 1);
}

const INITIAL_STATE: CodeGenState = {
  isGenerating: false,
  progress: 0,
  elapsedSeconds: 0,
  totalDurationSeconds: 0,
  currentStepIndex: 0,
  activeStepTitle: "",
  steps: Object.values(EXECUTION_STEP_CATALOG_BY_ORDER).map((step) => ({
    ...step,
    status: "pending",
  })),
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
  warnings: null,
  lastError: null,
  lastErrorCode: null,
  runId: null,
};

const RUNS_SNAPSHOT_KEY = "kosmo.codegen.runs";
const LEGACY_SNAPSHOT_KEY = "kosmo.codegen.run";
const MAX_LOGS = 300;
const MAX_RECONNECT_ATTEMPTS = 5;

type Listener = (snapshot: CodeGenSnapshot) => void;

const runs = new Map<string, CodeGenRun>();
const listeners = new Set<Listener>();
const controllers = new Map<string, AbortController>();
const connecting = new Set<string>();
const reconnectTimers = new Map<string, ReturnType<typeof setTimeout>>();
const onDoneCallbacks = new Map<string, (() => void) | null>();

let selectedKey: string | null = null;
let lastToken: string | null = null;
let localRunCounter = 0;
let resumeInFlight: Promise<boolean> | null = null;

function newKey(): string {
  localRunCounter += 1;
  return `local-${Date.now()}-${localRunCounter}`;
}

function createRun(key: string, state: CodeGenState, startedAt: number | null = null): CodeGenRun {
  return {
    ...state,
    key,
    startedAt,
    lastSeq: 0,
    reconnectAttempts: 0,
    backoffMs: 2000,
    initialStreamOpen: false,
  };
}

function toSummary(run: CodeGenRun): CodeGenRunSummary {
  return {
    key: run.key,
    runId: run.runId,
    projectId: run.projectId ?? "",
    projectName: run.projectName,
    specId: run.specId,
    specName: run.specName,
    status: run.status,
    isGenerating: run.status === "generating" && run.isGenerating,
    activeStepTitle: run.activeStepTitle,
    startedAt: run.startedAt,
    lastError: run.lastError,
  };
}

function selectedRun(): CodeGenRun | null {
  return selectedKey ? (runs.get(selectedKey) ?? null) : null;
}

function activeRunCount(): number {
  return [...runs.values()].filter((run) => run.isGenerating && run.status === "generating").length;
}

function getSnapshot(): CodeGenSnapshot {
  const summaries = [...runs.values()].map(toSummary);
  return {
    state: selectedRun() ?? INITIAL_STATE,
    runs: summaries,
    selectedKey,
    activeCount: summaries.filter((run) => run.isGenerating).length,
  };
}

function emit() {
  const snapshot = getSnapshot();
  listeners.forEach((listener) => listener(snapshot));
}

function persist() {
  try {
    const payload = {
      selectedKey,
      runs: [...runs.values()].map((run) => ({
        key: run.key,
        startedAt: run.startedAt,
        lastSeq: run.lastSeq,
        state: {
          userId: run.userId,
          runId: run.runId,
          projectId: run.projectId,
          projectName: run.projectName,
          specId: run.specId,
          specName: run.specName,
          status: run.status,
          logs: run.logs.slice(-80),
          steps: run.steps,
          repoUrl: run.repoUrl,
          commitSha: run.commitSha,
          filesCount: run.filesCount,
          durationMinutes: run.durationMinutes,
          warnings: run.warnings,
          widgetOpen: run.widgetOpen,
          isMinimized: run.isMinimized,
          currentStepIndex: run.currentStepIndex,
          activeStepTitle: run.activeStepTitle,
          lastError: run.lastError,
          lastErrorCode: run.lastErrorCode,
        },
      })),
    };
    localStorage.setItem(RUNS_SNAPSHOT_KEY, JSON.stringify(payload));
  } catch {
    /* storage lleno o bloqueado */
  }
}

function clearPersisted() {
  try {
    localStorage.removeItem(RUNS_SNAPSHOT_KEY);
    localStorage.removeItem(LEGACY_SNAPSHOT_KEY);
  } catch {
    /* noop */
  }
}

export function hydrate(currentUserId?: string | null) {
  try {
    const raw = localStorage.getItem(RUNS_SNAPSHOT_KEY);
    if (raw) {
      const payload = JSON.parse(raw) as {
        selectedKey?: string | null;
        runs?: Array<{
          key?: string;
          startedAt?: number | null;
          lastSeq?: number;
          state?: Partial<CodeGenState>;
        }>;
      };
      const restored = (payload.runs ?? [])
        .filter((entry) => entry?.state?.projectId)
        .filter((entry) => {
          const userId = entry.state?.userId;
          return !(currentUserId && userId && userId !== currentUserId);
        });
      if (restored.length === 0) {
        runs.clear();
        selectedKey = null;
        clearPersisted();
        emit();
        return;
      }
      runs.clear();
      for (const entry of restored) {
        const orphanedBeforeStart = entry.state?.status === "generating" && !entry.state?.runId;
        const state = {
          ...INITIAL_STATE,
          ...entry.state,
          status: orphanedBeforeStart ? "error" : (entry.state?.status ?? "idle"),
          isGenerating: !orphanedBeforeStart && entry.state?.status === "generating",
          lastError: orphanedBeforeStart
            ? i18n.t("codegen.connectionLostBeforeStart")
            : (entry.state?.lastError ?? null),
          lastErrorCode: orphanedBeforeStart
            ? "stream_closed"
            : (entry.state?.lastErrorCode ?? null),
          steps: entry.state?.steps?.length ? entry.state.steps : INITIAL_STATE.steps,
        } as CodeGenState;
        const key = entry.key ?? newKey();
        const run = createRun(key, state, entry.startedAt ?? null);
        run.lastSeq = entry.lastSeq ?? 0;
        runs.set(key, run);
      }
      selectedKey =
        payload.selectedKey && runs.has(payload.selectedKey)
          ? payload.selectedKey
          : ([...runs.keys()][0] ?? null);
      emit();
      return;
    }

    const legacy = localStorage.getItem(LEGACY_SNAPSHOT_KEY);
    if (!legacy) return;
    const snap = JSON.parse(legacy) as Partial<CodeGenState> & {
      lastSeq?: number;
      startedAt?: number | null;
      userId?: string | null;
    };
    if (!snap.runId || !snap.projectId) return;
    if (currentUserId && snap.userId && snap.userId !== currentUserId) {
      clearPersisted();
      return;
    }
    const key = newKey();
    const state = {
      ...INITIAL_STATE,
      ...snap,
      status: snap.status ?? "idle",
      isGenerating: snap.status === "generating",
      steps: snap.steps?.length ? snap.steps : INITIAL_STATE.steps,
    } as CodeGenState;
    const run = createRun(key, state, snap.startedAt ?? null);
    run.lastSeq = snap.lastSeq ?? 0;
    runs.clear();
    runs.set(key, run);
    selectedKey = key;
    emit();
  } catch {
    /* snapshot corrupto: arranque limpio */
  }
}

function updateRun(
  key: string,
  updater: Partial<CodeGenState> | ((prev: CodeGenState) => CodeGenState),
) {
  const run = runs.get(key);
  if (!run) return;
  const next = typeof updater === "function" ? updater(run) : { ...run, ...updater };
  runs.set(key, { ...run, ...next });
  persist();
  emit();
}

function markStep(key: string, idx: number) {
  updateRun(key, (prev) => {
    const steps = prev.steps.map((step, index) => ({
      ...step,
      status:
        index < idx
          ? ("completed" as const)
          : index === idx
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
}

function pushLog(key: string, line: string) {
  updateRun(key, (prev) => ({
    ...prev,
    logs: [...prev.logs, line].slice(-MAX_LOGS),
  }));
}

function applyEvent(key: string, kind: string, data: Record<string, unknown>) {
  const run = runs.get(key);
  if (!run) return;
  const seq = typeof data.seq === "number" ? data.seq : null;
  if (seq !== null) {
    if (seq <= run.lastSeq) return;
    run.lastSeq = seq;
  }

  switch (kind) {
    case "status": {
      const phase = String(data.phase ?? "running");
      const detail = typeof data.detail === "string" && data.detail ? data.detail : null;
      markStep(key, resolveExecutionStepIndex(phase, run.steps.length));
      pushLog(key, `• ${phase}${detail ? ` — ${detail}` : ""}`);
      return;
    }
    case "text": {
      const text = String(data.text ?? "").trim();
      if (text) pushLog(key, `▸ ${text.slice(0, 500)}`);
      return;
    }
    case "tool_call": {
      const tool = String(data.tool ?? "");
      const output = typeof data.output === "string" ? data.output.slice(0, 400) : "";
      pushLog(key, `>_ ${tool}${output ? `\n   └─ ${output}` : ""}`);
      return;
    }
    case "file_written":
      pushLog(key, `✓ ${String(data.path ?? "")}`);
      return;
    case "done": {
      run.initialStreamOpen = false;
      controllers.delete(key);
      stopReconnect(key);
      updateRun(key, (prev) => ({
        ...prev,
        isGenerating: false,
        status: "completed",
        progress: 100,
        repoUrl: typeof data.repo_url === "string" ? data.repo_url : prev.repoUrl,
        commitSha: typeof data.commit_sha === "string" ? data.commit_sha : null,
        filesCount: typeof data.files_count === "number" ? data.files_count : null,
        durationMinutes: typeof data.duration_minutes === "number" ? data.duration_minutes : null,
        warnings: Array.isArray(data.warnings)
          ? data.warnings.filter((w): w is string => typeof w === "string")
          : null,
        steps: prev.steps.map((step) => ({ ...step, status: "completed" as const })),
        activeStepTitle: i18n.t("codegen.successTitle"),
        logs: [
          ...prev.logs,
          `✓ ${i18n.t("codegen.generationCompletedLog")}`,
          ...(typeof data.duration_minutes === "number"
            ? [
                `   └─ ${i18n.t("codegen.durationLog", {
                  duration: formatMinutes(data.duration_minutes),
                })}`,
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
      const callback = onDoneCallbacks.get(key);
      onDoneCallbacks.delete(key);
      callback?.();
      if (run.projectId) {
        window.dispatchEvent(
          new CustomEvent("kosmo:refresh-generated", { detail: { projectId: run.projectId } }),
        );
      }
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
          .map((item) => {
            if (typeof item === "object" && item !== null) {
              const entry = item as Record<string, unknown>;
              return typeof entry.msg === "string" ? entry.msg : JSON.stringify(entry);
            }
            return String(item);
          })
          .join("; ");
      } else if (typeof rawMsg === "object" && rawMsg !== null) {
        const detail = rawMsg as Record<string, unknown>;
        message =
          (typeof detail.message === "string" && detail.message) ||
          (typeof detail.detail === "string" && detail.detail) ||
          (typeof detail.error === "string" && detail.error) ||
          JSON.stringify(detail);
      } else if (rawMsg !== undefined && rawMsg !== null) {
        message = String(rawMsg);
      }
      run.initialStreamOpen = false;
      controllers.delete(key);
      stopReconnect(key);
      if (code === "cancelled") {
        updateRun(key, (prev) => ({
          ...prev,
          isGenerating: false,
          status: "cancelled",
          logs: [...prev.logs, `⚠ ${i18n.t("codegen.cancelledByUser")}`],
        }));
        return;
      }
      if (code === "run_not_found") {
        void fallbackToDocument(key);
        return;
      }
      updateRun(key, (prev) => ({
        ...prev,
        isGenerating: false,
        status: "error",
        lastError: message,
        lastErrorCode: code,
        logs: [...prev.logs, `✗ ${message}`],
      }));
    }
  }
}

export function formatMinutes(minutes: number): string {
  if (minutes < 1) {
    return `${Math.max(1, Math.round(minutes * 60))} s`;
  }
  const wholeMinutes = Math.floor(minutes);
  const seconds = Math.round((minutes - wholeMinutes) * 60);
  return seconds > 0 ? `${wholeMinutes} min ${seconds} s` : `${wholeMinutes} min`;
}

export function resumeFromServer(projectId?: string): Promise<boolean> {
  if (resumeInFlight) return resumeInFlight;
  resumeInFlight = (async () => {
    const token = await ensureToken();
    if (!token) return false;
    try {
      const remote = await listCodegenRuns(token);
      lastToken = token;

      // Reconciliar runs locales que seguían "generating" pero ya terminaron en el servidor
      // (o desaparecieron tras un reinicio / expiración en el servidor).
      for (const localRun of [...runs.values()]) {
        if (localRun.status !== "generating") continue;
        const match = localRun.runId ? remote.find((r) => r.run_id === localRun.runId) : undefined;
        if (match && !match.active) {
          if (match.status === "completed") {
            applyEvent(localRun.key, "done", {
              repo_url: match.repo_url,
              commit_sha: match.commit_sha,
              files_count: match.files_count,
              duration_minutes: match.duration_minutes,
              warnings: match.warnings,
            });
          } else if (match.status === "cancelled") {
            applyEvent(localRun.key, "error", {
              code: "cancelled",
              message: i18n.t("codegen.cancelledDescription"),
            });
          } else {
            applyEvent(localRun.key, "error", {
              code: match.status === "push_failed" ? "github_push_failed" : match.status || "error",
              message: match.error || i18n.t("codegen.endedWithoutResult"),
            });
          }
        } else if (!match && !localRun.initialStreamOpen) {
          if (localRun.runId) {
            void fallbackToDocument(localRun.key);
          } else if (Date.now() - (localRun.startedAt ?? 0) > 10_000) {
            applyEvent(localRun.key, "error", {
              code: "connection_lost",
              message: i18n.t("codegen.serverRestarted"),
            });
          }
        }
      }

      if (remote.length === 0) return false;

      const active = remote.filter((run) => run.active);
      if (active.length === 0) return false;

      for (const remoteRun of active) {
        const existing = [...runs.values()].find((run) => run.runId === remoteRun.run_id);
        // Adoptar y limpiar cualquier run huérfano local (runId: null) del mismo proyecto/spec.
        for (const candidate of [...runs.values()]) {
          if (
            !candidate.runId &&
            !candidate.initialStreamOpen &&
            candidate.projectId === remoteRun.project_id &&
            (candidate.specId ?? null) === (remoteRun.spec_id ?? null)
          ) {
            runs.delete(candidate.key);
            if (selectedKey === candidate.key) selectedKey = null;
          }
        }
        const key = existing?.key ?? `run-${remoteRun.run_id}`;
        const preservedStepIndex = existing ? Math.max(2, existing.currentStepIndex) : 2;
        const hasMoreProgressedSteps = Boolean(existing && existing.currentStepIndex > 2);
        const state: CodeGenState = {
          ...(existing ?? INITIAL_STATE),
          isGenerating: true,
          status: "generating",
          widgetOpen: true,
          projectId: remoteRun.project_id,
          projectName: remoteRun.project_name || existing?.projectName || remoteRun.project_id,
          specId: remoteRun.spec_id ?? null,
          specName: remoteRun.spec_name ?? null,
          runId: remoteRun.run_id,
          currentStepIndex: preservedStepIndex,
          activeStepTitle:
            hasMoreProgressedSteps && existing?.activeStepTitle
              ? existing.activeStepTitle
              : i18n.t("codegen.stepGenerate"),
          steps:
            hasMoreProgressedSteps && existing?.steps?.length
              ? existing.steps
              : INITIAL_STATE.steps.map((step, index) => ({
                  ...step,
                  status:
                    index < 2
                      ? ("completed" as const)
                      : index === 2
                        ? ("running" as const)
                        : ("pending" as const),
                })),
          logs: existing?.logs?.length ? existing.logs : [i18n.t("codegen.resumingFromServer")],
        };
        const run = createRun(
          key,
          state,
          remoteRun.started_at ? Date.parse(remoteRun.started_at) : Date.now(),
        );
        run.lastSeq = existing?.lastSeq ?? 0;
        runs.set(key, run);
        const selectedRunStillActive =
          selectedKey && runs.get(selectedKey)?.status === "generating";
        if (!selectedRunStillActive || (projectId && remoteRun.project_id === projectId)) {
          selectedKey = key;
        }
      }
      persist();
      emit();
      for (const run of runs.values()) {
        if (run.isGenerating && run.runId) connect(run.key);
      }
      return true;
    } catch {
      return false;
    }
  })().finally(() => {
    resumeInFlight = null;
  });
  return resumeInFlight;
}

function stopReconnect(key: string) {
  const timer = reconnectTimers.get(key);
  if (timer) {
    clearTimeout(timer);
    reconnectTimers.delete(key);
  }
}

function scheduleReconnect(key: string) {
  const run = runs.get(key);
  if (!run || run.status !== "generating" || !run.runId) return;
  stopReconnect(key);
  run.reconnectAttempts += 1;
  if (run.reconnectAttempts > MAX_RECONNECT_ATTEMPTS) {
    applyEvent(key, "error", {
      code: "connection_lost",
      message: i18n.t("codegen.serverRestarted"),
    });
    return;
  }
  const delay = run.backoffMs;
  run.backoffMs = Math.min(run.backoffMs * 2, 30000);
  reconnectTimers.set(
    key,
    setTimeout(() => {
      const current = runs.get(key);
      if (current?.status === "generating" && document.visibilityState === "visible") {
        connect(key);
      }
    }, delay),
  );
}

async function fallbackToDocument(key: string) {
  const run = runs.get(key);
  if (!run?.projectId || run.status !== "generating") return;
  const token = await ensureToken();
  if (!token) {
    applyEvent(key, "error", {
      code: "auth",
      message: i18n.t("codegen.noSessionToRestore"),
    });
    return;
  }
  try {
    const stored = await apiClient.get<{ content?: string }>(
      `/projects/${run.projectId}/documents/code${run.specId ? `?spec_id=${run.specId}` : ""}`,
      token,
    );
    if (!stored?.content) {
      applyEvent(key, "error", { code: "error", message: i18n.t("codegen.noStoredResult") });
      return;
    }
    const parsed = JSON.parse(stored.content) as {
      status?: string;
      files_count?: number;
      commit_sha?: string;
      repo_url?: string;
      duration_minutes?: number;
      warnings?: string[];
      error?: string;
    };
    if (parsed.status === "completed") {
      applyEvent(key, "done", {
        repo_url: parsed.repo_url,
        commit_sha: parsed.commit_sha,
        files_count: parsed.files_count,
        duration_minutes: parsed.duration_minutes,
        warnings: parsed.warnings,
      });
    } else if (parsed.status === "cancelled") {
      applyEvent(key, "error", {
        code: "cancelled",
        message: i18n.t("codegen.cancelledDescription"),
      });
    } else if (parsed.status === "running") {
      applyEvent(key, "error", {
        code: "run_interrupted",
        message: i18n.t("codegen.serverRestarted"),
      });
    } else {
      const mappedCode =
        parsed.status === "push_failed" ? "github_push_failed" : parsed.status || "error";
      applyEvent(key, "error", {
        code: mappedCode,
        message: parsed.error || i18n.t("codegen.endedWithoutResult"),
      });
    }
  } catch {
    applyEvent(key, "error", {
      code: "error",
      message: i18n.t("codegen.restoreResultError"),
    });
  }
}

async function handleStreamClosed(key: string) {
  const run = runs.get(key);
  if (!run || run.status !== "generating") return;
  if (!run.runId) {
    applyEvent(key, "error", {
      code: "error",
      message: i18n.t("codegen.connectionLostBeforeStart"),
    });
    return;
  }
  const token = await ensureToken();
  if (!token) {
    applyEvent(key, "error", { code: "auth", message: i18n.t("codegen.sessionExpired") });
    return;
  }
  try {
    const status = await getCodegenRun(token, run.runId);
    if (status.active) {
      scheduleReconnect(key);
      return;
    }
    if (status.status === "completed") {
      applyEvent(key, "done", {
        repo_url: status.repo_url,
        commit_sha: status.commit_sha,
        files_count: status.files_count,
        duration_minutes: status.duration_minutes,
        warnings: status.warnings,
      });
      return;
    }
    if (status.status === "cancelled") {
      applyEvent(key, "error", {
        code: "cancelled",
        message: i18n.t("codegen.cancelledDescription"),
      });
      return;
    }
    const mappedCode =
      status.status === "push_failed" ? "github_push_failed" : status.status || "error";
    applyEvent(key, "error", {
      code: mappedCode,
      message: status.error || i18n.t("codegen.endedWithoutResult"),
    });
  } catch {
    void fallbackToDocument(key);
  }
}

function handleStreamError(key: string, code: string, message: string) {
  const run = runs.get(key);
  if (!run) return;
  run.initialStreamOpen = false;
  controllers.delete(key);
  if (code === "auth") {
    applyEvent(key, "error", { code: "auth", message });
    return;
  }
  if (code === "run_not_found") {
    void fallbackToDocument(key);
    return;
  }
  if (code === "stream_closed") {
    void handleStreamClosed(key);
    return;
  }
  if (run.status === "generating") {
    if (!run.runId) {
      applyEvent(key, "error", { code, message });
      if (code === "network" && run.projectId) {
        const projectId = run.projectId;
        window.setTimeout(() => {
          if (runs.get(key)?.status === "error") {
            void resumeFromServer(projectId);
          }
        }, 2000);
      }
      return;
    }
    scheduleReconnect(key);
  }
}

async function ensureToken(): Promise<string | null> {
  try {
    const raw = typeof window !== "undefined" ? localStorage.getItem("kosmo_auth_session") : null;
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed?.access_token) {
        lastToken = parsed.access_token;
        return lastToken;
      }
    }
    lastToken = null;
    return null;
  } catch {
    return lastToken;
  }
}

function connect(key: string) {
  const run = runs.get(key);
  if (
    !run ||
    run.status !== "generating" ||
    !run.runId ||
    run.initialStreamOpen ||
    controllers.has(key) ||
    connecting.has(key)
  ) {
    return;
  }
  connecting.add(key);
  void ensureToken().then((token) => {
    connecting.delete(key);
    const current = runs.get(key);
    if (!token || !current || current.status !== "generating" || current.initialStreamOpen) {
      return;
    }
    controllers.get(key)?.abort();
    stopReconnect(key);
    const controller = attachCodegenStream(token, current.runId as string, current.lastSeq, {
      onEvent: (kind, data) => {
        const active = runs.get(key);
        if (active) {
          active.reconnectAttempts = 0;
          active.backoffMs = 2000;
        }
        applyEvent(key, kind, data);
      },
      onError: ({ code, message }) => handleStreamError(key, code, message),
    });
    controllers.set(key, controller);
  });
}

export function resetCodeGenState() {
  resumeInFlight = null;
  for (const key of runs.keys()) {
    controllers.get(key)?.abort();
    stopReconnect(key);
  }
  runs.clear();
  controllers.clear();
  connecting.clear();
  onDoneCallbacks.clear();
  selectedKey = null;
  lastToken = null;
  clearPersisted();
  emit();
}

function resetRunState(key: string | null) {
  if (!key) return;
  controllers.get(key)?.abort();
  controllers.delete(key);
  stopReconnect(key);
  onDoneCallbacks.delete(key);
  runs.delete(key);
  if (selectedKey === key) {
    selectedKey = [...runs.keys()][0] ?? null;
  }
  persist();
  emit();
}

export function clearProjectCodeGenState(projectId: string) {
  for (const run of [...runs.values()]) {
    if (run.projectId === projectId && run.status !== "generating" && !run.widgetOpen) {
      resetRunState(run.key);
    }
  }
}

function selectRun(key: string) {
  if (!runs.has(key)) return;
  selectedKey = key;
  persist();
  emit();
}

function deselectRun() {
  if (selectedKey === null) return;
  selectedKey = null;
  persist();
  emit();
}

export function useCodeGen() {
  const { t } = useTranslation();
  const [snapshot, setSnapshot] = useState<CodeGenSnapshot>(() => getSnapshot());

  useEffect(() => {
    const listener: Listener = (next) => setSnapshot(next);
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  useEffect(() => {
    for (const run of runs.values()) {
      if (run.status === "generating" && run.runId) connect(run.key);
    }
  }, []);

  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState !== "visible") return;
      for (const run of runs.values()) {
        if (run.status === "generating") {
          connect(run.key);
        }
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
      mode?: "auto" | "generate" | "regenerate";
      token?: string | null;
      level?: string;
      retention?: string;
      syncGithub?: boolean;
      publishOnly?: boolean;
      durationSeconds?: number;
      onDone?: () => void;
    }) => {
      const codegenSettings = getLatestCodegenSettings();
      const maxConcurrentRuns = Math.max(1, codegenSettings.max_concurrent_runs_per_user ?? 2);
      if (activeRunCount() >= maxConcurrentRuns) {
        toast.error(i18n.t("codegen.maxConcurrentRuns", { max: maxConcurrentRuns }));
        return false;
      }
      const key = newKey();
      const effectiveSettings: CodegenSettings = {
        ...codegenSettings,
        retention: (opts.retention as CodegenSettings["retention"]) ?? codegenSettings.retention,
        sync_github: opts.syncGithub ?? codegenSettings.sync_github,
      };
      const initialSteps: CodeGenStep[] = buildExecutionStepsFromSettings(effectiveSettings).map(
        (step, index) => ({
          ...step,
          status: index === 0 ? "running" : "pending",
        }),
      );
      const baseState: CodeGenState = {
        ...INITIAL_STATE,
        isGenerating: Boolean(opts.token),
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
        status: opts.token ? "generating" : "error",
        widgetOpen: true,
        lastError: opts.token ? null : i18n.t("codegen.noSessionToGenerate"),
        lastErrorCode: opts.token ? null : "auth",
      };
      const run = createRun(key, baseState, Date.now());
      runs.set(key, run);
      selectedKey = key;
      if (!opts.token) {
        persist();
        emit();
        return false;
      }
      lastToken = opts.token;
      run.initialStreamOpen = true;
      onDoneCallbacks.set(key, opts.onDone ?? null);
      persist();
      emit();

      const controller = streamCodegenEvents(
        opts.token,
        opts.projectId,
        {
          spec_id: opts.specId ?? null,
          mode: opts.mode ?? "auto",
          level: opts.level,
          retention: opts.retention,
          sync_github: opts.syncGithub,
          publish_only: opts.publishOnly,
        },
        {
          onRun: (runId) => {
            const current = runs.get(key);
            if (!current) return;
            current.runId = runId;
            persist();
            emit();
          },
          onEvent: (kind, data) => {
            const current = runs.get(key);
            if (current) {
              current.reconnectAttempts = 0;
              current.backoffMs = 2000;
            }
            applyEvent(key, kind, data);
          },
          onError: ({ code, message }) => handleStreamError(key, code, message),
        },
      );
      controllers.set(key, controller);
      return true;
    },
    [],
  );

  const cancelGeneration = useCallback(async (key?: string) => {
    if (!window.confirm(i18n.t("codegen.cancelDeletesAll"))) return;
    const targetKey = key ?? selectedKey;
    const run = targetKey ? runs.get(targetKey) : null;
    if (!targetKey || !run) return;
    if (run.runId && run.projectId) {
      const token = await ensureToken();
      if (token) {
        try {
          await cancelCodeGen(token, run.projectId, run.runId, run.specId);
        } catch (err: unknown) {
          const status = (err as { status?: number })?.status;
          if (status && status !== 404) {
            toast.error(
              (err as Error)?.message ||
                i18n.t("codegen.cancelError", "No se pudo cancelar la generación"),
            );
            return;
          }
        }
      }
    }
    controllers.get(targetKey)?.abort();
    controllers.delete(targetKey);
    stopReconnect(targetKey);
    run.initialStreamOpen = false;
    updateRun(targetKey, (prev) => ({
      ...prev,
      isGenerating: false,
      status: "cancelled",
      widgetOpen: false,
      logs: [...prev.logs, `⚠ ${i18n.t("codegen.cancelledByUser")}`],
    }));
    if (run.projectId) {
      window.dispatchEvent(
        new CustomEvent("kosmo:refresh-generated", { detail: { projectId: run.projectId } }),
      );
    }
  }, []);

  const toggleWidget = useCallback(() => {
    if (!selectedKey) return;
    updateRun(selectedKey, (prev) => ({ ...prev, widgetOpen: !prev.widgetOpen }));
  }, []);

  const openWidget = useCallback(() => {
    if (!selectedKey) return;
    updateRun(selectedKey, { widgetOpen: true });
  }, []);

  const closeWidget = useCallback(() => {
    if (!selectedKey) return;
    updateRun(selectedKey, { widgetOpen: false });
  }, []);

  const toggleMinimize = useCallback(() => {
    if (!selectedKey) return;
    updateRun(selectedKey, (prev) => ({ ...prev, isMinimized: !prev.isMinimized }));
  }, []);

  const openDetailModal = useCallback(() => {
    if (!selectedKey) return;
    updateRun(selectedKey, { showDetailModal: true });
  }, []);

  const closeDetailModal = useCallback(() => {
    if (!selectedKey) return;
    updateRun(selectedKey, { showDetailModal: false });
  }, []);

  const resetState = useCallback(() => {
    resetRunState(selectedKey);
  }, []);

  const clearSelection = useCallback(() => {
    deselectRun();
  }, []);

  const localizedSteps = useMemo(
    () =>
      snapshot.state.steps.map((step) => {
        const template = EXECUTION_STEP_KEYS_BY_ID[step.id];
        if (!template) return step;
        return {
          ...step,
          label: t(template.labelKey),
          detail: t(template.detailKey),
        };
      }),
    [snapshot.state.steps, t],
  );

  const activeLocalizedStep = localizedSteps[snapshot.state.currentStepIndex];

  return {
    ...snapshot.state,
    steps: localizedSteps,
    activeStepTitle: activeLocalizedStep?.label ?? snapshot.state.activeStepTitle,
    runs: snapshot.runs,
    selectedKey: snapshot.selectedKey,
    activeCount: snapshot.activeCount,
    selectRun,
    clearSelection,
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

hydrate();
