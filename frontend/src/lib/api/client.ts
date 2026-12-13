/**
 * Thin HTTP client that forwards every request to the KOSMO FastAPI backend.
 * The current session token is injected automatically as Authorization header.
 *
 * Usage:
 *   import { apiClient } from "@/lib/api/client";
 *   const data = await apiClient.get("/auth/me", token);
 */

import i18n from "@/i18n";
import { API_URL, ApiError, authenticatedFetch, retryAfterSeconds } from "./transport";
export { authenticatedFetch } from "./transport";

type RequestOptions = {
  token?: string | null;
  body?: unknown;
};

function translateErrorCode(code: string): string | null {
  const backendKey = `backendErrors.${code}`;
  const translatedBackend = i18n.t(backendKey);
  if (translatedBackend !== backendKey) return translatedBackend;
  const apiKey = `apiErrors.${code}`;
  const translatedApi = i18n.t(apiKey);
  return translatedApi !== apiKey ? translatedApi : null;
}

function translateErrorDetail(detailPayload: unknown, fallback: string): string {
  if (!detailPayload) return fallback;
  if (typeof detailPayload === "string") {
    return translateErrorCode(detailPayload) ?? detailPayload;
  }
  if (Array.isArray(detailPayload)) {
    return detailPayload
      .map((err: { type?: string; ctx?: Record<string, unknown>; msg?: string }) => {
        const key = `apiErrors.${err.type}`;
        const translated = i18n.t(key, err.ctx || {});
        if (translated !== key) return translated;
        return err.msg || JSON.stringify(err);
      })
      .join(" \n");
  }
  if (typeof detailPayload === "object") {
    const structured = detailPayload as { code?: unknown; message?: unknown };
    if (typeof structured.code === "string" && structured.code) {
      const translatedCode = translateErrorCode(structured.code);
      if (translatedCode) return translatedCode;
      if (typeof structured.message === "string" && structured.message) return structured.message;
      return structured.code;
    }
    if (typeof structured.message === "string" && structured.message) {
      return structured.message;
    }
  }
  return JSON.stringify(detailPayload);
}

async function request<T>(
  method: string,
  path: string,
  { token, body }: RequestOptions = {},
): Promise<T> {
  const url = `${API_URL}${path}`;

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const response = await authenticatedFetch(url, {
    method,
    headers,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

  if (!response.ok) {
    let detail = response.statusText;
    try {
      const json = (await response.json()) as { detail?: unknown };
      if (json.detail) {
        detail = translateErrorDetail(json.detail, detail);
      }
    } catch {
      /* ignore parse errors */
    }

    // Si el backend no proveyó un mensaje detallado, aplicar fallbacks amigables
    if (!detail || detail === response.statusText) {
      if (response.status === 401) {
        detail = i18n.t("apiErrors.http401");
      } else if (response.status === 403) {
        detail = i18n.t("apiErrors.http403");
      } else if (response.status === 404) {
        detail = i18n.t("apiErrors.http404");
      } else if (response.status >= 500) {
        detail = i18n.t("apiErrors.http500");
      }
    }

    const retryAfter = retryAfterSeconds(response);
    if (response.status === 429 && retryAfter !== null) {
      detail = i18n.t("apiErrors.http429", { retryAfter });
    }
    throw new ApiError(detail, response.status, retryAfter);
  }

  // 204 No Content → return undefined
  if (response.status === 204) {
    return undefined as unknown as T;
  }

  return response.json() as Promise<T>;
}

export const apiClient = {
  get: <T>(path: string, token?: string | null) => request<T>("GET", path, { token }),

  post: <T>(path: string, body: unknown, token?: string | null) =>
    request<T>("POST", path, { token, body }),

  patch: <T>(path: string, body: unknown, token?: string | null) =>
    request<T>("PATCH", path, { token, body }),

  delete: <T = void>(path: string, token?: string | null) => request<T>("DELETE", path, { token }),

  put: <T>(path: string, body: unknown, token?: string | null) =>
    request<T>("PUT", path, { token, body }),
};
