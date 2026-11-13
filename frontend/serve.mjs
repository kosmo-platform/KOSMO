import { resolve, sep } from "node:path";
import { realpath } from "node:fs/promises";
import app from "./dist/server/server.js";

const clientRoot = resolve("dist/client");
const upstream = process.env.BACKEND_INTERNAL_URL || "http://backend:8000";
const securityHeaders = {
  "X-Frame-Options": "SAMEORIGIN",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self' https:; font-src 'self' data:; frame-ancestors 'self';",
};

Bun.serve({
  hostname: "0.0.0.0",
  port: Number(process.env.PORT || 3000),
  // SSE generations can stay open for more than 45 minutes.
  idleTimeout: 0,
  async fetch(request) {
    const url = new URL(request.url);
    let response;
    if (url.pathname === "/healthz") {
      response = Response.json({ status: "ok" });
    } else if (url.pathname.startsWith("/_serverFn/")) {
      // KOSMO does not expose TanStack server functions; deny the vulnerable surface.
      response = new Response("Not Found", { status: 404 });
    } else if (url.pathname.startsWith("/api/")) {
      try {
        const headers = new Headers(request.headers);
        headers.delete("host");
        headers.set("X-Forwarded-Proto", url.protocol.slice(0, -1));
        headers.set("X-Forwarded-Host", url.host);
        const forwarded = new Request(`${upstream}${url.pathname}${url.search}`, request);
        const result = await fetch(forwarded, { headers, redirect: "manual" });
        const resultHeaders = new Headers(result.headers);
        resultHeaders.delete("content-encoding");
        resultHeaders.delete("content-length");
        response = new Response(result.body, { status: result.status, headers: resultHeaders });
      } catch {
        response = Response.json(
          { detail: "El backend todavía no está disponible." },
          { status: 502 },
        );
      }
    } else {
      let filePath;
      try {
        filePath = await realpath(resolve(clientRoot, `.${decodeURIComponent(url.pathname)}`));
      } catch {
        // Routes are rendered by TanStack Start, not a static index.html fallback.
      }
      if (
        filePath?.startsWith(`${clientRoot}${sep}`) &&
        (request.method === "GET" || request.method === "HEAD")
      ) {
        const file = Bun.file(filePath);
        response = new Response(request.method === "HEAD" ? null : file, {
          headers: {
            "Content-Type": file.type,
            "Cache-Control": url.pathname.startsWith("/assets/")
              ? "public, max-age=31536000, immutable"
              : "no-cache",
          },
        });
      } else {
        response = await app.fetch(request);
      }
    }
    for (const [name, value] of Object.entries(securityHeaders)) response.headers.set(name, value);
    return response;
  },
});
