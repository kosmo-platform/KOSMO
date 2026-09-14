FROM python:3.12-slim

# Evitar generación de archivos .pyc y forzar salida inmediata en logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Instalar dependencias del sistema mínimas requeridas (git, compilador para C-extensions, libpq para psycopg)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    git \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Instalar dependencias de Python (cacheando la capa)
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir "deepagents>=0.6.0" --no-deps

# Copiar script de arranque y normalizar saltos de línea (CRLF -> LF)
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && sed -i 's/\r$//' /entrypoint.sh

# Copiar código de la aplicación
COPY . /app

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
