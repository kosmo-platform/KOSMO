import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import type { Session } from "@supabase/supabase-js";
import { apiClient } from "../src/lib/api/client";
import {
  startGithubDeviceFlow,
  pollGithubDeviceFlow,
  cancelGithubDeviceFlow,
} from "../src/lib/api/api";
import { API_URL, ApiError, authenticatedFetch } from "../src/lib/api/transport";
import { AUTH_CHANGE_EVENT, readAuthSession, saveAuthSession } from "../src/lib/api/session";

const originalFetch = globalThis.fetch;
const originalWindow = globalThis.window;
const originalStorage = globalThis.localStorage;
let serial = 0;

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => (resolve = done));
  return { promise, resolve };
}

function session(userId = "user-a"): Session {
  return {
    access_token: "expired",
    refresh_token: `refresh-${++serial}`,
    expires_in: 3600,
    token_type: "bearer",
    user: { id: userId, user_metadata: { display_name: "Usuario" } },
  } as Session;
}

function renewed() {
  return Response.json({ access_token: "fresh", refresh_token: "rotated", expires_in: 3600 });
}

function bearer(init?: RequestInit) {
  return new Headers(init?.headers).get("Authorization");
}

beforeEach(() => {
  const values = new Map<string, string>();
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: Object.assign(new EventTarget(), { location: { origin: "http://localhost:3100" } }),
  });
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
      removeItem: (key: string) => values.delete(key),
    },
  });
  saveAuthSession(session());
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  Object.defineProperty(globalThis, "window", { configurable: true, value: originalWindow });
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: originalStorage });
});

