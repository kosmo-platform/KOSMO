<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# SDD-PIIF-24-01 — Plataforma KOSMO

Plataforma web para **Desarrollo de Software Guiado por Especificaciones (Spec-Driven Development — SDD)**. Permite que un usuario autenticado cree proyectos de software full-stack, los descomponga en *specs* modulares y avance de forma guiada y determinista a través de las fases de **Discovery, Roadmap, Especificaciones, Overview, Requisitos (EARS), Diseño de Arquitectura (UML y Árbol de Directorios), Tareas** y **Generación Aislada de Código** con asistencia de modelos LLM multi-proveedor (OpenAI, Anthropic, Google Gemini, DeepSeek).

---

## Arquitectura y Flujo del Sistema

```text
React 19 + TanStack Start/Router ── JWT / Sesión ──> FastAPI (SQLAlchemy 2.0 ORM)
         │                                                      │
         │ <──── Progreso SSE en tiempo real y Telemetría ──────┤
         │                                                      │
         └──── Auth (JWT Local o Supabase) ────────────> PostgreSQL (Local o Supabase)
                                                                │
                                                Claves BYOK cifradas por usuario (Fernet)
                                                                │
                                            OpenAI / Google / Anthropic / DeepSeek
                                                                │
                                                Docker ContainerStrategy
                                                                │
                                            kosmo-codegen-runner:latest
                                            (OpenCode CLI, Python 3.12, Node 22, Bun, uv)
```

- **Frontend (`frontend/`)**: Construido con React 19, TanStack Router/Start, React Query, Vite y Tailwind/Vanilla CSS. Soporta tanto autenticación nativa JWT local como Supabase Auth.
- **Backend (`backend/`)**: Construido con FastAPI y SQLAlchemy 2.0 ORM con patrón Repository. Expone endpoints REST y Server-Sent Events (SSE) bajo `/api/v1`.
- **Persistencia y Autenticación Agnóstica**: Funciona tanto en modo 100% autónomo y local con **PostgreSQL nativo + JWT propio con Bcrypt**, como con **Supabase Cloud con Row-Level Security (RLS)**.
- **Pipeline de Especificaciones**: Flujo determinista de un solo turno (*single-turn*) para generación de documentos con Fast-Path mecánico de 0 ms.
- **Motor de Generación de Código (`backend/app/modules/codegen/`)**: Ejecución multi-estrategia que soporta `ContainerStrategy` (contenedores Docker efímeros con límites cgroups de CPU/RAM) y `LocalStrategy` (subproceso del sistema), con orden topológico estricto (`CODEGEN_STRICT_SPEC_ORDER`) y acumulación incremental de código.

---

## Modos de Instalación Disponibles

Para usuarios finales y evaluación en Windows, macOS, Linux o Kali, utiliza el
**[paquete de instalación con imágenes publicadas](install/README.md)**. Incluye
scripts de inicio y actualización, configuración privada automática y persistencia
en volúmenes. El **[plan de entrega continua](docker/DELIVERY.md)** explica cómo
publicar las imágenes y crear el ZIP. El **[guion del video](install/VIDEO.md)**
acompaña el manual. Las opciones siguientes corresponden al entorno de desarrollo.

KOSMO ofrece **4 formas de instalación** según tu entorno y preferencias:

| Modo | ¿Requiere Docker? | ¿Requiere Supabase? | Ideal para |
|---|:---:|:---:|---|
| **1. Docker Compose Completo** | Sí | No | Inicio rápido con 1 solo comando, sin instalar Python ni Bun en el host. |
| **2. 100% Local Nativo** | **No** | **No** | Desarrollo local soberano, sin virtualización ni dependencias de nube. |
| **3. Híbrido (BD en Docker + App Local)** | Sí (solo BD) | No | Edición rápida con hot-reload sin instalar el servicio de PostgreSQL en el SO. |
| **4. Supabase Cloud Gestionado** | Opcional | Sí | Despliegue en la nube o equipos con infraestructura Supabase existente. |

---

## Opción 1: Inicio Rápido con Docker Compose (Recomendado)

