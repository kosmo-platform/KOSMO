import { apiClient } from "./api/client";
import { fetchSpecs } from "./api/api";

/** Specs documents and their relational list are saved in one backend transaction. */
export async function persistProjectDocument(
  token: string,
  projectId: string,
  docKey: string,
  content: string,
  specId?: string | null,
) {
  await apiClient.put(
    `/projects/${projectId}/documents/${docKey === "discovery" ? "brief" : docKey}`,
    { content, spec_id: specId || null },
    token,
  );
  if (docKey === "specs" && !specId) {
    const specs = await fetchSpecs(token, projectId);
    window.dispatchEvent(new CustomEvent("kosmo:specs_updated", { detail: { projectId, specs } }));
  }
}
