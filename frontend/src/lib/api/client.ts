/**
 * Thin HTTP client that forwards every request to the KOSMO FastAPI backend.
 * The Supabase JWT (access_token) is injected automatically as Authorization header.
 *
 * Usage:
 *   import { apiClient } from "@/lib/api/client";
 *   const data = await apiClient.get("/auth/me", token);
 */

import i18n from "@/i18n";
import { supabase } from "@/integrations/supabase/client";

const BACKEND_URL =
  (import.meta.env.VITE_BACKEND_URL as string | undefined) ?? "http://localhost:8000";

const API_PREFIX = "/api/v1";

type RequestOptions = {
  token?: string | null;
  body?: unknown;
};

async function request<T>(
  method: string,
  path: string,
  { token, body }: RequestOptions = {},
): Promise<T> {
  const url = `${BACKEND_URL}${API_PREFIX}${path}`;

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  let response = await fetch(url, {
    method,
    headers,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

  if (response.status === 401) {
    try {
      const { data } = await supabase.auth.refreshSession();
      if (data.session?.access_token) {
        headers["Authorization"] = `Bearer ${data.session.access_token}`;
        response = await fetch(url, {
          method,
          headers,
          ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
        });
      }
    } catch {
      /* ignore refresh errors */
    }
  }

  if (!response.ok) {
    let detail = response.statusText;
    if (response.status === 401) {
      detail =
        "La sesión ha expirado o el token de acceso es inválido. Por favor, vuelve a iniciar sesión.";
    } else {
      try {
        const json = (await response.json()) as { detail?: unknown };
        if (json.detail) {
          if (typeof json.detail === "string") {
            detail = json.detail;
          } else if (Array.isArray(json.detail)) {
            detail = json.detail
              .map((err: { type?: string; ctx?: Record<string, unknown>; msg?: string }) => {
                const key = `apiErrors.${err.type}`;
                const translated = i18n.t(key, err.ctx || {});
                if (translated !== key) return translated;
                return err.msg || JSON.stringify(err);
              })
              .join(" \n");
          } else {
            detail = JSON.stringify(json.detail);
          }
        }
      } catch {
        /* ignore parse errors */
      }
    }
    throw new Error(detail);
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
