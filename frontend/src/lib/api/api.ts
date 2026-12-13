/**
 * Typed API functions for the KOSMO FastAPI backend.
 *
 * JSON requests and SSE handshakes share the session-aware HTTP transport.
 */

import { apiClient, authenticatedFetch } from "./client";
import { API_URL, BACKEND_URL } from "./transport";
import { consumeGenerationStream } from "./generation-stream";
import { assistantProgressMessage } from "../assistant-progress";

// ─── Types (mirror backend Pydantic schemas) ──────────────────────────────

export type ProfileResponse = {
  id: string;
  email: string | null;
  display_name: string | null;
  avatar_url: string | null;
  role: string;
};

export type AuthSessionResponse = {
  access_token: string | null;
  refresh_token: string | null;
  token_type: string;
  expires_in: number | null;
  user: ProfileResponse;
};

export type ProjectResponse = {
  content_language: "es" | "en";
  id: string;
  owner_id: string;
  name: string;
  description: string;
  status: "active" | "paused" | "archived";
  tags: string[];
  cost: number;
  tokens: number;
  specs_count: number;
  metadata_locked?: boolean;
  created_at: string;
  updated_at: string;
};

export type ProjectListResponse = {
  items: ProjectResponse[];
};

export type ProjectCreateBody = {
  content_language?: "es" | "en";
  name: string;
  description?: string;
  tags?: string[];
};

export type ProjectUpdateBody = {
  content_language?: "es" | "en";
  name?: string;
  description?: string;
  status?: "active" | "paused" | "archived";
  tags?: string[];
};

// ─── Auth / Profile ───────────────────────────────────────────────────────

/** GET /auth/me – fetch the current user's profile */
export async function fetchMe(token: string): Promise<ProfileResponse> {
  return apiClient.get<ProfileResponse>("/auth/me", token);
}

/** PATCH /auth/me – update display_name */
export async function updateMe(token: string, display_name: string): Promise<ProfileResponse> {
  return apiClient.patch<ProfileResponse>("/auth/me", { display_name }, token);
}

// ─── Projects ─────────────────────────────────────────────────────────────

/** GET /projects – list all projects for the authenticated user */
export async function listProjects(token: string): Promise<ProjectResponse[]> {
  const res = await apiClient.get<ProjectListResponse>("/projects", token);
  return res.items;
}

/** POST /projects – create a new project */
export async function createProject(
  token: string,
  body: ProjectCreateBody,
): Promise<ProjectResponse> {
  return apiClient.post<ProjectResponse>("/projects", body, token);
}

/** GET /projects/:id – get a single project */
export async function getProject(token: string, projectId: string): Promise<ProjectResponse> {
  return apiClient.get<ProjectResponse>(`/projects/${projectId}`, token);
}

export type DocumentItem = {
  id?: string;
  project_id?: string;
  spec_id?: string | null;
  doc_key: string;
  content?: string;
  generated?: boolean;
};

/** GET /projects/:id/specs – get specs for a project */
export async function fetchSpecs(
  token: string,
  projectId: string,
): Promise<import("../types").SpecRef[]> {
  return apiClient.get<import("../types").SpecRef[]>(`/projects/${projectId}/specs`, token);
}

/** GET /projects/:id/documents – get all documents for a project */
export async function fetchDocuments(token: string, projectId: string): Promise<DocumentItem[]> {
  return apiClient.get<DocumentItem[]>(`/projects/${projectId}/documents`, token);
}

/** PATCH /projects/:id – update a project */
export async function updateProject(
  token: string,
  projectId: string,
  body: ProjectUpdateBody,
): Promise<ProjectResponse> {
  return apiClient.patch<ProjectResponse>(`/projects/${projectId}`, body, token);
}

/** DELETE /projects/:id – soft-delete a project */
export async function deleteProject(token: string, projectId: string): Promise<void> {
  await apiClient.delete(`/projects/${projectId}`, token);
}

// ─── Agents ─────────────────────────────────────────────────────────────────

export type AgentConfigResponse = {
  configs: Record<string, { provider: string; model: string; system_prompt: string }>;
  rubrics?: Record<string, string>;
};

export type Evaluation = {
  iteration: number;
  result: string;
  explanation: string;
  criteria: { name: string; passed: boolean; gap?: string }[];
};

/** GET /agents/configs – get agent configs with defaults */
export async function getAgentConfigs(token: string): Promise<AgentConfigResponse> {
  return apiClient.get<AgentConfigResponse>("/agents/configs", token);
}

