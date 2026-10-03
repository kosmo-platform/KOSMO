#!/usr/bin/env bash
# KOSMO — Asistente de Preparación Zero-Config para macOS y Linux
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON_BIN=""
if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
fi

if [ -z "$PYTHON_BIN" ]; then
    echo "Error: Python 3 no está instalado. Por favor instala Python 3.9 o superior." >&2
    exit 1
fi

exec "$PYTHON_BIN" "$SCRIPT_DIR/prepare.py" "$@"
