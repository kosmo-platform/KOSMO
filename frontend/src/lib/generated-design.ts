import { parseApollonDesign } from "./apollon-parser";
import i18n from "@/i18n";

/** Apply a completed generation immediately, independently of closing its dialog. */
export function publishGeneratedDesign(
  projectId: string,
  specId: string | null | undefined,
  content: string,
  files: string,
): string {
  const model = parseApollonDesign(content);
  if (!model.nodes.length) {
    throw new Error(i18n.t("workspace.invalidDesignResultError"));
  }
  const scope = specId ? `${specId}_design` : "design";
  const serialized = JSON.stringify(model);
  const updates = [
    { key: `kosmo.apollon.${projectId}.${scope}`, value: serialized },
    ...(files
      ? [
          {
            key: `kosmo.phase.${projectId}.${specId ? `${specId}_design_files` : "design_files"}`,
            value: files,
          },
        ]
      : []),
  ];
  for (const detail of updates) {
    localStorage.setItem(detail.key, detail.value);
    window.dispatchEvent(new CustomEvent("kosmo:local", { detail }));
  }
  const generatedKey = `kosmo.mock.generated.${projectId}`;
  let existing: Record<string, boolean> = {};
  try {
    existing = JSON.parse(localStorage.getItem(generatedKey) || "{}");
  } catch {
    // A corrupt local flag must not prevent applying a valid generated diagram.
  }
  const generated = { ...existing, [scope]: true };
  localStorage.setItem(generatedKey, JSON.stringify(generated));
  window.dispatchEvent(
    new CustomEvent("kosmo:local", { detail: { key: generatedKey, value: generated } }),
  );
  return serialized;
}