/** PUT /agents/configs/{slot_key} – save agent config */
export async function saveAgentConfig(
  token: string,
  slotKey: string,
  body: { provider: string; model: string; system_prompt: string },
): Promise<{ slot_key: string; status: string }> {
  return apiClient.put(`/agents/configs/${slotKey}`, body, token);
}

/** SSE: generate discovery or specs with real-time evaluations */
export function streamDiscovery(
  token: string,
  projectId: string,
  provider: string,
  model: string,
  docKey: string,
  onEvaluation: (data: Evaluation) => void,
  onComplete: (data: Record<string, unknown>) => void | Promise<void>,
  onError: (error: string | Error | Record<string, unknown>) => void,
  specId?: string | null,
  onStatus?: (status: string) => void,
): AbortController {
  const controller = new AbortController();
  const url = `${BACKEND_URL}/api/v1/agents/projects/${projectId}/generate/stream`;

  let reportedError = false;
  const reportError = (error: string | Error | Record<string, unknown>) => {
    if (!reportedError && !controller.signal.aborted) {
      reportedError = true;
      onError(error);
    }
  };
  // A broken proxy must not leave the dialog spinning indefinitely.
  const timer =
    docKey === "design"
      ? setTimeout(() => {
          reportError(
            "La generación de diseño superó el tiempo de espera. Se conserva el diseño anterior. Vuelve a intentar o cambia de modelo.",
          );
          controller.abort();
        }, 210_000)
      : undefined;
  controller.signal.addEventListener("abort", () => clearTimeout(timer), { once: true });

  async function startStream(authToken: string) {
    try {
      const response = await authenticatedFetch(url, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${authToken}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ provider, model, doc_key: docKey, spec_id: specId }),
        signal: controller.signal,
      });

      if (response.status === 401) {
        reportError(
          "La sesión ha expirado o el token es inválido. Por favor vuelve a iniciar sesión.",
        );
        return;
      }

      if (!response.ok) {
        const text = await response.text();
        let detail = text;
        try {
          detail = JSON.parse(text).detail;
        } catch {}
        reportError(detail);
        return;
      }

      const reader = response.body?.getReader();
      if (!reader) {
        reportError("No response body");
        return;
      }

      await consumeGenerationStream(
        reader,
        {
          evaluation: (data) => onEvaluation(data as Evaluation),
          status: onStatus,
          complete: onComplete,
          error: reportError,
        },
        controller.signal,
      );
    } catch (err: unknown) {
      if ((err as Error)?.name !== "AbortError") {
        reportError((err as Error)?.message || "Connection failed");
      }
    } finally {
      clearTimeout(timer);
    }
  }

  startStream(token);
  return controller;
}

