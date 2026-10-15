FROM python:3.12-slim
ARG OPENCODE_VERSION=1.18.34

# Evitar generación de archivos .pyc y forzar salida inmediata en logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BUN_INSTALL="/root/.bun" \
    PATH="/root/.bun/bin:/root/.local/bin:$PATH"

WORKDIR /app

# Instalar dependencias del sistema requeridas, Node.js 22 LTS, Bun, uv y OpenCode CLI (para CODEGEN_STRATEGY=local)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    gnupg \
    git \
    gcc \
    unzip \
    libpq-dev \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && curl -fsSL https://bun.sh/install | bash -s "bun-v1.4.2" \
    && curl -LsSf https://astral.sh/uv/install.sh | sh \
    && (curl -fsSL https://opencode.ai/install | bash -s -- --version ${OPENCODE_VERSION} \
        && cp /root/.opencode/bin/opencode /usr/local/bin/opencode \
        || npm install -g opencode-ai@${OPENCODE_VERSION}) \
    && rm -rf /var/lib/apt/lists/*

# Instalar dependencias de Python con uv (10x-20x más rápido en paralelo) con fallback a pip estándar
COPY requirements.txt /app/requirements.txt
RUN uv pip install --system --break-system-packages --no-cache -r requirements.txt || pip install --no-cache-dir -r requirements.txt
RUN ruff --version

# Copiar script de arranque y normalizar saltos de línea (CRLF -> LF)
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && sed -i 's/\r$//' /entrypoint.sh

# Copiar código de la aplicación
COPY . /app

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
