# Runner de Generación de Código (`codegen/runner/`)

## Propósito
Este directorio contiene los activos de definición y empaquetado de la imagen base de contenedor **`kosmo-codegen-runner`**. Esta imagen provee un entorno sandbox preconfigurado, reproducible y aislado donde el motor de generación de código (`opencode`) ejecuta las tareas de desarrollo sin intervenir directamente en el host del backend.

## Runtimes y Herramientas Preinstaladas
La imagen se basa en `python:3.12-slim-bookworm` e incorpora todos los ecosistemas requeridos para proyectos modernos de fullstack:

1. **Python 3.12 + uv**: Soporte para backends en FastAPI, Flask, Django y gestión de dependencias veloz.
2. **Node.js 22 LTS + npm**: Soporte para frameworks frontend (React, Next.js, Vite, Vue).
3. **Bun**: Runtime de JavaScript/TypeScript para compilaciones ultrarrápidas y scripts de automatización.
4. **Git, ripgrep (`rg`) & Runtime Libraries**: Control de versiones y búsqueda rápida para OpenCode (`glob`/`skill` sin descarga en runtime), sin toolchain de compilación C/C++ (`build-essential`/`gcc` excluidos para reducir el tamaño de la imagen a ~2.06 GB).
5. **OpenCode AI CLI (`v1.18.34`)**: Agente generador instalado globalmente; el entrypoint por defecto es `opencode`.
6. **Ruff, pytest, httpx, FastAPI, Starlette, Uvicorn, SQLAlchemy, Pydantic, `playwright-core` + `chromium-headless-shell`**: Stack preinstalado para linting, testing in-process, smoke y E2E; el binario headless de Chromium vive en `/opt/playwright` (sin navegadores GUI completos ni paquete Python `playwright`).
7. **Alembic y psycopg**: Herramientas para generar/validar migraciones y conectar PostgreSQL en los checks.
8. **Caché de paquetes compartida (`CODEGEN_PKG_CACHE_VOLUME`, p. ej. `kosmo_pkg_cache`)**: Montada en `/kosmo-cache` (`BUN_INSTALL_CACHE_DIR=/kosmo-cache/bun`, `UV_CACHE_DIR=/kosmo-cache/uv`, `npm_config_cache=/kosmo-cache/npm`, `PIP_CACHE_DIR=/kosmo-cache/pip`) para reutilizar wheels de Python y paquetes de Bun/npm entre corridas y entre `ContainerStrategy` y `SandboxVerifier`.

## Construcción de la Imagen

### Build Local
Para compilar la imagen localmente y registrarla en el daemon de Docker del equipo de desarrollo:
```bash
docker build -t kosmo-codegen-runner:latest backend/app/modules/codegen/runner/
```

### Build Multi-Arquitectura (amd64 / arm64 para Producción)
Si se desea distribuir la imagen para hosts Linux x86_64 y Apple Silicon / ARM64:
```bash
docker buildx build --platform linux/amd64,linux/arm64 \
  -t kosmo-codegen-runner:latest \
  -t kosmo-codegen-runner:1.0.0 \
  backend/app/modules/codegen/runner/ --load
```

## Relación con `ContainerStrategy` y `SandboxVerifier`
Cuando `CODEGEN_STRATEGY=container` o `docker` está activo en el backend:
1. `ContainerStrategy` monta el directorio del proyecto en `/workspace`, sobreescribe el entrypoint con `/bin/sh -lc "sleep ..."` para mantener **1 contenedor persistente por run**, y ejecuta `opencode` vía `docker exec` (`--format json --dir /workspace --auto --print-logs`, añadiendo `--session` en remediaciones).
2. Si existe `PostgresSandbox`, se adjunta también su red interna y `KOSMO_POSTGRES_DEV_URL`/`TEST_DATABASE_URL` (`kosmo_dev`).
3. Los logs NDJSON se capturan con buffer de líneas y se reenvían por SSE.
4. El runner no recibe socket Docker, secretos del backend ni todas las claves LLM: solo la del proveedor activo. `SandboxVerifier` reutiliza la misma imagen en otro contenedor persistente sin red externa ni claves LLM.
5. Corre con `cap_drop=ALL`, `no-new-privileges`, `pids_limit`, `read_only` y `tmpfs`; al finalizar/cancelar se destruye de forma determinista y el arranque reconcilia huérfanos.