export function streamChatMessage(
  token: string,
  projectId: string,
  docKey: string,
  message: string,
  currentContent: string,
  specId: string | null | undefined,
  onChunk: (chunk: string) => void,
  onComplete: (data: Record<string, unknown>) => void,
  onError: (error: string | Error) => void,
  onLog?: (log: string) => void,
  onRawChunk?: (rawText: string) => void,
  provider?: string,
  model?: string,
): AbortController {
  const controller = new AbortController();
  const url = `${BACKEND_URL}/api/v1/agents/projects/${projectId}/chat/stream`;

  async function startStream(authToken: string) {
    try {
      const response = await authenticatedFetch(url, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${authToken}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          provider,
          model,
          doc_key: docKey,
          message,
          current_content: currentContent,
          spec_id: specId || null,
        }),
        signal: controller.signal,
      });

      if (response.status === 401) {
        onError("La sesión ha expirado o el token es inválido.");
        return;
      }

      if (!response.ok) {
        const text = await response.text();
        let detail = text;
        try {
          detail = JSON.parse(text).detail;
        } catch {}
        onError(detail);
        return;
      }

      const reader = response.body?.getReader();
      if (!reader) {
        onError("No response body");
        return;
      }

      try {
        const decoder = new TextDecoder();
        let buffer = "";
        let eventType = "";
        let terminalEvent = false;

        const processLine = (line: string): "stop" | void => {
          const trimmed = line.trim();
          if (!trimmed) {
            eventType = "";
            return;
          }
          if (line.startsWith("event: ")) {
            eventType = line.slice(7).trim();
          } else if (line.startsWith("data: ")) {
            const data = line.slice(6);
            if (eventType === "raw_chunk") {
              if (onRawChunk) {
                try {
                  const parsed = JSON.parse(data);
                  const rawDelta = parsed.text || (typeof parsed === "string" ? parsed : "");
                  if (rawDelta) onRawChunk(rawDelta);
                } catch {
                  if (data) onRawChunk(data);
                }
              }
            } else if (eventType === "chunk" || eventType === "reply_chunk") {
              try {
                const parsed = JSON.parse(data);
                const textDelta =
                  parsed.text || parsed.chunk || (typeof parsed === "string" ? parsed : "");
                if (textDelta) onChunk(textDelta);
              } catch {
                onChunk(data);
              }
            } else if (eventType === "log" || eventType === "status") {
              if (onLog) {
                try {
                  const parsed = JSON.parse(data);
                  const logText = assistantProgressMessage(parsed);
                  if (logText) onLog(logText);
                } catch {
                  if (data) onLog(data);
                }
              }
            } else if (eventType === "complete" || eventType === "final_response") {
              terminalEvent = true;
              try {
                const parsed = JSON.parse(data);
                onComplete(parsed);
              } catch (parseErr) {
                console.error("[streamChatMessage] Error parsing complete payload:", parseErr);
                onError("Error al procesar la respuesta completa del chat.");
              }
              return "stop";
            } else if (eventType === "error") {
              terminalEvent = true;
              try {
                const parsed = JSON.parse(data);
                onError(parsed.error || parsed.message || "Error en el chat");
              } catch {
                onError("Error en el chat");
              }
              return "stop";
            }
          }
        };

        while (true) {
          const { done, value } = await reader.read();
          if (done) {
            const tail = buffer + decoder.decode();
            if (tail) {
              for (const line of tail.split("\n")) {
                if (processLine(line) === "stop") return;
              }
            }
            break;
          }
          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (processLine(line) === "stop") return;
          }
        }
        if (!terminalEvent) {
          onError("La conexión terminó sin una respuesta completa.");
        }
      } finally {
        await reader.cancel().catch(() => {});
        reader.releaseLock();
      }
    } catch (err: unknown) {
      if ((err as Error)?.name !== "AbortError") {
        onError((err as Error)?.message || "Error de conexión en el asistente");
      }
    }
  }

  startStream(token);
  return controller;
}

// ─── Quality Gates API ────────────────────────────────────────────────────────

import type {
  ChecklistItem,
  ChecklistResponse,
  ClarifySessionResponse,
  AnalysisReportResponse,
  FindingStatus,
} from "@/lib/types";

export async function generateChecklist(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
  focus: string = "general",
): Promise<ChecklistResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/checklist/generate`;
  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      doc_key: docKey,
      spec_id: specId || null,
      focus,
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al generar checklist de calidad");
  }
  return res.json();
}

export async function getLatestChecklist(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
): Promise<ChecklistResponse | null> {
  let url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/checklist?doc_key=${docKey}`;
  if (specId) url += `&spec_id=${specId}`;

  const res = await authenticatedFetch(url, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) return null;
  return res.json();
}

export async function updateChecklistItems(
  token: string,
  checklistId: string,
  items: ChecklistItem[],
): Promise<ChecklistResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/checklist/${checklistId}`;
  const res = await authenticatedFetch(url, {
    method: "PATCH",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ items }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al actualizar items del checklist");
  }
  return res.json();
}

export async function applyChecklistRemediations(
  token: string,
  projectId: string,
  checklistId: string,
  docKey: string,
  specId?: string | null,
  failedItemIds?: string[],
): Promise<ChecklistResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/checklist/remediate`;
  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      checklist_id: checklistId,
      doc_key: docKey,
      spec_id: specId || null,
      failed_item_ids: failedItemIds || [],
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al aplicar remediaciones del checklist");
  }
  return res.json();
}

export async function clarifyTurn(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
  answer?: string | null,
  skip?: boolean,
  finishEarly?: boolean,
): Promise<ClarifySessionResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/clarify`;
  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      doc_key: docKey,
      spec_id: specId || null,
      answer: answer || null,
      skip: Boolean(skip),
      finish_early: Boolean(finishEarly),
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error en sesión de aclaración");
  }
  return res.json();
}

export async function resetClarifySession(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
): Promise<void> {
  let url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/clarify/reset?doc_key=${docKey}`;
  if (specId) url += `&spec_id=${specId}`;

  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error reiniciando la sesión de aclaración");
  }
}

