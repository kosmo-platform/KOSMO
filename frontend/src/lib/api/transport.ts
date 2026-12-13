import { readAuthSession, saveAuthSession, type Session } from "./session";

export const BACKEND_URL = import.meta.env?.VITE_BACKEND_URL ?? "http://localhost:8000";
export const API_URL = `${BACKEND_URL}/api/v1`;

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly retryAfter: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function retryAfterSeconds(response: Response): number | null {
  const value = response.headers.get("Retry-After");
  if (!value) return null;
  const seconds = Number(value);
  return Number.isFinite(seconds)
    ? Math.max(0, seconds)
    : Math.max(0, Math.ceil((Date.parse(value) - Date.now()) / 1000)) || null;
}

// All JSON requests and SSE handshakes share the same renewal, including late 401s.
const renewals = new Map<string, Promise<string | null>>();
const failures = new Map<string, { until: number; error: ApiError }>();

function isSameSession(original: Session): boolean {
  const current = readAuthSession();
  return current?.user.id === original.user.id;
}

async function renewSession(original: Session): Promise<string | null> {
  const key = original.refresh_token || `cookie:${original.user.id}`;
  const pending = renewals.get(key);
  if (pending) return pending;
  const failure = failures.get(key);
  if (failure && failure.until > Date.now()) throw failure.error;
  failures.delete(key);

  const renewal = (async () => {
    try {
      const refreshInit: RequestInit = {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
      };
      if (original.refresh_token) {
        refreshInit.body = JSON.stringify({ refresh_token: original.refresh_token });
      }
      const response = await fetch(`${API_URL}/auth/refresh`, refreshInit);
      if (!response.ok) {
        const retryAfter = retryAfterSeconds(response);
        throw new ApiError(
          response.status === 429
            ? `Demasiadas solicitudes. Intenta de nuevo en ${retryAfter ?? 60} segundos.`
            : "No se pudo renovar la sesión. Intenta de nuevo.",
          response.status,
          retryAfter,
        );
      }
      const tokens = await response.json();
      if (!tokens.access_token) throw new ApiError("Respuesta de sesión inválida.", 502);
      const expiresIn = tokens.expires_in ?? 900;
      const fresh: Session = {
        ...original,
        access_token: tokens.access_token,
        ...(original.refresh_token || tokens.refresh_token
          ? { refresh_token: tokens.refresh_token || original.refresh_token }
          : {}),
        expires_in: expiresIn,
        expires_at: Math.floor(Date.now() / 1000) + expiresIn,
      };

      // Never restore a signed-out session or overwrite a different login.
      if (!isSameSession(original)) {
        const current = readAuthSession();
        return current?.user.id === original.user.id ? current.access_token : null;
      }
      saveAuthSession(fresh);
      return fresh.access_token;
    } catch (error) {
      if (!isSameSession(original)) return null;
      if (
        error instanceof ApiError &&
        (error.status === 400 || error.status === 401 || error.status === 403)
      ) {
        saveAuthSession(null);
        return null;
      }
      const apiError =
        error instanceof ApiError
          ? error
          : new ApiError("No se pudo renovar la sesión. Comprueba tu conexión.", 503);
      // Respect Retry-After and avoid a new refresh storm after a transient failure.
      failures.set(key, {
        until: Date.now() + (apiError.retryAfter ?? 60) * 1000,
        error: apiError,
      });
      throw apiError;
    }
  })();
  renewals.set(key, renewal);
  try {
    return await renewal;
  } finally {
    renewals.delete(key);
    for (const [failedKey, failure] of failures) {
      if (failure.until <= Date.now()) failures.delete(failedKey);
    }
  }
}

/** Fetch a backend response without consuming its body (JSON or SSE).
 * Retry authentication once; never replay a successfully opened stream.
 */
export async function authenticatedFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const origin =
    (typeof window !== "undefined" ? window.location?.origin : undefined) ?? "http://backend:8000";
  const target = new URL(url, origin);
  const api = new URL(API_URL, origin);
  if (target.origin !== api.origin || !target.pathname.startsWith(`${api.pathname}/`)) {
    throw new Error("La solicitud debe dirigirse a la API de KOSMO.");
  }
  const publicRequest = [
    "/auth/login",
    "/auth/register",
    "/auth/refresh",
    "/providers/catalog",
    "/codegen/settings",
    "/agents/sdd-workflow",
  ].includes(target.pathname.slice(api.pathname.length));
  const original = publicRequest ? null : readAuthSession();
  const headers = new Headers(init.headers);
  if (publicRequest) headers.delete("Authorization");
  else if (original) headers.set("Authorization", `Bearer ${original.access_token}`);
  const sentToken = headers.get("Authorization");
  const send = () => {
    init.signal?.throwIfAborted();
    return fetch(target.href, { credentials: "include", ...init, headers });
  };
  const response = await send();
  if (response.status !== 401 || publicRequest || !original) return response;

  init.signal?.throwIfAborted();
  let current = readAuthSession();
  if (current?.user.id !== original.user.id) return response;
  let token = current.access_token;
  if (`Bearer ${token}` === sentToken) token = (await renewSession(current)) ?? "";
  init.signal?.throwIfAborted();
  current = readAuthSession();
  if (!token || current?.user.id !== original.user.id || current.access_token !== token)
    return response;
  headers.set("Authorization", `Bearer ${token}`);
  return send();
}
