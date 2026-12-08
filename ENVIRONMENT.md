# Guía Definitiva de Variables de Entorno y Configuración — KOSMO SDD

Este documento centraliza la especificación técnica, reglas de arquitectura, perfiles de despliegue y el diccionario completo de variables de entorno para toda la plataforma **KOSMO**.

---

## 1. Estructura y Ubicación de Archivos `.env`

El proyecto utiliza variables desacopladas por servicio para garantizar el principio de menor privilegio y evitar fugas de secretos:

```text
KOSMO/
├── .env.docker               # Variables consolidadas para Docker Compose (generado por prepare.py)
├── .env.docker.example       # Plantilla base para Docker Compose
├── prepare.py                # Asistente que crea .env.docker, backend/.env y frontend/.env con secretos válidos
├── ENVIRONMENT.md            # Esta guía de referencia
├── backend/
│   ├── .env                  # Variables del servidor FastAPI + SQLAlchemy (IGNORADO EN GIT)
│   └── .env.example          # Plantilla oficial del Backend
├── frontend/
│   ├── .env                  # Variables del cliente React + Vite (IGNORADO EN GIT)
│   └── .env.example          # Plantilla oficial del Frontend
└── benchmarks/
    ├── .env                  # Variables para tests de estrés y runners Docker
    └── .env.example          # Plantilla oficial de Benchmarks
```

> [!WARNING]
> **Nunca coloques un único `.env` en la raíz del proyecto para desarrollo local nativo.** El backend y el frontend corren en entornos de ejecución distintos (Python vs Navegador/Node) y requieren configurarse en sus respectivas subcarpetas (`backend/.env` y `frontend/.env`).

---

## 2. Perfiles Canónicos de Despliegue (Recetas Rápidas)

### Perfil A: 100% Local y Autónomo (Backend/Frontend en Host)
Ejecuta primero `python prepare.py` en la raíz (crea `backend/.env` y `frontend/.env` con claves seguras). Si lo configuras manualmente:

* **`backend/.env`**:
  ```ini
  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db
  DATABASE_URL_SYNC=postgresql://postgres:postgres@localhost:5432/kosmo_db
  JWT_SECRET_KEY=tu-clave-secreta-jwt-de-al-menos-32-caracteres
  ENCRYPTION_KEY=tu-clave-fernet-generada
  CODEGEN_STRATEGY=local   # o "container" si tienes Docker corriendo en el equipo
  ```
* **`frontend/.env`**:
  ```ini
  VITE_BACKEND_URL=http://localhost:8000
  ```

---

### Perfil B: Contenedores con Docker Compose
Tanto PostgreSQL como el backend, el frontend y `codegen-daemon` (`docker:29-dind`) corren orquestados en Docker:

* Generar `.env.docker` en la raíz con secretos seguros mediante:
  ```bash
  python prepare.py
  docker compose --env-file .env.docker up -d --build
  ```
* Dentro de la red `kosmo_network` de Docker:
  * El host de la base de datos es el servicio `db:5432`.
  * `DATABASE_URL=postgresql+asyncpg://postgres:${POSTGRES_PASSWORD}@db:5432/kosmo_db`
  * `DATABASE_URL_SYNC=postgresql://postgres:${POSTGRES_PASSWORD}@db:5432/kosmo_db`
  * El puerto `5432` queda expuesto hacia tu máquina local (`localhost:5432`).

---

## 3. Diccionario Exhaustivo de Variables

### A. Backend (`backend/.env`)