export async function applyClarifyBatch(
  token: string,
  projectId: string,
  sessionId: string,
  docKey: string,
  specId?: string | null,
  questionIds?: string[],
  answers?: Record<string, string>,
): Promise<ClarifySessionResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/clarify/apply`;
  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      session_id: sessionId,
      doc_key: docKey,
      spec_id: specId || null,
      question_ids: questionIds || [],
      answers: answers || {},
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al aplicar cambios de aclaración");
  }
  return res.json();
}

export async function runAnalyze(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
): Promise<AnalysisReportResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/analyze`;
  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      doc_key: docKey,
      spec_id: specId || null,
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al ejecutar análisis de consistencia");
  }
  return res.json();
}

export async function getLatestAnalyzeReport(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
): Promise<AnalysisReportResponse | null> {
  let url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/analyze?doc_key=${docKey}`;
  if (specId) url += `&spec_id=${specId}`;

  const res = await authenticatedFetch(url, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) return null;
  return res.json();
}

export async function updateFindingStatus(
  token: string,
  findingId: string,
  status: FindingStatus,
): Promise<void> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/analyze/findings/${findingId}`;
  const res = await authenticatedFetch(url, {
    method: "PATCH",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ status }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al actualizar estado del hallazgo");
  }
}

export async function applyAnalyzeRemediations(
  token: string,
  projectId: string,
  reportId: string,
  docKey: string,
  specId?: string | null,
  acceptedFindingIds?: string[],
  remediations?: Record<string, string>,
): Promise<AnalysisReportResponse> {
  const url = `${BACKEND_URL}/api/v1/quality-gates/projects/${projectId}/analyze/apply`;
  const res = await authenticatedFetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      report_id: reportId,
      doc_key: docKey,
      spec_id: specId || null,
      accepted_finding_ids: acceptedFindingIds || [],
      remediations: remediations || {},
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || "Error al aplicar remediaciones de análisis");
  }
  return res.json();
}

// ─── GitHub ───────────────────────────────────────────────────────────────

export type GitRepoInfo = {
  id: number;
  name: string;
  full_name: string;
  private: boolean;
  html_url: string;
  updated_at?: string | null;
};

export type GithubStatus = {
  connected: boolean;
  username?: string | null;
  avatar_url?: string | null;
  error?: string | null;
};

export type ProjectGithubConfig = {
  repo_name: string | null;
  branch: string;
  linked: boolean;
};

export type GitPushPayload = {
  repo_name: string;
  branch: string;
  message: string;
  files: { path: string; content: string }[];
  deleted_paths?: string[];
};

export type GitPulledFile = { path: string; content: string; sha: string };

/** GET /github/status – check GitHub connection */
export async function getGithubStatus(token: string): Promise<GithubStatus> {
  return apiClient.get<GithubStatus>("/github/status", token);
}

export type GithubDeviceAuthorization = {
  authorization_id: string;
  user_code: string;
  verification_uri: string;
  expires_in: number;
  interval: number;
};

export type GithubDevicePoll = {
  status: "pending" | "authorized" | "denied" | "expired";
  interval: number;
};

export function startGithubDeviceFlow(token: string): Promise<GithubDeviceAuthorization> {
  return apiClient.post("/github/oauth/device/start", {}, token);
}

export function pollGithubDeviceFlow(
  token: string,
  authorizationId: string,
): Promise<GithubDevicePoll> {
  return apiClient.post("/github/oauth/device/poll", { authorization_id: authorizationId }, token);
}

export function cancelGithubDeviceFlow(token: string, authorizationId: string): Promise<void> {
  return apiClient.post(
    "/github/oauth/device/cancel",
    { authorization_id: authorizationId },
    token,
  );
}

/** DELETE /github/disconnect – disconnect GitHub account */
export async function disconnectGithub(token: string): Promise<{ status: string }> {
  return apiClient.delete<{ status: string }>("/github/disconnect", token);
}

/** GET /github/repos – list user repositories (paginated server-side) */
export async function listGithubRepos(token: string): Promise<GitRepoInfo[]> {
  return apiClient.get<GitRepoInfo[]>("/github/repos", token);
}

/** POST /github/repos – create a public repository */
export async function createGithubRepo(
  token: string,
  body: { name: string; description?: string },
): Promise<GitRepoInfo> {
  return apiClient.post<GitRepoInfo>("/github/repos", body, token);
}

/** POST /github/push – push files (and deletes) to the linked repo */
export async function pushToGithub(
  token: string,
  payload: GitPushPayload,
): Promise<{ success: boolean; commit_sha: string; commit_url: string }> {
  return apiClient.post("/github/push", payload, token);
}

