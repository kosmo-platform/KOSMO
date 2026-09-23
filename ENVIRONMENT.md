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

### Perfil A: 100% Local y Autónomo (Sin Supabase, Sin Docker)
Ideal para desarrollo ágil en tu máquina sin dependencias externas:

* **`backend/.env`**:
  ```ini
  AUTH_PROVIDER=local
  DB_PROVIDER=postgres
  DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db
  DATABASE_URL_SYNC=postgresql://postgres:postgres@localhost:5432/kosmo_db
  JWT_SECRET_KEY=tu-clave-secreta-jwt-de-al-menos-32-caracteres
  ENCRYPTION_KEY=tu-clave-fernet-generada
  CODEGEN_STRATEGY=local
  ```
* **`frontend/.env`**:
  ```ini
  VITE_BACKEND_URL=http://localhost:8000
  VITE_AUTH_PROVIDER=local
  ```

---

### Perfil B: Contenedores con Docker Compose
Tanto la base de datos como el backend y el frontend corren orquestados en Docker:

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

### Perfil C: Nube Híbrida con Supabase Cloud
La base de datos y autenticación residen en Supabase, mientras que el backend corre local o en servidor:

* **`backend/.env`**:
  ```ini
  AUTH_PROVIDER=supabase
  DB_PROVIDER=supabase
  # Transaction Pooler de Supavisor (OBLIGATORIO puerto 6543):
  DATABASE_URL=postgresql+asyncpg://postgres.[REF]:[PASS]@aws-0-[REGION].pooler.supabase.com:6543/postgres
  DATABASE_URL_SYNC=postgresql://postgres.[REF]:[PASS]@aws-0-[REGION].pooler.supabase.com:6543/postgres
  SUPABASE_URL=https://[REF].supabase.co
  SUPABASE_ANON_KEY=[TU_ANON_KEY]
  SUPABASE_SERVICE_ROLE_KEY=[TU_SERVICE_ROLE_KEY]
  ENCRYPTION_KEY=tu-clave-fernet-generada
  ```
* **`frontend/.env`**:
  ```ini
  VITE_BACKEND_URL=http://localhost:8000
  VITE_AUTH_PROVIDER=supabase
  VITE_SUPABASE_URL=https://[REF].supabase.co
  VITE_SUPABASE_PUBLISHABLE_KEY=[TU_ANON_KEY]
  VITE_SUPABASE_PROJECT_ID=[REF]
  ```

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
| **`AUTH_PROVIDER`** | String | **Sí** | `local` | Proveedor de identidad: `'local'` (JWT nativo) o `'supabase'` (GoTrue). |
| **`DB_PROVIDER`** | String | **Sí** | `postgres` | Motor de BD: `'postgres'` (PostgreSQL estándar/Docker) o `'supabase'`. |
| **`DATABASE_URL`** | String | **Sí** | `postgresql+asyncpg://...` | Cadena **asíncrona** utilizada por FastAPI y SQLAlchemy AsyncEngine. |
| **`DATABASE_URL_SYNC`** | String | **Sí** | `postgresql://...` | Cadena **síncrona** requerida por Alembic, migraciones y subprocesos. |
| `JWT_SECRET_KEY` | Secret | Solo si `local` | `""` | Llave secreta HMAC para firmar y validar tokens (mínimo 32 caracteres). |
| `JWT_ALGORITHM` | String | No | `HS256` | Algoritmo criptográfico de tokens JWT. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Int | No | `60` | Duración del token de acceso (en minutos). |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Int | No | `7` | Duración del token de refresco (en días). |
| `SUPABASE_URL` | URL | Solo si `supabase` | `""` | URL del proyecto Supabase (`https://xxx.supabase.co`). |
| `SUPABASE_ANON_KEY` | Secret | Solo si `supabase` | `""` | Llave pública anónima de Supabase. |
| `SUPABASE_SERVICE_ROLE_KEY` | Secret | Opcional | `""` | Llave de superadministrador (bypassa RLS). Uso restringido a scripts. |
| **`ENCRYPTION_KEY`** | Secret | **Sí** | `""` | Llave Fernet de 32 bytes en base64 para cifrar las API Keys de LLM (BYOK). |
| `GITHUB_CLIENT_ID` | String | Opcional | `""` | Client ID de la GitHub OAuth App para vinculación de repos. |
| `GITHUB_CLIENT_SECRET` | Secret | Opcional | `""` | Client Secret de la GitHub OAuth App. |
| `CODEGEN_STRATEGY` | String | No | `container` | Estrategia de aislamiento: `'container'` (Docker), `'local'`, o `'cloud'`. |
| `CODEGEN_CONTAINER_IMAGE` | String | No | `kosmo-codegen-runner:latest` | Imagen Docker con Python, Node, Bun, uv y OpenCode CLI. |
| `CODEGEN_CONTAINER_CPUS` | Float | No | `2.0` | Cuota máxima de núcleos asignados por contenedor de generación. |
| `CODEGEN_CONTAINER_MEMORY` | String | No | `4g` | Límite máximo de memoria física asignado por contenedor. |
| `GENERATED_CODE_ROOT` | Path | No | `generated_projects` | Carpeta en disco donde se generan los repositorios locales. |
| `CODEGEN_MAX_CONCURRENT` | Int | No | `3` | Límite de tareas de generación de código simultáneas en el servidor. |
| `CODEGEN_TIMEOUT_MINUTES` | Int | No | `45` | Tiempo límite antes de abortar una generación por timeout. |
| `CODEGEN_LOCK_MODE` | String | No | `blocking` | Bloqueo de proyecto durante generación: `'blocking'`, `'read-only'`, `'free'`. |

---

### B. Frontend (`frontend/.env`)

| Variable | Tipo | Requerida | Propósito y Reglas |
| :--- | :---: | :---: | :--- |
| **`VITE_BACKEND_URL`** | URL | **Sí** | URL base del backend FastAPI (ej. `http://localhost:8000`). |
| **`VITE_AUTH_PROVIDER`** | String | **Sí** | Modo de autenticación: `'local'` o `'supabase'`. Debe coincidir con el backend. |
| `VITE_SUPABASE_URL` | URL | Solo si `supabase` | URL pública de Supabase requerida por el SDK `@supabase/supabase-js`. |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | String | Solo si `supabase` | Llave anónima o publicable de Supabase. |
| `VITE_SUPABASE_PROJECT_ID` | String | Solo si `supabase` | ID de referencia del proyecto en Supabase. |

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

### 4. Puerto de Supabase: `6543` (Pooler) vs `5432` (Directo)
* Supabase en la nube tiene un límite estricto de conexiones directas (puerto 5432).
* Si configuras `DB_PROVIDER=supabase`, conecta siempre al **Transaction Pooler de Supavisor en el puerto 6543** con `statement_cache_size=0` para evitar agotar las conexiones disponibles.

### 5. Generación de Secretos Seguros para JWT
Genera un secreto criptográfico de 32 bytes para `JWT_SECRET_KEY`:
```bash
# En Linux / Mac / Git Bash / PowerShell:
openssl rand -hex 32
```
