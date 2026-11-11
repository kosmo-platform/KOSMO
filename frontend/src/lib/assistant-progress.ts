import i18n from "@/i18n";

export function phaseLabel(docKey: string): string {
  const key = docKey === "brief" ? "discovery" : docKey;
  return i18n.t(`workspace.${key}`, { defaultValue: docKey });
}
