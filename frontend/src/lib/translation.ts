import { authenticatedFetch, apiClient } from "./api/client";
import { BACKEND_URL } from "./api/transport";
import { consumeGenerationStream } from "./api/generation-stream";
import { getLatestSddWorkflowCatalog } from "@/hooks/use-sdd-workflow-catalog";
import { mdToHtml } from "./markdown";
import { docKey } from "./storage";
import type { DocKey } from "./types";
import type { DocumentItem } from "./api/api";

export type Language = "es" | "en";
export type ProjectTranslationRequest = {
  projectId: string;
  targetLanguage?: Language;
  intent?: "project-language";
};
export type TranslationItem = { id: string; label: string; doc_key: string };
export type TranslationErrorDetails = {
  reference?: string;
  document_id?: string;
  model?: string;
};
export class TranslationStreamError extends Error {
  details: TranslationErrorDetails;
  constructor(payload: Record<string, unknown>) {
    super(typeof payload.code === "string" ? payload.code : "translation_failed");
    this.name = "TranslationStreamError";
    const read = (key: string) => {
      const value = payload[key];
      return typeof value === "string" && /^[a-zA-Z0-9_.:/-]{1,128}$/.test(value)
        ? value
        : undefined;
    };
    this.details = {
      reference: read("reference"),
      document_id: read("document_id"),
      model: read("model"),
    };
  }
}
export type TranslationPreview = {
  items: TranslationItem[];
  version: string;
  source_language: Language;
  target_language: Language;
  configured: boolean;
  needs_translation: boolean;
};
export const translationPreview = (token: string, projectId: string, language: Language) =>
  apiClient.get<TranslationPreview>(
    `/projects/${projectId}/translation/preview?target_language=${language}`,
    token,
  );

export async function streamTranslation(
  token: string,
  projectId: string,
  preview: TranslationPreview,
  signal: AbortSignal,
  onEvent: (data: Record<string, unknown>) => void,
) {
  const response = await authenticatedFetch(
    `${BACKEND_URL}/api/v1/projects/${projectId}/translation/stream`,
    {
      method: "POST",
      signal,
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ target_language: preview.target_language, version: preview.version }),
    },
  );
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || "translation_failed");
  }
  if (!response.body) throw new Error("translation_stream_closed");
  let finished = false;
  await consumeGenerationStream(
    response.body.getReader(),
    {
      evaluation: () => {},
      progress: onEvent,
      complete: () => {
        finished = true;
        onEvent({ type: "complete" });
      },
      error: (error) => {
        throw typeof error === "string" ? new Error(error) : new TranslationStreamError(error);
      },
    },
    signal,
  );
  if (!finished && !signal.aborted) throw new Error("translation_stream_closed");
}

/** One prompt per project visit, not per phase. New explicit locale changes are new prompts. */
export class TranslationVisitGate {
  private project: string | null = null;
  private language = "";
  private serial = 0;
  private state: "new" | "pending" | "done" = "new";
  claim(project: string | null, language: string): number | null {
    if (this.project !== project || this.language !== language) {
      this.project = project;
      this.language = language;
      this.serial++;
      this.state = "new";
    }
    if (!project || this.state !== "new") return null;
    this.state = "pending";
    return this.serial;
  }
  finish(ticket: number) {
    if (ticket === this.serial) this.state = "done";
  }
  cancel(ticket: number) {
    if (ticket === this.serial && this.state === "pending") this.state = "new";
  }
}

export function publishTranslatedDocuments(projectId: string, documents: DocumentItem[]) {
  // Clear pending proposals and all prose caches. Code and design caches stay intact.
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith(`kosmo.proposal.${projectId}.`)) localStorage.removeItem(key);
  }
  const translatableKeys = new Set(getLatestSddWorkflowCatalog().translatable_document_keys);
  for (const item of documents) {
    if (!translatableKeys.has(item.doc_key) || !item.content) continue;
    const key = `kosmo.phase.${projectId}.${docKey(item.spec_id ?? null, item.doc_key as DocKey)}`;
    const value = mdToHtml(item.content);
    localStorage.setItem(key, value);
    window.dispatchEvent(new CustomEvent("kosmo:local", { detail: { key, value } }));
  }
}