/** POST /github/pull – pull every blob under specs/ from the repo */
export async function pullFromGithub(
  token: string,
  repoName: string,
  branch: string,
): Promise<GitPulledFile[]> {
  return apiClient.post<GitPulledFile[]>("/github/pull", { repo_name: repoName, branch }, token);
}

export type ProjectSpecsPushResponse = {
  success: boolean;
  commit_sha: string;
  commit_url: string;
  files_count: number;
};

export type UpdatedSpecificationDocument = {
  document_key: string;
  specification_id: string | null;
};

export type ProjectSpecsPullResponse = {
  downloaded_files_count: number;
  updated_documents: UpdatedSpecificationDocument[];
};

/** GET /github/projects/:id/specs/files – canonical specs/ file list built by backend */
export async function fetchProjectSpecsFilesForGithub(
  token: string,
  projectId: string,
): Promise<{ path: string; content: string }[]> {
  return apiClient.get<{ path: string; content: string }[]>(
    `/github/projects/${projectId}/specs/files`,
    token,
  );
}

/** POST /github/projects/:id/specs/push – push canonical project specs/ to linked GitHub repo */
export async function pushProjectSpecsToGithub(
  token: string,
  projectId: string,
  payload: { message: string; selected_paths?: string[] },
): Promise<ProjectSpecsPushResponse> {
  return apiClient.post<ProjectSpecsPushResponse>(
    `/github/projects/${projectId}/specs/push`,
    payload,
    token,
  );
}

/** POST /github/projects/:id/specs/pull – pull canonical specs/ from linked repo into project DB */
export async function pullProjectSpecsFromGithub(
  token: string,
  projectId: string,
): Promise<ProjectSpecsPullResponse> {
  return apiClient.post<ProjectSpecsPullResponse>(
    `/github/projects/${projectId}/specs/pull`,
    {},
    token,
  );
}

/** GET /github/commits – recent commits of a repo */
export async function listGithubCommits(
  token: string,
  repoName: string,
  branch: string,
): Promise<
  {
    sha: string;
    message: string;
    author: string;
    date: string;
    avatar_url: string | null;
    html_url: string;
  }[]
> {
  return apiClient.get(
    `/github/commits?repo_name=${encodeURIComponent(repoName)}&branch=${encodeURIComponent(branch)}`,
    token,
  );
}

/** GET /projects/:id/github-config – linked repo for a project */
export async function getProjectGithub(
  token: string,
  projectId: string,
): Promise<ProjectGithubConfig> {
  return apiClient.get<ProjectGithubConfig>(`/projects/${projectId}/github-config`, token);
}

/** PUT /projects/:id/github-config – link/unlink repo or change branch */
export async function saveProjectGithub(
  token: string,
  projectId: string,
  body: { repo_name?: string | null; branch?: string },
): Promise<ProjectGithubConfig> {
  return apiClient.put<ProjectGithubConfig>(`/projects/${projectId}/github-config`, body, token);
}

// ─── Provider catalog (single source of truth, served by the backend) ─────

export type ModelDetails = {
  tier?: "basic" | "balanced" | "advanced";
  is_reasoning?: boolean;
  display_name?: string;
  opencode_supported?: boolean;
  code_limited?: boolean;
  input_price?: number;
  output_price?: number;
  cached_input_price?: number;
  cache_write_price?: number;
  reasoning_price?: number;
  pricing_source?: string;
  verified_at?: string;
  source_url?: string;
  alias_for?: string;
  off_peak_input_price?: number;
  off_peak_output_price?: number;
  long_context_threshold?: number;
  long_input_price?: number;
  long_output_price?: number;
};

export type ProviderCatalogEntry = {
  label: string;
  models: string[];
  opencode_models?: string[];
  key_url: string;
  billing_url?: string;
  key_prefix: string;
  is_llm?: boolean;
  default_model?: string;
  small_model?: string;
  opencode_default_model?: string;
  model_details?: Record<string, ModelDetails>;
};

export type ProviderCatalog = Record<string, ProviderCatalogEntry>;

/** GET /providers/catalog – public provider/model catalog */
export async function fetchProviderCatalog(): Promise<ProviderCatalog> {
  return apiClient.get<ProviderCatalog>("/providers/catalog");
}

export type SddQualityGatesSupport = {
  clarify: boolean;
  analyze: boolean;
  checklist: boolean;
};

