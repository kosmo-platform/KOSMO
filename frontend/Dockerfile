# ── Stage 1: Base de dependencias con Bun ────────────────────────────────────
FROM oven/bun:1.4.2-alpine AS base

WORKDIR /app

# Instalar dependencias respetando lockfile y configuración
COPY package.json bun.lock bunfig.toml ./
RUN bun install --frozen-lockfile

# ── Stage 2: Entorno de Desarrollo (HMR / Live Reload) ──────────────────────
FROM base AS dev

COPY . .

EXPOSE 5173

CMD ["bun", "run", "dev", "--host", "0.0.0.0", "--port", "5173"]

# ── Stage 3: Build de Producción ───────────────────────────────────────────
FROM base AS builder

ARG VITE_BACKEND_URL=""
ENV VITE_BACKEND_URL=$VITE_BACKEND_URL
ARG VITE_KOSMO_REPOSITORY=""
ENV VITE_KOSMO_REPOSITORY=$VITE_KOSMO_REPOSITORY
COPY . .
RUN bun run build

# ── Stage 3b: Solo dependencias de producción ──────────────────────────────
FROM oven/bun:1.4.2-alpine AS prod-deps

WORKDIR /app
COPY package.json bun.lock bunfig.toml ./
RUN bun install --frozen-lockfile --production

# ── Stage 4: Servidor Bun SSR y proxy de API (Producción) ──────────────────
FROM oven/bun:1.4.2-alpine AS prod

WORKDIR /app
ENV NODE_ENV=production PORT=3000 BACKEND_INTERNAL_URL=http://backend:8000
COPY --from=builder /app/dist ./dist
COPY --from=prod-deps /app/node_modules ./node_modules
COPY package.json serve.mjs ./
USER bun

EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=6 \
  CMD bun -e 'fetch("http://localhost:3000/healthz").then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))'

CMD ["bun", "serve.mjs"]
