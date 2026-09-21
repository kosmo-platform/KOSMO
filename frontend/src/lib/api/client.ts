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

  let authToken = token;
  if (!authToken && typeof window !== "undefined") {
    try {
      const stored = localStorage.getItem("kosmo_auth_session");
      if (stored) {
        authToken = JSON.parse(stored)?.access_token;
      }
    } catch {
      /* ignore */
    }
  }

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (authToken) {
    headers["Authorization"] = `Bearer ${authToken}`;
  }

  let response = await fetch(url, {
    method,
    headers,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

  if (response.status === 401 && typeof window !== "undefined") {
    let newToken: string | null = null;
    try {
      // 1. Try local backend refresh
      const stored = localStorage.getItem("kosmo_auth_session");
      const refreshToken = stored ? JSON.parse(stored)?.refresh_token : null;
      if (refreshToken) {
        const refreshRes = await fetch(`${BACKEND_URL}${API_PREFIX}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (refreshRes.ok) {
          const fresh = await refreshRes.json();
          if (fresh.access_token) {
            newToken = fresh.access_token;
            localStorage.setItem(
              "kosmo_auth_session",
              JSON.stringify({
                ...JSON.parse(stored!),
                access_token: fresh.access_token,
                refresh_token: fresh.refresh_token || refreshToken,
              }),
            );
          }
        }
      }
    } catch {
      /* ignore local refresh errors */
    }

    if (!newToken && import.meta.env.VITE_AUTH_PROVIDER === "supabase") {
      try {
        // 2. Fallback to Supabase client refresh ONLY in supabase mode
        const { data } = await supabase.auth.refreshSession();
        if (data.session?.access_token) {
          newToken = data.session.access_token;
        }
      } catch {
        /* ignore supabase refresh errors */
      }
    }

    if (newToken) {
      headers["Authorization"] = `Bearer ${newToken}`;
      response = await fetch(url, {
        method,
        headers,
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      });
    }
  }

  if (!response.ok) {
    let detail = response.statusText;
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

    // Si el backend no proveyó un mensaje detallado, aplicar fallbacks amigables
    if (!detail || detail === response.statusText) {
      if (response.status === 401) {
        detail =
          "La sesión ha expirado o las credenciales son incorrectas. Por favor, inicia sesión nuevamente.";
      } else if (response.status === 403) {
        detail = "No tienes permisos para realizar esta acción.";
      } else if (response.status === 404) {
        detail = "El recurso solicitado no fue encontrado en el servidor.";
      } else if (response.status >= 500) {
        detail = "Ocurrió un error en el servidor. Por favor, intenta de nuevo en unos minutos.";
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
