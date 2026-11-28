# ── Stage 1: API liviana (default para CODEGEN_STRATEGY=container) ───────────
FROM python:3.12-slim AS api-base

# Evitar generación de archivos .pyc y forzar salida inmediata en logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/usr/local/bin:/root/.local/bin:$PATH"

WORKDIR /app

# Dependencias mínimas del sistema + uv (sin gcc/libpq-dev/Node/Bun/OpenCode)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    git \
    && curl -LsSf https://astral.sh/uv/install.sh | sh \
    && mv /root/.local/bin/uv /usr/local/bin/uv \
    && mv /root/.local/bin/uvx /usr/local/bin/uvx \
    && chmod 755 /usr/local/bin/uv /usr/local/bin/uvx \
    && rm -rf /var/lib/apt/lists/* /root/.local/bin /root/.cache

# Instalar dependencias de Python con uv (wheels precompilados) con fallback a pip estándar
COPY requirements.txt /app/requirements.txt
RUN (uv pip install --system --break-system-packages --no-cache -r requirements.txt \
    || pip install --no-cache-dir -r requirements.txt) \
    && rm -rf /root/.cache /tmp/*
RUN ruff --version

# Copiar script de arranque y normalizar saltos de línea (CRLF -> LF)
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && sed -i 's/\r$//' /entrypoint.sh

# Copiar código de la aplicación
COPY . /app

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]

# ── Stage 2 (opcional): Backend con Node/Bun/OpenCode para CODEGEN_STRATEGY=local ──
FROM api-base AS local
ARG OPENCODE_VERSION=1.18.34

RUN apt-get update && apt-get install -y --no-install-recommends \
    gnupg \
    unzip \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && curl -fsSL https://bun.sh/install | bash -s "bun-v1.4.2" \
    && mv /root/.bun/bin/bun /usr/local/bin/bun \
    && ln -sf /usr/local/bin/bun /usr/local/bin/bunx \
    && rm -rf /root/.bun \
    && (curl -fsSL https://opencode.ai/install | bash -s -- --version ${OPENCODE_VERSION} \
        && mv /root/.opencode/bin/opencode /usr/local/bin/opencode \
        && rm -rf /root/.opencode \
        || npm install -g opencode-ai@${OPENCODE_VERSION}) \
    && rm -rf /var/lib/apt/lists/* /root/.npm /root/.cache /tmp/*

# ── Stage 3 (default): Imagen final liviana de la API ────────────────────────
FROM api-base AS api