| Variable | Tipo | Requerida | Valor por Defecto | Propósito y Reglas |
| :--- | :---: | :---: | :--- | :--- |
| `APP_NAME` | String | No | `KOSMO API` | Nombre descriptivo de la API FastAPI. |
| `APP_ENV` | String | No | `development` | Entorno: `development`, `production`, `test`. |
| `API_V1_PREFIX` | String | No | `/api/v1` | Prefijo global para las rutas REST de la API. |
| `BACKEND_CORS_ORIGINS` | String | Sí | `http://localhost:3000,...` | URLs permitidas separadas por coma para peticiones de navegadores. |
| `UVICORN_RELOAD` | Bool | No | `true` | Habilita recarga automática al modificar código Python. |
| `TRUSTED_PROXY_IPS` | String | No | `""` | IPs/CIDRs de proxies confiables para leer `X-Forwarded-For` en rate limiting. |
| `DATABASE_URL` | String | Sí | `postgresql+asyncpg://...` | Cadena **asíncrona** utilizada por FastAPI y SQLAlchemy AsyncEngine. |
| `DATABASE_URL_SYNC` | String | Sí | `postgresql://...` | Cadena **síncrona** requerida por Alembic, migraciones y subprocesos. |
| `JWT_SECRET_KEY` | Secret | Sí | `""` | Llave secreta HMAC para firmar y validar tokens (mínimo 32 caracteres). |
| `JWT_ALGORITHM` | String | No | `HS256` | Algoritmo criptográfico de tokens JWT. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Int | No | `60` | Duración del token de acceso (en minutos). |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Int | No | `7` | Duración del token de refresco (en días). |
| `ENCRYPTION_KEY` | Secret | Sí | `""` | Llave Fernet de 32 bytes en base64 para cifrar las API Keys de LLM (BYOK). |
| `GITHUB_CLIENT_ID` | String | Opcional | Vacío | Client ID público de la OAuth App de KOSMO para Device Flow. Es necesario para conectar nuevas cuentas de GitHub. |
| `CODEGEN_STRATEGY` | String | No | `docker` | Estrategia de aislamiento: `'docker'`/`'container'` (Docker), `'local'` o `'cloud'`. |
| `CODEGEN_CONTAINER_IMAGE` | String | No | `kosmo-codegen-runner:latest` | Imagen Docker con Python, Node, Bun, uv y OpenCode CLI. |
| `CODEGEN_DB_ENGINE` | String | No | `sqlite` | Motor de BD para el código generado (`sqlite` por defecto para Render Free multi-proyecto; `postgres` opt-in). |
| `CODEGEN_POSTGRES_IMAGE` | String | No | `postgres:16-alpine` | PostgreSQL efímero para validar migraciones y tests generados (solo aplica si `CODEGEN_DB_ENGINE=postgres`). |

> **Windows / macOS / Linux:** codegen and verification run inside Linux Docker
> containers. On Windows and macOS, use Docker Desktop with Linux containers
> enabled. The host only launches Docker; generated apps, Alembic, PostgreSQL
> verification and the runner image are Linux-based, so the same flow applies on
> all three host operating systems.
| `CODEGEN_CONTAINER_CPUS` | Float | No | `2.5` | Cuota máxima de núcleos asignados por contenedor de generación. |
| `CODEGEN_CONTAINER_MEMORY` | String | No | `2.5g` | Límite máximo de memoria física asignado por contenedor. |
| `CODEGEN_POSTGRES_CPUS` | Float | No | `1.0` | Cuota de núcleos asignada al contenedor efímero `PostgresSandbox` (solo si `CODEGEN_DB_ENGINE=postgres`). |
| `CODEGEN_POSTGRES_MEMORY` | String | No | `768m` | Límite de memoria asignado al contenedor efímero `PostgresSandbox` (solo si `CODEGEN_DB_ENGINE=postgres`). |
| `CODEGEN_PKG_CACHE_VOLUME` | String | No | `""` (`kosmo_pkg_cache` en Compose) | Nombre del volumen Docker compartido montado en `/kosmo-cache` para reutilizar wheels de Python (`uv`/`pip`) y paquetes de Bun/npm entre corridas. |
| `GENERATED_CODE_ROOT` | Path | No | `generated_projects` | Carpeta en disco donde se generan los repositorios locales. |
| `CODEGEN_MAX_CONCURRENT` | Int | No | `5` | Límite de tareas de generación de código simultáneas en el servidor. |
| `CODEGEN_MAX_CONCURRENT_PER_USER` | Int | No | `2` | Límite de generaciones simultáneas por usuario; cada proyecto sigue limitado a una. |
| `CODEGEN_MAX_REMEDIATION_ATTEMPTS` | Int | No | `2` | Máximo de rondas de autocorrección en caliente sobre el contenedor persistente antes de entregar con advertencias. |
| `CODEGEN_TIMEOUT_MINUTES` | Int | No | `45` | Tiempo límite antes de abortar una generación por timeout. |
| `OPENCODE_BINARY` | String | No | `opencode` | Binario o ruta de OpenCode CLI. |
| `CODEGEN_SKILLS_PATH` | Path | No | `""` | Ruta opcional de skills compartidas para OpenCode. |
| `CODEGEN_RETENTION` | String | No | `delete` | Retención del workspace (`delete` en config/Docker tras push; `keep` recomendado en local). |
| `CODEGEN_SYNC_GITHUB` | Bool | No | `true` | Exige commit y push a GitHub al terminar la generación (`false` en `backend/.env.example` local). |
| `CODEGEN_LEVEL` | String | No | `full` | Nivel de verificación: `static-pure`, `static-lint` o `full`. |
| `CODEGEN_STACK` | String | No | `fastapi-react` | Stack canónico del código generado. |
| `CODEGEN_COMMIT_MESSAGE_TEMPLATE` | String | No | Plantilla por defecto | Plantilla del mensaje de commit automático. |
| `CODEGEN_STRICT_SPEC_ORDER` | Bool | No | `true` | Exige completar las specs anteriores antes de avanzar. |
| `CODEGEN_LOCK_MODE` | String | No | `blocking` | Bloqueo de proyecto durante generación: `'blocking'`, `'read-only'`, `'free'`. |
| `PRICING_SYNC_ENABLED` | Bool | No | `true` | Habilita sincronización en segundo plano de tarifas desde `models.dev` con caché L1/L2. |
| `PRICING_CACHE_TTL_SECONDS` | Int | No | `43200` | Vigencia (en segundos, 12h) de la caché de precios antes de consultar `ETag` remoto. |
| `PRICING_REQUEST_TIMEOUT_SECONDS` | Float | No | `10.0` | Timeout HTTP al consultar el catálogo remoto de tarifas. |
| `PRICING_MODELS_DEV_URL` | String | No | `https://models.dev/api.json` | Endpoint HTTPS de origen de tarifas y capacidades dinámicas (`models.dev`). |
| `KOSMO_IN_CONTAINER` | Bool | No | `false` | Activar (`true`) cuando el backend corre dentro de Docker (DooD). |
| `CODEGEN_HOST_WORKSPACE_ROOT` | Path | Solo DooD | `""` | Ruta en el host/DinD donde viven los workspaces; obligatorio en DooD. |

