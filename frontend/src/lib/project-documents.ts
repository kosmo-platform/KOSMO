import { apiClient } from "./api/client";
import { fetchSpecs } from "./api/api";

export interface BatchDocumentItem {
  doc_key: string;
  spec_id?: string | null;
  content: string;
}

function normalizeDocKey(docKey: string): string {
  return docKey === "discovery" ? "brief" : docKey;
}

/** Specs documents and their relational list are saved in one backend transaction. */
export async function persistProjectDocument(
  token: string,
  projectId: string,
  docKey: string,
  content: string,
  specId?: string | null,
) {
  const normalized = normalizeDocKey(docKey);
  await apiClient.put(
    `/projects/${projectId}/documents/${normalized}`,
    { content, spec_id: specId || null },
    token,
  );
  if (normalized === "specs" && !specId) {
    const specs = await fetchSpecs(token, projectId);
    window.dispatchEvent(new CustomEvent("kosmo:specs_updated", { detail: { projectId, specs } }));
  }
}

/** Persiste en una única transacción PostgreSQL la propuesta principal y sus impactos downstream. */
export async function applyProposalDocumentsBatch(
  token: string,
  projectId: string,
  items: BatchDocumentItem[],
  messageId?: string | null,
): Promise<{ applied_count: number; specs_updated: boolean }> {
  const res = await apiClient.post<{
    status: string;
    applied_count: number;
    specs_updated: boolean;
  }>(
    `/projects/${projectId}/documents/apply-batch`,
    {
      items: items.map((item) => ({
        doc_key: normalizeDocKey(item.doc_key),
        spec_id: item.spec_id || null,
        content: item.content,
      })),
      message_id: messageId && !messageId.startsWith("prop_") ? messageId : null,
    },
    token,
  );
  if (res.specs_updated) {
    const specs = await fetchSpecs(token, projectId);
    window.dispatchEvent(new CustomEvent("kosmo:specs_updated", { detail: { projectId, specs } }));
  }
  return { applied_count: res.applied_count, specs_updated: res.specs_updated };
}