export type SddPhaseDefinition = {
  phase_id: string;
  document_key: string;
  scope: "project_global" | "per_specification";
  order: number;
  visibility: "user_facing" | "headless_codegen" | "internal_legacy";
  depends_on_phase_ids: string[];
  supported_quality_gates: SddQualityGatesSupport;
  supports_chat: boolean;
  supports_ai_generation: boolean;
  supports_translation: boolean;
  short_indicator: string;
};

export type AgentSlotDefinition = {
  slot_key: string;
  phase_id: string;
  slot_role: "creator" | "reviewer" | "assistant" | "translator" | "code_generator";
  visibility: "user_facing" | "headless_codegen" | "internal_legacy";
  required_for_workspace_readiness: boolean;
  uses_opencode_catalog: boolean;
};

export type SddWorkflowCatalog = {
  phases: SddPhaseDefinition[];
  agent_slots: AgentSlotDefinition[];
  translatable_document_keys: string[];
};

/** GET /agents/sdd-workflow – public SDD workflow & agent slots catalog */
export async function fetchSddWorkflowCatalog(): Promise<SddWorkflowCatalog> {
  return apiClient.get<SddWorkflowCatalog>("/agents/sdd-workflow");
}

// ─── Codegen (SSE) ────────────────────────────────────────────────────────

export type TechnologyStackDescriptor = {
  stack_id: string;
  display_name: string;
  frontend_runtime: string;
  backend_runtime: string;
  database_engine: "sqlite" | "postgres";
  database_runtime: string;
};

export type CodegenExecutionPhaseDescriptor = {
  phase_id: string;
  order: number;
  requires_github_sync?: boolean;
};

export type CodegenSettings = {
  retention: "keep" | "delete";
  sync_github: boolean;
  level: "static-pure" | "static-lint" | "full";
  stack: string;
  strict_spec_order: boolean;
  lock_mode?: "blocking" | "read-only" | "free";
  database_engine?: "sqlite" | "postgres";
  technology_stack?: TechnologyStackDescriptor;
  max_concurrent_runs_per_user?: number;
  execution_phases?: CodegenExecutionPhaseDescriptor[];
  default_steering_markdown?: string;
};

/** GET /codegen/settings – política de generación del sistema (público, sin secretos). */
export async function fetchCodegenSettings(): Promise<CodegenSettings> {
  return apiClient.get<CodegenSettings>("/codegen/settings");
}

// ─── Deployments (Render) ──────────────────────────────────────────────

export type DeploymentStatus = {
  provider: string;
  status: "created" | "awaiting_blueprint" | "deploying" | "live" | "failed";
  urls?: Record<string, string>;
  slug?: string | null;
  updated_at?: string | null;
  dashboard_url?: string | null;
  commit_sha?: string | null;
  error?: string | null;
  warning?: string | null;
};

export type DeploymentStateResponse = {
  project_id: string;
  deployment: DeploymentStatus | null;
  deploy_url?: string | null;
  expected_urls?: Record<string, string>;
  render_connected?: boolean;
};

/** GET /projects/:id/deployment – estado + enlace 1-Click + URLs esperadas. */
export async function getProjectDeployment(
  token: string,
  projectId: string,
): Promise<DeploymentStateResponse> {
  return apiClient.get<DeploymentStateResponse>(`/projects/${projectId}/deployment`, token);
}

/** PUT /projects/:id/deployment – confirma el despliegue manual (estado + URLs). */
export async function confirmProjectDeployment(
  token: string,
  projectId: string,
  body: { status: "created" | "awaiting_blueprint" | "live"; urls?: Record<string, string> },
): Promise<{ project_id: string; deployment: DeploymentStatus; deploy_url?: string | null }> {
  return apiClient.put(`/projects/${projectId}/deployment`, body, token);
}

export async function startRenderDeployment(
  token: string,
  projectId: string,
): Promise<{ project_id: string; deployment: DeploymentStatus }> {
  return apiClient.post(`/projects/${projectId}/deployment/render`, {}, token);
}

export type CodegenDonePayload = {
  status: string;
  files_count?: number;
  commit_sha?: string | null;
  repo_url?: string | null;
  summary?: string;
  duration_minutes?: number;
};

export type CodegenErrorPayload = { code: string; message: string };

export type CodegenStreamHandlers = {
  onRun?: (runId: string) => void;
  onEvent?: (kind: string, data: Record<string, unknown>) => void;
  onError?: (p: CodegenErrorPayload) => void;
};

export type CodegenRunStatus = {
  run_id: string;
  active: boolean;
  status: string;
  project_id: string;
  project_name?: string | null;
  spec_id?: string | null;
  spec_name?: string | null;
  started_at: string;
  files_count?: number | null;
  commit_sha?: string | null;
  repo_url?: string | null;
  duration_minutes?: number | null;
  error?: string | null;
  warnings?: string[] | null;
};