describe("shared session renewal", () => {
  test("Device Flow polling survives KOSMO renewal and keeps authorization data out of URLs", async () => {
    const authorizationId = "owner-bound-authorization-id";
    let exchanges = 0;
    globalThis.fetch = (async (input, init) => {
      if (String(input).endsWith("/auth/refresh")) return renewed();
      expect(String(input)).toBe(
        new URL(`${API_URL}/github/oauth/device/poll`, window.location.origin).href,
      );
      expect(init?.method).toBe("POST");
      expect(JSON.parse(String(init?.body))).toEqual({ authorization_id: authorizationId });
      expect(String(input)).not.toContain(authorizationId);
      exchanges++;
      return bearer(init) === "Bearer fresh"
        ? Response.json({ status: "authorized", interval: 5 })
        : new Response(null, { status: 401 });
    }) as typeof fetch;
    expect(await pollGithubDeviceFlow("expired", authorizationId)).toEqual({
      status: "authorized",
      interval: 5,
    });
    expect(exchanges).toBe(2);
  });

  test("starting and cancelling Device Flow never sends an OAuth client secret or callback", async () => {
    const device = {
      authorization_id: "owner-bound-authorization-id",
      user_code: "ABCD-EFGH",
      verification_uri: "https://github.com/login/device",
      expires_in: 900,
      interval: 5,
    };
    globalThis.fetch = (async (input, init) => {
      expect(bearer(init)).toBe("Bearer expired");
      const body = JSON.parse(String(init?.body));
      expect(body).not.toHaveProperty("client_secret");
      expect(body).not.toHaveProperty("redirect_uri");
      if (String(input).endsWith("/device/start")) return Response.json(device);
      expect(String(input)).toEndWith("/github/oauth/device/cancel");
      expect(body).toEqual({ authorization_id: device.authorization_id });
      return new Response(null, { status: 204 });
    }) as typeof fetch;
    expect(await startGithubDeviceFlow("expired")).toEqual(device);
    await cancelGithubDeviceFlow("expired", device.authorization_id);
  });

  test("resolves the API URL with a custom frontend port and preserves query parameters", async () => {
    globalThis.fetch = (async (input, init) => {
      expect(String(input)).toBe(
        new URL(`${API_URL}/projects?limit=2`, window.location.origin).href,
      );
      expect(bearer(init)).toBe("Bearer expired");
      return Response.json({ ok: true });
    }) as typeof fetch;
    expect((await authenticatedFetch(`${API_URL}/projects?limit=2`)).status).toBe(200);
  });

  test("parallel JSON and SSE requests renew once and notify session consumers", async () => {
    const releaseRefresh = deferred<Response>();
    const refreshStarted = deferred<void>();
    let refreshes = 0;
    let changes = 0;
    window.addEventListener(AUTH_CHANGE_EVENT, () => changes++);
    globalThis.fetch = (async (input, init) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshes++;
        refreshStarted.resolve();
        return releaseRefresh.promise;
      }
      if (bearer(init) === "Bearer expired") return new Response(null, { status: 401 });
      return String(input).endsWith("/stream")
        ? new Response("event: done\ndata: {}\n\n", {
            headers: { "Content-Type": "text/event-stream" },
          })
        : Response.json({ content: "documento" });
    }) as typeof fetch;

    const documents = Array.from({ length: 16 }, () =>
      apiClient.get("/projects/id/documents/brief", "expired"),
    );
    const stream = authenticatedFetch(`${API_URL}/codegen/runs/id/stream`, {
      headers: { Authorization: "Bearer expired" },
    });
    await refreshStarted.promise;
    expect(refreshes).toBe(1);
    releaseRefresh.resolve(renewed());
    expect(await Promise.all(documents)).toEqual(Array(16).fill({ content: "documento" }));
    expect(await (await stream).text()).toContain("event: done");
    expect(refreshes).toBe(1);
    expect(changes).toBe(1);
    expect(readAuthSession()).toMatchObject({
      access_token: "fresh",
      refresh_token: "rotated",
      expires_in: 3600,
    });
    expect(readAuthSession()?.expires_at).toBeGreaterThan(Date.now() / 1000);
    expect(readAuthSession()?.user.user_metadata.display_name).toBe("Usuario");
  });

  test("a late 401 reuses the already renewed token", async () => {
    const lateResponse = deferred<Response>();
    let refreshes = 0;
    globalThis.fetch = (async (input, init) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshes++;
        return renewed();
      }
      if (bearer(init) === "Bearer fresh") return Response.json({ ok: true });
      if (String(input).endsWith("/late")) return lateResponse.promise;
      return new Response(null, { status: 401 });
    }) as typeof fetch;
    const late = authenticatedFetch(`${API_URL}/late`);
    await authenticatedFetch(`${API_URL}/early`);
    lateResponse.resolve(new Response(null, { status: 401 }));
    expect((await late).status).toBe(200);
    expect(refreshes).toBe(1);
  });

  test("stale tokens captured by components are replaced before sending", async () => {
    saveAuthSession({ ...readAuthSession()!, access_token: "fresh" });
    globalThis.fetch = (async (_, init) => {
      expect(bearer(init)).toBe("Bearer fresh");
      return Response.json({ ok: true });
    }) as typeof fetch;
    await apiClient.get("/projects/id/specs", "expired");
  });

  test("a retried 401 never starts a recursive refresh loop", async () => {
    let refreshes = 0;
    let requests = 0;
    globalThis.fetch = (async (input) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshes++;
        return renewed();
      }
      requests++;
      return new Response(null, { status: 401 });
    }) as typeof fetch;
    expect((await authenticatedFetch(`${API_URL}/private`)).status).toBe(401);
    expect(refreshes).toBe(1);
    expect(requests).toBe(2);
  });

  test("invalid login credentials do not renew an existing session", async () => {
    let requests = 0;
    globalThis.fetch = (async (input, init) => {
      expect(String(input)).toBe(new URL(`${API_URL}/auth/login`, window.location.origin).href);
      expect(bearer(init)).toBeNull();
      requests++;
      return Response.json({ detail: "Credenciales incorrectas" }, { status: 401 });
    }) as typeof fetch;
    await expect(
      apiClient.post("/auth/login", { email: "user@example.test", password: "incorrect" }),
    ).rejects.toThrow("Credenciales incorrectas");
    expect(requests).toBe(1);
  });

  test("refresh throttling preserves the session and honors Retry-After for later calls", async () => {
    let refreshes = 0;
    globalThis.fetch = (async (input) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshes++;
        return new Response(null, { status: 429, headers: { "Retry-After": "45" } });
      }
      return new Response(null, { status: 401 });
    }) as typeof fetch;
    const results = await Promise.allSettled(
      Array.from({ length: 8 }, () => authenticatedFetch(`${API_URL}/private`)),
    );
    for (const result of results) {
      expect(result.status).toBe("rejected");
      if (result.status === "rejected") {
        expect(result.reason).toBeInstanceOf(ApiError);
        expect(result.reason).toMatchObject({ status: 429, retryAfter: 45 });
      }
    }
    await expect(authenticatedFetch(`${API_URL}/private`)).rejects.toMatchObject({ status: 429 });
    expect(refreshes).toBe(1);
    expect(readAuthSession()?.access_token).toBe("expired");
  });

  test("network failures preserve the session and suppress repeated renewal attempts", async () => {
    let refreshes = 0;
    globalThis.fetch = (async (input) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshes++;
        throw new TypeError("Failed to fetch");
      }
      return new Response(null, { status: 401 });
    }) as typeof fetch;
    await expect(authenticatedFetch(`${API_URL}/private`)).rejects.toMatchObject({ status: 503 });
    await expect(authenticatedFetch(`${API_URL}/private`)).rejects.toMatchObject({ status: 503 });
    expect(refreshes).toBe(1);
    expect(readAuthSession()).not.toBeNull();
  });

  test("an invalid refresh token clears the expired session and notifies React", async () => {
    let changes = 0;
    window.addEventListener(AUTH_CHANGE_EVENT, () => changes++);
    globalThis.fetch = (async () => new Response(null, { status: 401 })) as typeof fetch;
    expect((await authenticatedFetch(`${API_URL}/private`)).status).toBe(401);
    expect(readAuthSession()).toBeNull();
    expect(changes).toBe(1);
  });

  for (const action of ["logout", "switch account"] as const) {
    test(`an in-flight renewal cannot undo ${action}`, async () => {
      const refreshStarted = deferred<void>();
      const releaseRefresh = deferred<Response>();
      let requests = 0;
      globalThis.fetch = (async (input) => {
        if (String(input).endsWith("/auth/refresh")) {
          refreshStarted.resolve();
          return releaseRefresh.promise;
        }
        requests++;
        return new Response(null, { status: 401 });
      }) as typeof fetch;
      const request = authenticatedFetch(`${API_URL}/private`);
      await refreshStarted.promise;
      const next = action === "logout" ? null : session("user-b");
      saveAuthSession(next);
      releaseRefresh.resolve(renewed());
      expect((await request).status).toBe(401);
      expect(readAuthSession()).toEqual(next);
      expect(requests).toBe(1);
    });
  }

  test("aborting an SSE handshake does not cancel another request's renewal", async () => {
    const refreshStarted = deferred<void>();
    const releaseRefresh = deferred<Response>();
    const controller = new AbortController();
    globalThis.fetch = (async (input, init) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshStarted.resolve();
        return releaseRefresh.promise;
      }
      return new Response(null, { status: bearer(init) === "Bearer fresh" ? 200 : 401 });
    }) as typeof fetch;
    const stream = authenticatedFetch(`${API_URL}/stream`, { signal: controller.signal });
    const document = authenticatedFetch(`${API_URL}/document`);
    await refreshStarted.promise;
    controller.abort();
    releaseRefresh.resolve(renewed());
    await expect(stream).rejects.toMatchObject({ name: "AbortError" });
    expect((await document).status).toBe(200);
  });

  test("retries preserve the method, JSON body and cancellation signal", async () => {
    const controller = new AbortController();
    let requests = 0;
    globalThis.fetch = (async (input, init) => {
      if (String(input).endsWith("/auth/refresh")) return renewed();
      expect(init?.method).toBe("POST");
      expect(init?.body).toBe('{"doc_key":"brief"}');
      expect(init?.signal).toBe(controller.signal);
      requests++;
      return new Response(null, { status: bearer(init) === "Bearer fresh" ? 200 : 401 });
    }) as typeof fetch;
    await authenticatedFetch(`${API_URL}/stream`, {
      method: "POST",
      body: '{"doc_key":"brief"}',
      signal: controller.signal,
    });
    expect(requests).toBe(2);
  });

  test("refuses to attach session credentials to other origins", async () => {
    globalThis.fetch = (async () => {
      throw new Error("must not send");
    }) as typeof fetch;
    await expect(authenticatedFetch("https://example.test/api/v1/private")).rejects.toThrow(
      "API de KOSMO",
    );
  });
});
