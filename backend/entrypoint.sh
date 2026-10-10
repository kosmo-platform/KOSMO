#!/bin/sh
set -e

# Asegurar resolución DNS confiable para proveedores externos de IA
if [ -w /etc/resolv.conf ] && ! grep -q "8.8.8.8" /etc/resolv.conf 2>/dev/null; then
    printf "\nnameserver 8.8.8.8\nnameserver 1.1.1.1\n" >> /etc/resolv.conf 2>/dev/null || true
fi

echo "==> [KOSMO Backend] Verificando conexión con PostgreSQL..."
python - <<'EOF'
import os
import time
import psycopg

raw_url = os.getenv("DATABASE_URL_SYNC") or os.getenv("DATABASE_URL", "")
url = (
    raw_url.replace("postgresql+asyncpg://", "postgresql://")
    .replace("postgresql+psycopg://", "postgresql://")
)

if not url:
    print("==> [KOSMO Backend] DATABASE_URL no configurada, omitiendo espera.")
    exit(0)

max_retries = 30
for i in range(max_retries):
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            print("==> [KOSMO Backend] ¡Conexión exitosa a PostgreSQL!")
            exit(0)
    except Exception as e:
        print(f"==> [KOSMO Backend] Base de datos no disponible aún ({i+1}/{max_retries}): {e}")
        time.sleep(1)

print("==> [KOSMO Backend] ERROR: No se pudo conectar a PostgreSQL en el tiempo límite.")
exit(1)
EOF

echo "==> [KOSMO Backend] Aplicando migraciones base SQL..."
python scripts/apply_migrations.py

echo "==> [KOSMO Backend] Aplicando migraciones con Alembic..."
alembic upgrade head

echo "==> [KOSMO Backend] Iniciando servidor FastAPI..."
if [ "$UVICORN_RELOAD" = "true" ] || [ "$UVICORN_RELOAD" = "1" ]; then
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir /app/app
else
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000
fi
