# Infraestructura y Contenedores — Guía para agentes (`docker/`)

## Responsabilidad

Este directorio documenta y alberga los recursos de infraestructura, scripts de inicialización y orquestación multi-contenedor para KOSMO mediante **Docker Compose**.

---

## Topología de Servicios

El archivo central `docker-compose.yml` define el stack de desarrollo; `install/compose.yaml` es el stack instalable de producción:

| Servicio | Contenedor | Imagen Base / Build | Puerto Anfitrión | Propósito |
|---|---|---|---|---|
| **`db`** | `kosmo_db` | `postgres:16-alpine` | `5432:5432` | PostgreSQL con `pgcrypto` y datos persistentes. |
| **`codegen-daemon`** | DinD | `docker:29-dind` | sin puerto host | Daemon Docker dedicado (privilegiado) que expone solo `/run/docker.sock` a backend/init. |
| **`codegen-init`** | — | `docker:29-cli` | — | Precarga/verifica la imagen `kosmo-codegen-runner` contra el daemon dedicado. |
| **`backend`** | `kosmo_backend` | `Dockerfile` (`python:3.12-slim`) | `8000:8000` dev / `127.0.0.1:8000` install | API FastAPI, migraciones y orquestación de codegen. |
| **`frontend`** | `kosmo_frontend` | `oven/bun:1-alpine` | `5173:5173` dev / `127.0.0.1:3000` install | Vite HMR en dev; `serve.mjs` SSR/estático en prod. |
| **`frontend-prod`** | opcional | `Dockerfile` target `prod` | `3000` | Perfil alternativo; el instalador usa la imagen frontend con `serve.mjs`. |

---

## Redes y Volúmenes Persistentes

- **Red Interna (`kosmo_network`):**  
  Permite comunicación por DNS interno entre contenedores (por ejemplo, el backend se conecta a la base de datos mediante el hostname `db:5432`).
- **Volúmenes Persistentes:**
  - `postgres_data`: datos de PostgreSQL.
  - `workspaces`: código de proyectos generado; en dev es el bind `./generated_projects:/workspaces` y el daemon lo ve en `/generated_projects`.
  - `docker_socket`/`kosmo_docker_socket`: socket Unix del daemon DinD compartido únicamente por backend e init.
  - `runner_cache`/`kosmo_runner_cache`: cache de imágenes del daemon DinD.

---

## Secuencia de Arranque del Backend (`backend/entrypoint.sh`)

Al iniciar el contenedor `kosmo_backend`, `entrypoint.sh` ejecuta la siguiente secuencia obligatoria antes de atender tráfico:

1. **Espera Activa de PostgreSQL:**  
   Ejecuta un script interno en Python con `psycopg` que intenta conectarse a la base de datos hasta 30 veces (1 segundo por intento) con timeout de 3 segundos. Si la base de datos no está lista, espera; si supera el límite, aborta con código de error 1.
2. **Bootstrap SQL y Migraciones Alembic:**
   Ejecuta `scripts/apply_migrations.py` y después `alembic upgrade head`; el head actual es `20261111_0002`.
3. **Lanzamiento de Servidor:**  
   Inicia Uvicorn en `0.0.0.0:8000` respetando la variable `UVICORN_RELOAD` (`true` para desarrollo con hot-reload).

---

## Comandos Operativos de Docker

```bash
# Levantar el entorno completo en segundo plano reconstruyendo imágenes
docker compose --env-file .env.docker up -d --build

# Ver logs en vivo de todos los servicios
docker compose --env-file .env.docker logs -f

# Ver logs específicos del backend
docker compose --env-file .env.docker logs -f backend

# Detener los contenedores preservando los datos de PostgreSQL
docker compose --env-file .env.docker down

# Detener los contenedores Y BORRAR todos los datos para empezar de cero
docker compose --env-file .env.docker down -v

# Ejecutar comandos de Alembic dentro del contenedor en ejecución
docker exec kosmo_backend alembic current
docker exec kosmo_backend alembic check
```

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento del Daemon de Codegen:**
   - *Amenaza:* Montar el socket del Docker host en el backend o exponer un daemon TCP sin autenticación permite controlar contenedores y escalar privilegios.
   - *Prevención:* dev e instalación usan un `codegen-daemon` DinD dedicado; backend/init montan solo su socket Unix (`/run/docker.sock`) y el runner no lo recibe. No se publica TCP. `CODEGEN_HOST_WORKSPACE_ROOT` es obligatorio para montar solo el workspace del proyecto.
2. **Secretos y Arranque:**
   - *Amenaza:* Fallbacks de JWT/ENCRYPTION_KEY o contraseñas por defecto.
   - *Prevención:* `install/compose.yaml` exige `JWT_SECRET_KEY`, `ENCRYPTION_KEY` y `POSTGRES_PASSWORD`; `validate_production_secrets()` se ejecuta al arrancar. El compose de desarrollo no debe reutilizarse como producción.
3. **Segmentación de Red (`kosmo_network`):**
   - *Amenaza:* Acceso directo no autenticado a la base de datos PostgreSQL desde redes públicas.
   - *Prevención:* Los servicios se intercomunican mediante la red bridge interna `kosmo_network`. En entornos de producción, el puerto `5432` de PostgreSQL no debe exponerse al host exterior (`ports:` restringido o eliminado), dejando el acceso exclusivo a los contenedores autorizados en la misma red interna.
