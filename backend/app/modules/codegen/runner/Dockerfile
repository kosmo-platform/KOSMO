# ==============================================================================
# Kosmo Codegen Runner
# Imagen oficial para ejecución aislada de generación de código con OpenCode
# Base: Debian Bookworm Slim + Python 3.12 + Node 22 LTS + Bun + uv + OpenCode CLI
# ==============================================================================

FROM python:3.12-slim-bookworm
ARG OPENCODE_VERSION=1.18.34

LABEL maintainer="Kosmo Team <dev@kosmo.ai>"
LABEL description="Contenedor runner multi-runtime para generación de código con OpenCode"
LABEL version="1.0.0"

# Evitar prompts interactivos durante apt-get
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH="/opt/playwright" \
    PATH="/usr/local/bin:/root/.local/bin:$PATH"

# 1. Herramientas base del sistema (sin build-essential/pkg-config; todo usa wheels)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    ripgrep \
    gnupg \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# 2. Instalar Node.js 22.x LTS vía NodeSource
RUN mkdir -p /etc/apt/keyrings \
    && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg \
    && echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_22.x nodistro main" | tee /etc/apt/sources.list.d/nodesource.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# 3. Instalar Bun (mover binario para no duplicar ~100 MB en /root/.bun)
RUN curl -fsSL https://bun.sh/install | bash -s "bun-v1.4.2" \
    && mv /root/.bun/bin/bun /usr/local/bin/bun \
    && ln -sf /usr/local/bin/bun /usr/local/bin/bunx \
    && rm -rf /root/.bun

# 4. Instalar uv (mover a /usr/local/bin para login shells y evitar duplicación)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
    && mv /root/.local/bin/uv /usr/local/bin/uv \
    && mv /root/.local/bin/uvx /usr/local/bin/uvx \
    && chmod 755 /usr/local/bin/uv /usr/local/bin/uvx \
    && rm -rf /root/.local/bin /root/.cache

# 5. Instalar OpenCode CLI globalmente (mover binario para no duplicar ~150 MB)
RUN (curl -fsSL https://opencode.ai/install | bash -s -- --version ${OPENCODE_VERSION} \
    && mv /root/.opencode/bin/opencode /usr/local/bin/opencode \
    && rm -rf /root/.opencode \
    || npm install -g opencode-ai@${OPENCODE_VERSION}) \
    && rm -rf /root/.npm /tmp/*

# 6. Dependencias Python preinstaladas y Playwright headless shell + limpieza en misma capa
RUN uv pip install --system --no-cache \
    'ruff>=0.9.0' \
    'pytest>=8.0' \
    'httpx>=0.27' \
    'fastapi>=0.115.0,<0.116.0' \
    'starlette>=0.40.0,<0.47.0' \
    'uvicorn>=0.28.0' \
    'sqlalchemy>=2.0.0' \
    'pydantic>=2.6.0' \
    'email-validator>=2.1.0' \
    'alembic>=1.13.0' \
    'psycopg[binary]>=3.2.0' \
    && mkdir -p /opt/playwright \
    && PLAYWRIGHT_BROWSERS_PATH=/opt/playwright bunx playwright-core@1.65.0 install --with-deps --only-shell chromium \
    && npm install -g playwright-core@1.65.0 \
    && chmod -R a+rX /opt/playwright \
    && rm -rf /var/lib/apt/lists/* /root/.npm /root/.bun /root/.cache /tmp/*

WORKDIR /workspace

# 7. Punto de entrada predeterminado: opencode
ENTRYPOINT ["opencode"]
CMD ["--help"]
