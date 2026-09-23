# Infraestructura y Contenedores — Guía para agentes (`docker/`)

## Responsabilidad

Este directorio documenta y alberga los recursos de infraestructura, scripts de inicialización y orquestación multi-contenedor para KOSMO mediante **Docker Compose**.

---

## Topología de Servicios

El archivo central `docker-compose.yml` en la raíz del proyecto define 3 servicios principales en desarrollo y 1 opcional en producción:

| Servicio | Contenedor | Imagen Base / Build | Puerto Anfitrión | Propósito |
|---|---|---|---|---|
| **`db`** | `kosmo_db` | `postgres:16-alpine` | `5432:5432` | Base de datos relacional PostgreSQL con extensiones `pgcrypto` y esquema persistente. |
| **`backend`** | `kosmo_backend` | `Dockerfile` (`python:3.12-slim`) | `8000:8000` | API FastAPI con Uvicorn en modo `--reload` y volumen montado `./backend:/app`. |
| **`frontend`** | `kosmo_frontend` | `Dockerfile` (`oven/bun:1-alpine`, target `dev`) | `5173:5173` | Vite dev server con recarga en caliente (HMR) y volumen montado `./frontend:/app`. |
| **`frontend-prod`** | `kosmo_frontend_prod` | `Dockerfile` (`nginx:alpine`, target `prod`) | `3000:80` | Servidor Nginx estático optimizado (activable con `--profile prod`). |

---

## Redes y Volúmenes Persistentes

- **Red Interna (`kosmo_network`):**  
  Permite comunicación por DNS interno entre contenedores (por ejemplo, el backend se conecta a la base de datos mediante el hostname `db:5432`).
- **Volúmenes Persistentes:**
  - `postgres_data`: Garantiza la persistencia física de los datos de PostgreSQL entre reinicios de contenedores (`/var/lib/postgresql/data`).
  - `kosmo_workspaces`: Almacena el código de proyectos generados por el motor `opencode` en `/app/generated_projects`.

---

## Secuencia de Arranque del Backend (`backend/entrypoint.sh`)

Al iniciar el contenedor `kosmo_backend`, `entrypoint.sh` ejecuta la siguiente secuencia obligatoria antes de atender tráfico:

1. **Espera Activa de PostgreSQL:**  
   Ejecuta un script interno en Python con `psycopg` que intenta conectarse a la base de datos hasta 30 veces (1 segundo por intento) con timeout de 3 segundos. Si la base de datos no está lista, espera; si supera el límite, aborta con código de error 1.
2. **Aplicación Automática de Migraciones con Alembic:**  
   Ejecuta `alembic upgrade head` para sincronizar el esquema con los últimos modelos definidos en SQLAlchemy.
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

1. **Aislamiento de Contenedores y Prevención de Breakout:**
   - *Amenaza:* El montaje del socket Unix de Docker del host (`/var/run/docker.sock`) dentro del contenedor backend otorga privilegios equivalentes a root en la máquina anfitriona, permitiendo a cualquier proceso dentro del contenedor controlar el daemon de Docker.
   - *Prevención:* En `docker-compose.yml` se eliminó el montaje de `/var/run/docker.sock`. El backend se ejecuta de forma confinada sin capacidades de administración sobre el motor de contenedores del anfitrión.
2. **Eliminación de Secretos Inseguros por Defecto:**
   - *Amenaza:* Despliegues que utilicen fallbacks embebidos en el archivo compose (como claves `ENCRYPTION_KEY` públicas compartidas en repositorios).
   - *Prevención:* `docker-compose.yml` exige que las variables críticas provengan del archivo de entorno `.env.docker` (`ENCRYPTION_KEY: ${ENCRYPTION_KEY}`), sin valores predeterminados hardcodeados en el manifiesto.
3. **Segmentación de Red (`kosmo_network`):**
   - *Amenaza:* Acceso directo no autenticado a la base de datos PostgreSQL desde redes públicas.
   - *Prevención:* Los servicios se intercomunican mediante la red bridge interna `kosmo_network`. En entornos de producción, el puerto `5432` de PostgreSQL no debe exponerse al host exterior (`ports:` restringido o eliminado), dejando el acceso exclusivo a los contenedores autorizados en la misma red interna.