/** Parser de frames SSE compartido entre el stream inicial y el re-attach. */
async function consumeSseFrames(
  response: Response,
  handlers: CodegenStreamHandlers,
  withRunFrame: boolean,
) {
  const reader = response.body?.getReader();
  if (!reader) {
    handlers.onError?.({ code: "http", message: "No response body" });
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";
  let eventType = "";
  let sawTerminal = false;

  const processLines = (lines: string[]) => {
    for (const rawLine of lines) {
      const line = rawLine.replace(/\r$/, "");
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith(":")) {
        eventType = "";
        continue;
      }
      if (line.startsWith("event:")) {
        eventType = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        const data = line.slice(5).trimStart();
        try {
          const parsed = JSON.parse(data) as Record<string, unknown>;
          if (withRunFrame && eventType === "run") {
            handlers.onRun?.(String(parsed.run_id ?? ""));
            continue;
          }
          if (eventType) {
            if (eventType === "done" || eventType === "error") {
              sawTerminal = true;
            }
            handlers.onEvent?.(eventType, parsed);
          }
        } catch {
          /* frame inválido */
        }
      }
    }
  };

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        buffer += decoder.decode(undefined, { stream: false });
        if (buffer) {
          processLines(buffer.split("\n"));
          buffer = "";
        }
        break;
      }
      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      processLines(lines);
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }

  // Cierre sin frame terminal (done/error): el backend pudo reiniciarse o la
  // conexión cayó — el caller decide si reintentar o consultar el estado.
  if (!sawTerminal) {
    handlers.onError?.({ code: "stream_closed", message: "Conexión cerrada por el servidor" });
  }
}

export function formatApiErrorDetail(raw: unknown): string {
  if (!raw) return "Error en la petición";
  if (typeof raw === "string") return raw;
  if (Array.isArray(raw)) {
    return raw
      .map((item) => {
        if (typeof item === "object" && item !== null) {
          const e = item as Record<string, unknown>;
          const loc = Array.isArray(e.loc) ? e.loc.filter((l) => l !== "body").join(".") : "";
          const msg = typeof e.msg === "string" ? e.msg : JSON.stringify(e);
          return loc ? `${loc}: ${msg}` : msg;
        }
        return String(item);
      })
      .join("; ");
  }
  if (typeof raw === "object" && raw !== null) {
    const d = raw as Record<string, unknown>;
    if (typeof d.message === "string" && d.message) return d.message;
    if (typeof d.detail === "string" && d.detail) return d.detail;
    if (typeof d.error === "string" && d.error) return d.error;
    try {
      return JSON.stringify(d);
    } catch {
      return "Error en formato de respuesta";
    }
  }
  return String(raw);
}

/** POST /codegen/projects/:id/generate/stream — feed SSE inicial (frame run + eventos con seq). */
export function streamCodegenEvents(
  token: string,
  projectId: string,
  body: {
    spec_id?: string | null;
    level?: string;
    retention?: string;
    sync_github?: boolean;
    publish_only?: boolean;
  },
  handlers: CodegenStreamHandlers,
): AbortController {
  const controller = new AbortController();
  const url = `${BACKEND_URL}/api/v1/codegen/projects/${projectId}/generate/stream`;

  async function startStream(authToken: string) {
    try {
      const response = await authenticatedFetch(url, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${authToken}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });

      if (response.status === 401) {
        handlers.onError?.({
          code: "auth",
          message: "La sesión ha expirado. Vuelve a iniciar sesión.",
        });
        return;
      }

      if (!response.ok) {
        const text = await response.text();
        let detail: unknown = text;
        try {
          const parsed = JSON.parse(text);
          detail = parsed.detail ?? parsed.message ?? parsed.error ?? text;
        } catch {}
        const headerCode = response.headers.get("X-Kosmo-Error-Code")?.trim();
        handlers.onError?.({ code: headerCode || "http", message: formatApiErrorDetail(detail) });
        return;
      }

      await consumeSseFrames(response, handlers, true);
    } catch (err: unknown) {
      if ((err as Error)?.name !== "AbortError") {
        handlers.onError?.({
          code: "network",
          message: (err as Error)?.message || "Connection failed",
        });
      }
    }
  }

  startStream(token);
  return controller;
}

