import type { SpecRef } from "./types";

/** The API resolves this label using the PROJECT language, independently of the UI. */
export function specDisplayName(spec?: Pick<SpecRef, "name" | "display_name"> | null): string {
  return spec?.display_name?.trim() || spec?.name || "";
}

/** Presentation only. Documents, paths and dependency identities retain canonical names. */
export function displaySpecReferences(text: string, specs: SpecRef[]): string {
  const labels = new Map(specs.map((spec) => [spec.name, specDisplayName(spec)]));
  const names = [...labels.keys()].filter(Boolean).sort((a, b) => b.length - a.length);
  if (!names.length) return text;
  const pattern = names.map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  return text.replace(
    new RegExp(`(?<![\\p{L}\\p{N}_])(?:${pattern})(?![\\p{L}\\p{N}_])`, "gu"),
    (name) => labels.get(name) || name,
  );
}

/** Run on sanitized HTML after diff calculation, preserving attributes and code verbatim. */
export function displaySpecHtml(html: string, specs: SpecRef[], projectName = ""): string {
  if (typeof document === "undefined") return html;
  const container = document.createElement("div");
  container.innerHTML = html;
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  let node: Node | null;
  while ((node = walker.nextNode())) {
    if (node.parentElement?.closest("code, pre")) continue;
    if (projectName && node.parentElement?.closest("h1")?.textContent?.trim() === projectName)
      continue;
    node.textContent = displaySpecReferences(node.textContent || "", specs);
  }
  return container.innerHTML;
}