Si tienes **Docker** y **Docker Compose** instalados, puedes levantar todo el stack (PostgreSQL local, Backend FastAPI y Frontend Vite) sin necesidad de instalar Python, PostgreSQL ni Bun en tu máquina anfitriona:

```bash
# 1. Clonar y entrar al repositorio
git clone <URL_DEL_REPOSITORIO>
cd SDD-PIIF-24-01

# 2. Configurar variables de entorno para Docker
cp .env.docker.example .env.docker

# 3. Iniciar todos los servicios
docker compose up -d --build
```

### Puntos de Acceso:
- **Frontend (Dev con HMR):** [http://localhost:5173](http://localhost:5173)
- **Backend API Docs (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
- **Salud del API:** [http://localhost:8000/health](http://localhost:8000/health)
- **PostgreSQL Local:** `localhost:5432` (BD: `kosmo_db`, usuario: `postgres`, contraseña: `postgres`)

Para detener los servicios:
```bash
docker compose down
```

Para levantar el frontend empaquetado en modo producción con Nginx en el puerto 3000:
```bash
docker compose --profile prod up -d --build
```

---

## Opción 2: Instalación 100% Local (Sin Docker y Sin Supabase)

Puedes instalar y ejecutar absolutamente todo en tu máquina local **sin utilizar Docker y sin ninguna cuenta de Supabase**. 

### 1. Prerrequisitos en el Host
- **Git**: Versión reciente.
- **Python**: **3.11 o superior** (3.12 recomendado) con `pip` y `venv`.
- **Bun**: Versión estable actual (`https://bun.sh`).
- **PostgreSQL**: Servidor PostgreSQL 15+ instalado directamente en tu sistema operativo (ej. instalador oficial para Windows, `brew install postgresql` en macOS, o `sudo apt install postgresql` en Linux).

### 2. Crear la Base de Datos Local
Asegúrate de que el servicio de PostgreSQL esté iniciado y crea una base de datos llamada `kosmo_db`:

**Windows (cmd / PowerShell con psql):**
```powershell
psql -U postgres -c "CREATE DATABASE kosmo_db;"
```

**Linux / macOS:**
```bash
sudo -u postgres createdb kosmo_db
```

### 3. Configurar los Archivos `.env`
Copia los ejemplos en `backend/` y `frontend/`:

**Windows (PowerShell):**
```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

**macOS / Linux:**
```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

#### En `backend/.env` (Configuración 100% Local):
```dotenv
AUTH_PROVIDER=local
DB_PROVIDER=postgres
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db
DATABASE_URL_SYNC=postgresql://postgres:postgres@localhost:5432/kosmo_db
JWT_SECRET_KEY=tu-clave-secreta-jwt-de-al-menos-32-caracteres-aleatorios
BACKEND_CORS_ORIGINS=http://localhost:3000,http://localhost:5173,http://localhost:8080
CODEGEN_STRATEGY=local
```

Genera tu clave de cifrado Fernet para las API keys de los usuarios:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Y asígnala a:
```dotenv
ENCRYPTION_KEY=<clave_generada>
```

*(Nota: En modo local, las variables `SUPABASE_URL`, `SUPABASE_ANON_KEY` y `SUPABASE_SERVICE_ROLE_KEY` pueden dejarse vacías).*

#### En `frontend/.env` (Configuración 100% Local):
```dotenv
VITE_BACKEND_URL=http://localhost:8000
VITE_AUTH_PROVIDER=local
```
*(No requiere ninguna variable de Supabase).*

### 4. Instalar y Levantar el Backend
En una primera terminal:

**Windows (PowerShell):**
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 5. Aplicar las Migraciones de Base de Datos
Con el entorno virtual activado y desde `backend/`:
```bash
python scripts/apply_migrations.py
```
*(Crea automáticamente el esquema `private`, tablas de usuarios, proyectos, specs, documentos y auditorías).*

### 6. Iniciar el Servidor Backend
```bash
python -m uvicorn app.main:app --reload --port 8000
```
Verifica la salud en: <http://localhost:8000/health>

### 7. Instalar y Levantar el Frontend
En una segunda terminal:
```bash
cd frontend
bun install
bun run dev
```
Abre en tu navegador la URL que indique Vite (por defecto [http://localhost:5173](http://localhost:5173)).
¡Listo! Puedes registrar un nuevo usuario desde la pantalla de login directamente en tu PostgreSQL local con JWT.

---

## Opción 3: Modo Híbrido (BD en Docker + Backend y Frontend Locales)

Si deseas la velocidad de desarrollo local en Python y Bun sin instalar el motor de PostgreSQL en tu sistema operativo:

1. Levanta únicamente PostgreSQL en un contenedor Docker ligero:
   ```bash
   docker run -d --name kosmo-postgres -p 5432:5432 -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=kosmo_db postgres:16-alpine
   ```
2. Sigue los pasos de la **Opción 2** para backend y frontend con `DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db`.

---

## Opción 4: Modo Cloud Gestionado con Supabase

Si tu equipo utiliza la nube de Supabase para autenticación y base de datos con políticas RLS:

1. En `backend/.env`:
   ```dotenv
   AUTH_PROVIDER=supabase
   DB_PROVIDER=supabase
   SUPABASE_URL=https://<tu-proyecto>.supabase.co
   SUPABASE_ANON_KEY=<tu-clave-anon>
   SUPABASE_SERVICE_ROLE_KEY=<tu-service-role-key>
   DATABASE_URL=postgresql+asyncpg://postgres.<ref>:<password>@aws-0-region.pooler.supabase.com:6543/postgres
   DATABASE_URL_SYNC=postgresql://postgres.<ref>:<password>@aws-0-region.pooler.supabase.com:6543/postgres
   ```
2. En `frontend/.env`:
   ```dotenv
   VITE_AUTH_PROVIDER=supabase
   VITE_SUPABASE_URL=https://<tu-proyecto>.supabase.co
   VITE_SUPABASE_PUBLISHABLE_KEY=<tu-clave-anon>
   VITE_BACKEND_URL=http://localhost:8000
   ```
3. Aplica las migraciones contra tu proyecto Supabase:
   ```bash
   cd backend
   python scripts/apply_migrations.py
   ```

---

## Registro de API Keys de LLM (BYOK)

Para que los agentes de KOSMO puedan generar documentos y código:
1. Inicia sesión en la plataforma (modo local o Supabase).
2. Ve a **Settings → API Keys**.
3. Registra tu clave de API de **OpenAI, Google Gemini, Anthropic o DeepSeek**.
4. El backend las almacena cifradas con `ENCRYPTION_KEY`. No pongas claves de LLM en los archivos `.env`.

---

## Validación de Calidad para Desarrollo

**Frontend:**
```bash
cd frontend
bun run lint
bun run build
```

**Backend (con entorno virtual activo):**
```bash
cd backend
python -m ruff format --check .
python -m ruff check .
pytest
```

---

## Problemas Frecuentes

| Síntoma | Causa y Solución |
|---|---|
| **Error de CORS en el navegador** | Añade el origen del frontend (ej. `http://localhost:5173` o `http://localhost:8080`) a `BACKEND_CORS_ORIGINS` en `backend/.env` y reinicia FastAPI. |
| **Error `DATABASE_URL is required`** | Asegúrate de configurar `DATABASE_URL` y `DATABASE_URL_SYNC` en `backend/.env`. |
| **No se pueden guardar las API keys** | Configura una clave Fernet válida y estable en `ENCRYPTION_KEY` dentro de `backend/.env`. |
| **Fallo al conectar a PostgreSQL local** | Verifica que el servicio de PostgreSQL esté corriendo en el puerto 5432 y que la base de datos `kosmo_db` haya sido creada. |
| **Error `opencode` no encontrado (Codegen)** | Si usas `CODEGEN_STRATEGY=local`, instala `opencode` en el sistema o cambia a `CODEGEN_STRATEGY=container` para ejecutarlo encapsulado en Docker. |
