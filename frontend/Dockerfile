# ── Stage 1: Base de dependencias con Bun ────────────────────────────────────
FROM oven/bun:1-alpine AS base

WORKDIR /app

# Instalar dependencias respetando lockfile y configuración
COPY package.json bun.lock bunfig.toml ./
RUN bun install --frozen-lockfile || bun install

# ── Stage 2: Entorno de Desarrollo (HMR / Live Reload) ──────────────────────
FROM base AS dev

COPY . .

EXPOSE 5173

CMD ["bun", "run", "dev", "--host", "0.0.0.0", "--port", "5173"]

# ── Stage 3: Build de Producción ───────────────────────────────────────────
FROM base AS builder

COPY . .
RUN bun run build

# ── Stage 4: Servidor Nginx Estático (Producción) ───────────────────────────
FROM nginx:alpine AS prod

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
