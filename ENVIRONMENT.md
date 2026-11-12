# Guía Definitiva de Variables de Entorno y Configuración — KOSMO SDD

Este documento centraliza la especificación técnica, reglas de arquitectura, perfiles de despliegue y el diccionario completo de variables de entorno para toda la plataforma **KOSMO**.

---

## 1. Estructura y Ubicación de Archivos `.env`

El proyecto utiliza variables desacopladas por servicio para garantizar el principio de menor privilegio y evitar fugas de secretos:

```text
SDD-PIIF-24-01/
├── .env.docker               # Variables consolidadas para Docker Compose
├── .env.docker.example       # Plantilla base para Docker Compose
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

### Perfil A: 100% Local y Autónomo (Sin Docker)
Ideal para desarrollo ágil en tu máquina sin dependencias externas:

* **`backend/.env`**:
  ```ini
  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db
  DATABASE_URL_SYNC=postgresql://postgres:postgres@localhost:5432/kosmo_db
  JWT_SECRET_KEY=tu-clave-secreta-jwt-de-al-menos-32-caracteres
  ENCRYPTION_KEY=tu-clave-fernet-generada
  CODEGEN_STRATEGY=local
  ```
* **`frontend/.env`**:
  ```ini
  VITE_BACKEND_URL=http://localhost:8000
  ```

---

### Perfil B: Contenedores con Docker Compose
Tanto la base de datos PostgreSQL como el backend y el frontend corren orquestados en Docker:

* Copiar plantilla en la raíz:
  ```bash
  cp .env.docker.example .env.docker
  ```
* Dentro de la red de Docker:
  * El host de la base de datos es el servicio `db:5432`.
  * `DATABASE_URL=postgresql+asyncpg://postgres:postgres@db:5432/kosmo_db`
  * `DATABASE_URL_SYNC=postgresql://postgres:postgres@db:5432/kosmo_db`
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
| `DATABASE_URL` | String | Sí | `postgresql+asyncpg://...` | Cadena **asíncrona** utilizada por FastAPI y SQLAlchemy AsyncEngine. |
| `DATABASE_URL_SYNC` | String | Sí | `postgresql://...` | Cadena **síncrona** requerida por Alembic, migraciones y subprocesos. |
| `JWT_SECRET_KEY` | Secret | Sí | `""` | Llave secreta HMAC para firmar y validar tokens (mínimo 32 caracteres). |
| `JWT_ALGORITHM` | String | No | `HS256` | Algoritmo criptográfico de tokens JWT. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Int | No | `60` | Duración del token de acceso (en minutos). |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Int | No | `7` | Duración del token de refresco (en días). |
| `ENCRYPTION_KEY` | Secret | Sí | `""` | Llave Fernet de 32 bytes en base64 para cifrar las API Keys de LLM (BYOK). |
| `GITHUB_CLIENT_ID` | String | Opcional | ID público compartido | Client ID público de la OAuth App de KOSMO para Device Flow. |
| `CODEGEN_STRATEGY` | String | No | `docker` | Estrategia de aislamiento: `'docker'`/`'container'` (Docker), `'local'` o `'cloud'`. |
| `CODEGEN_CONTAINER_IMAGE` | String | No | `kosmo-codegen-runner:latest` | Imagen Docker con Python, Node, Bun, uv y OpenCode CLI. |
| `CODEGEN_POSTGRES_IMAGE` | String | No | `postgres:16-alpine` | PostgreSQL efímero para validar migraciones y tests generados. |

> **Windows / macOS / Linux:** codegen and verification run inside Linux Docker
> containers. On Windows and macOS, use Docker Desktop with Linux containers
> enabled. The host only launches Docker; generated apps, Alembic, PostgreSQL
> verification and the runner image are Linux-based, so the same flow applies on
> all three host operating systems.
| `CODEGEN_CONTAINER_CPUS` | Float | No | `2.5` | Cuota máxima de núcleos asignados por contenedor de generación. |
| `CODEGEN_CONTAINER_MEMORY` | String | No | `2.5g` | Límite máximo de memoria física asignado por contenedor. |
| `GENERATED_CODE_ROOT` | Path | No | `generated_projects` | Carpeta en disco donde se generan los repositorios locales. |
| `CODEGEN_MAX_CONCURRENT` | Int | No | `5` | Límite de tareas de generación de código simultáneas en el servidor. |
| `CODEGEN_MAX_CONCURRENT_PER_USER` | Int | No | `2` | Límite de generaciones simultáneas por usuario; cada proyecto sigue limitado a una. |
| `CODEGEN_TIMEOUT_MINUTES` | Int | No | `45` | Tiempo límite antes de abortar una generación por timeout. |
| `OPENCODE_BINARY` | String | No | `opencode` | Binario o ruta de OpenCode CLI. |
| `CODEGEN_SKILLS_PATH` | Path | No | `""` | Ruta opcional de skills compartidas para OpenCode. |
| `CODEGEN_RETENTION` | String | No | `keep` | Retención del workspace generado: `keep` o `delete`. |
| `CODEGEN_SYNC_GITHUB` | Bool | No | `true` | Exige commit y push a GitHub al terminar la generación. |
| `CODEGEN_LEVEL` | String | No | `full` | Nivel de verificación: `static-pure`, `static-lint` o `full`. |
| `CODEGEN_STACK` | String | No | `fastapi-react` | Stack canónico del código generado. |
| `CODEGEN_COMMIT_MESSAGE_TEMPLATE` | String | No | Plantilla por defecto | Plantilla del mensaje de commit automático. |
| `CODEGEN_STRICT_SPEC_ORDER` | Bool | No | `true` | Exige completar las specs anteriores antes de avanzar. |
| `CODEGEN_LOCK_MODE` | String | No | `blocking` | Bloqueo de proyecto durante generación: `'blocking'`, `'read-only'`, `'free'`. |

---

### B. Frontend (`frontend/.env`)

| Variable | Tipo | Requerida | Propósito y Reglas |
| :--- | :---: | :---: | :--- |
| **`VITE_BACKEND_URL`** | URL | **Sí** | URL base del backend FastAPI (ej. `http://localhost:8000`). |

---

### C. Benchmarks de Estrés (`benchmarks/.env`)

| Variable | Tipo | Valor Común | Propósito |
| :--- | :---: | :---: | :--- |
| `BENCHMARK_PROVIDER` | String | `deepseek` | Proveedor del modelo para la evaluación de estrés. |
| `BENCHMARK_MODEL` | String | `deepseek-v4-flash` | Modelo de lenguaje de alta velocidad para benchmarks. |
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