---

### B. Frontend (`frontend/.env`)

| Variable | Tipo | Requerida | Propósito y Reglas |
| :--- | :---: | :---: | :--- |
| **`VITE_BACKEND_URL`** | URL | **Sí** | URL base del backend FastAPI (ej. `http://localhost:8000`). |
| `VITE_KOSMO_REPOSITORY` | String | Opcional | Repositorio en formato `PROPIETARIO/KOSMO` para el enlace de «Acerca de». GitHub Actions lo define al construir la imagen de entrega. |

---

### C. Benchmarks de Estrés (`benchmarks/.env`)

| Variable | Tipo | Valor Común | Propósito |
| :--- | :---: | :---: | :--- |
| `BENCHMARK_PROVIDER` | String | `deepseek` | Proveedor del modelo para la evaluación de estrés. |
| `BENCHMARK_MODEL` | String | `deepseek-chat` | Modelo de lenguaje para benchmarks (`benchmarks/.env.example`). |
| `DEEPSEEK_API_KEY` | Secret | `sk-...` | Llave de API activa para invocar el LLM durante el benchmark. |
| `DOCKER_CONTAINER_CPUS` | Float | `2.0` | Cuota de CPU asignada a cada runner en el benchmark. |
| `DOCKER_CONTAINER_MEMORY` | String | `1g` | Límite estricto de RAM por runner (crucial para ejecutar 10 a 15 a la vez). |
| `BENCHMARK_WORKSPACES_DIR` | Path | `/tmp/kosmo_benchmarks` | Directorio temporal para los proyectos generados en la prueba. |

---

## 4. Reglas Críticas de Ingeniería (Gotchas)

### 1. El Prefijo Obligatorio `VITE_` en el Frontend
* Vite procesa el código del frontend estáticamente antes de servirlo al navegador.
* **Solo las variables que comienzan con `VITE_` son expuestas al código del cliente.**
* Si defines `BACKEND_URL=http://localhost:8000`, en el navegador `import.meta.env.BACKEND_URL` será `undefined`. Debes escribir `VITE_BACKEND_URL`.

### 2. La Regla de Oro de `ENCRYPTION_KEY`
* KOSMO utiliza el estándar **Fernet (AES-128-CBC + HMAC-SHA256)** para proteger las API keys de OpenAI, Anthropic, Gemini y DeepSeek en la base de datos.
* Si pierdes o regeneras esta clave en un entorno con usuarios registrados, **el backend no podrá descifrar las claves y todas las llamadas a agentes fallarán**.
* Genera tu clave una sola vez y respalda su valor con:
  ```bash
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```

### 3. Doble Driver de SQLAlchemy: `DATABASE_URL` vs `DATABASE_URL_SYNC`
* FastAPI utiliza programación asíncrona no bloqueante con `asyncpg` (`postgresql+asyncpg://...`).
* Alembic (migraciones) y scripts de terminal corren de forma sincrónica con `psycopg` (`postgresql://...`).
* Mantén ambas URLs apuntando a la misma base de datos, cambiando únicamente el esquema del driver.

### 4. Generación de Secretos Seguros para JWT
Genera un secreto criptográfico de 32 bytes para `JWT_SECRET_KEY`:
```bash
# En Linux / Mac / Git Bash / PowerShell:
openssl rand -hex 32
```
