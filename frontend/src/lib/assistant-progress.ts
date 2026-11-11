import i18n from "@/i18n";

export function phaseLabel(docKey: string): string {
  const key = docKey === "brief" ? "discovery" : docKey;
  return i18n.t(`workspace.${key}`, { defaultValue: docKey });
}

/** Operational progress follows the interface language, never the project language. */
export function assistantProgressMessage(data: unknown): string {
  if (typeof data === "string") return data;
  if (!data || typeof data !== "object") return "";
  const payload = data as {
    message_key?: string;
    params?: Record<string, unknown>;
    text?: string;
    message?: string;
  };
  if (payload.message_key?.startsWith("chat.progress.")) {
    const params = { ...payload.params };
    if (typeof params.phase === "string") params.phase = phaseLabel(params.phase);
    return i18n.t(payload.message_key, { ...params, defaultValue: payload.text || "" });
  }
  return payload.text || payload.message || "";
}
