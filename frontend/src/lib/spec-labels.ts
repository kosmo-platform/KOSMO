import type { SpecRef } from "./types";

/** The API resolves this label using the PROJECT language, independently of the UI. */
export function specDisplayName(spec?: Pick<SpecRef, "name" | "display_name"> | null): string {
  return spec?.display_name?.trim() || spec?.name || "";
}