/** GET /codegen/runs/:id/stream?after= — re-attach estándar (replay + vivo). */
export function attachCodegenStream(
  token: string,
  runId: string,
  after: number,
  handlers: CodegenStreamHandlers,
): AbortController {
  const controller = new AbortController();
  const url = `${BACKEND_URL}/api/v1/codegen/runs/${runId}/stream?after=${after}`;

  async function startStream(authToken: string) {
    try {
      const response = await authenticatedFetch(url, {
        headers: { Authorization: `Bearer ${authToken}` },
        signal: controller.signal,
      });

      if (response.status === 401) {
        handlers.onError?.({ code: "auth", message: "Sesión expirada." });
        return;
      }

      if (response.status === 404) {
        handlers.onError?.({
          code: "run_not_found",
          message: "La generación ya no existe en el servidor.",
        });
        return;
      }

      if (!response.ok) {
        handlers.onError?.({ code: "http", message: `Error ${response.status}` });
        return;
      }

      await consumeSseFrames(response, handlers, false);
    } catch (err: unknown) {
      if ((err as Error)?.name !== "AbortError") {
        handlers.onError?.({
          code: "network",
          message: (err as Error)?.message || "Connection failed",
        });
      }
    }
  }

  startStream(token);
  return controller;
}

/** GET /codegen/runs/:id — estado/final del run (gracia post-fin). */
export async function getCodegenRun(token: string, runId: string): Promise<CodegenRunStatus> {
  return apiClient.get<CodegenRunStatus>(`/codegen/runs/${runId}`, token);
}

/** GET /codegen/runs?project_id= — runs del proyecto (reanudación server-side tras reload). */
export async function listCodegenRuns(
  token: string,
  projectId?: string,
): Promise<CodegenRunStatus[]> {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return apiClient.get<CodegenRunStatus[]>(`/codegen/runs${query}`, token);
}

/** POST /codegen/projects/:id/cancel — cancela un run en curso */
export async function cancelCodeGen(
  token: string,
  projectId: string,
  runId: string,
  specId?: string | null,
): Promise<void> {
  await apiClient.post(
    `/codegen/projects/${projectId}/cancel`,
    { run_id: runId, spec_id: specId ?? null },
    token,
  );
}

/** POST /codegen/projects/:id/reset — reinicia el estado de generación y workspace */
export async function resetCodegen(
  token: string,
  projectId: string,
  specId?: string | null,
  fromPhase?: string | null,
): Promise<{ status: string; message: string }> {
  return apiClient.post<{ status: string; message: string }>(
    `/codegen/projects/${projectId}/reset`,
    { spec_id: specId ?? null, from_phase: fromPhase ?? null },
    token,
  );
}

/** GET /projects/:id/documents/:docKey — recupera contenido crudo del documento en BD. */
export async function getProjectDocumentContent(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
  signal?: AbortSignal,
): Promise<{ content?: string; generated?: boolean } | null> {
  const query = specId ? `?spec_id=${encodeURIComponent(specId)}` : "";
  const response = await authenticatedFetch(
    `${API_URL}/projects/${projectId}/documents/${encodeURIComponent(docKey)}${query}`,
    {
      headers: { Authorization: `Bearer ${token}` },
      signal,
    },
  );
  if (!response.ok) return null;
  return (await response.json()) as { content?: string; generated?: boolean };
}

export type AgentChatHistoryItem = {
  id: string;
  role: string;
  agent_name?: string;
  message_text: string;
  proposal_json?: Record<string, unknown>;
};

/** GET /agents/projects/:id/chat-history — recupera historial persistido del chat de una fase. */
export async function fetchAgentChatHistory(
  token: string,
  projectId: string,
  docKey: string,
  specId?: string | null,
  signal?: AbortSignal,
): Promise<AgentChatHistoryItem[]> {
  const query = new URLSearchParams({ doc_key: docKey });
  if (specId) query.set("spec_id", specId);
  const response = await authenticatedFetch(
    `${API_URL}/agents/projects/${projectId}/chat-history?${query.toString()}`,
    {
      headers: { Authorization: `Bearer ${token}` },
      signal,
    },
  );
  if (!response.ok) return [];
  const data = await response.json();
  return Array.isArray(data) ? (data as AgentChatHistoryItem[]) : [];
}

/** PATCH /agents/chat-messages/:id/status — actualiza estado de una propuesta persistida. */
export async function updateAgentChatMessageStatus(
  token: string,
  messageId: string,
  status: "applied" | "discarded",
): Promise<void> {
  await apiClient.patch(`/agents/chat-messages/${messageId}/status`, { status }, token);
}
