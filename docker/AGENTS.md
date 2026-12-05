# Infraestructura y Contenedores — Guía para agentes (`docker/`)

## Responsabilidad

Este directorio documenta y alberga los recursos de infraestructura, scripts de inicialización (`postgres/init-auth.sql`, `tests/`) y orquestación multi-contenedor para KOSMO mediante **Docker Compose**.

---

## Topología de Servicios

`docker-compose.yml` define el stack de desarrollo; `install/compose.yaml` es el stack instalable de producción:

```mermaid
flowchart TB
    subgraph DEV["Dev Stack (kosmo_network)"]
        FE["frontend (oven/bun:1.4.2-alpine :5173)"] --> BE["backend (python:3.12-slim :8000)"]
        BE --> DB["db (postgres:16-alpine :5432)"]
        BE -->|"/run/docker.sock"| DD["codegen-daemon (docker:29-dind)"]
        CR["codegen-runner (perfil codegen/runner -> kosmo-codegen-runner:latest)"] -. "auto-build o perfil" .-> DD
    end
    subgraph RUN["Ejecución Codegen dentro de DinD"]
        DD --> OCR["Contenedor OpenCode persistente (bridge + red interna si Postgres)"]
        DD --> PG["Sandbox BD: SqliteSandbox (default) o PostgresSandbox dual (si CODEGEN_DB_ENGINE=postgres)"]
        DD --> SV["SandboxVerifier persistente (alembic, pytest, build, E2E)"]
    end
```

| Servicio | Archivo Compose | Imagen Base / Build | Puerto Anfitrión | Propósito |
|---|---|---|---|---|
| **`db`** | ambos | `postgres:16-alpine` | `5432:5432` dev (`kosmo_db`) / sin puerto en install | PostgreSQL con `pgcrypto`, `auth` bootstrap y datos persistentes. |
| **`codegen-daemon`** | ambos | `docker:29-dind` | sin puerto host | Daemon Docker dedicado (privilegiado) que expone solo `/run/docker.sock` a backend/init. |
| **`codegen-init`** | `install/compose.yaml` | `docker:29-cli` | — | Precarga/verifica la imagen `kosmo-codegen-runner` contra el daemon dedicado. |
| **`codegen-runner`** | `docker-compose.yml` | `backend/app/modules/codegen/runner` | — (perfiles `codegen`, `runner`) | Construye la imagen `kosmo-codegen-runner:latest` (~2.06 GB, `playwright-core` + `chromium-headless-shell` sin `build-essential`). |
| **`backend`** | ambos | `backend/Dockerfile` (`python:3.12-slim`, target `api` liviano sin `gcc`/Node/Bun) | `8000:8000` dev / `127.0.0.1:8000` install | API FastAPI, migraciones y orquestación de codegen. |
| **`frontend`** | ambos | `oven/bun:1.4.2-alpine` | `5173:5173` dev / `127.0.0.1:3000` install | Vite HMR en dev; `serve.mjs` SSR/estático en prod. |
| **`frontend-prod`** | `docker-compose.yml` | `frontend/Dockerfile` target `prod` (con stage `prod-deps --production`) | `3000:3000` (perfil `prod`) | Perfil alternativo de producción sobre el stack dev. |

---

## Redes y Volúmenes Persistentes

- **Redes:**
  - En `docker-compose.yml`: red interna única **`kosmo_network`**.
  - En `install/compose.yaml`: dos redes separadas (**`app`** y **`codegen`**), aislando `db`/`frontend` de `codegen-daemon`/`codegen-init`.
  - En runtime de codegen: con `CODEGEN_DB_ENGINE=sqlite` (default) usa archivos SQLite efímeros aislados vía `SqliteSandbox`; con `CODEGEN_DB_ENGINE=postgres` crea una red interna efímera **`kosmo-verify-<suffix>`** conectada al `PostgresSandbox` dual (`kosmo_verify` + `kosmo_dev`), adjuntada temporalmente al contenedor persistente de OpenCode (`bridge` + red interna) y al `SandboxVerifier`.
- **Volúmenes Persistentes:**
  - `postgres_data` (`kosmo_postgres_data` en dev): datos de PostgreSQL.
  - `workspaces` (en dev es bind `./generated_projects:/workspaces`, montado también en DinD como `/generated_projects`).
  - `kosmo_docker_socket` (dev) / `docker_socket` (install): socket Unix compartido solo por backend/init/daemon.
  - `kosmo_runner_cache` (dev) / `runner_cache` (install): cache `/var/lib/docker` del daemon DinD (incluye el volumen interno `CODEGEN_PKG_CACHE_VOLUME=kosmo_pkg_cache` montado en `/kosmo-cache` por `ContainerStrategy` y `SandboxVerifier`).

---

## Secuencia de Arranque del Backend (`backend/entrypoint.sh`)

1. **Espera Activa de PostgreSQL:** reintenta conexión `psycopg` hasta 30 veces (1s/intento, timeout 3s).
2. **Bootstrap SQL y Migraciones Alembic:** ejecuta `python scripts/apply_migrations.py` y después `alembic upgrade head` (head actual: **`20261120_0001`**).
3. **Lanzamiento de Servidor:** inicia Uvicorn en `0.0.0.0:8000` (con `--reload` si `UVICORN_RELOAD=true`).

---

## Comandos Operativos de Docker

```bash
# Levantar entorno dev reconstruyendo imágenes
docker compose --env-file .env.docker up -d --build

# Ver logs en vivo de todos los servicios o del backend
docker compose --env-file .env.docker logs -f
docker compose --env-file .env.docker logs -f backend

# Detener preservando datos / borrar volúmenes
docker compose --env-file .env.docker down
docker compose --env-file .env.docker down -v

# Pruebas del instalador y empaquetado Docker
python3 -m unittest discover -s docker/tests -v

# Inspeccionar estado de Alembic dentro del contenedor en ejecución
docker exec kosmo_backend alembic current
docker exec kosmo_backend alembic check
```

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento del Daemon de Codegen:** dev e instalación usan un `codegen-daemon` DinD dedicado; backend/init montan solo `/run/docker.sock` y el runner no recibe socket ni TCP. En DooD `CODEGEN_HOST_WORKSPACE_ROOT` es obligatorio.
2. **Secretos y Arranque:** `install/compose.yaml` exige `JWT_SECRET_KEY`, `ENCRYPTION_KEY` y `POSTGRES_PASSWORD`; `validate_production_secrets()` bloquea secretos de desarrollo al arrancar.
3. **Segmentación de Red:** en producción/instalación, `db` no expone puerto `5432` al host y `backend`/`frontend` se publican solo en `127.0.0.1`.
