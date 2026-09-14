<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# SDD-PIIF-24-01

Plataforma web para diseñar software guiado por especificaciones. Permite que un usuario autenticado cree proyectos, los divida en *specs* y avance por las fases de discovery, roadmap, especificaciones, overview, requisitos, diseño y tareas con asistencia de modelos LLM.

## Cómo funciona

```text
React + TanStack Start ── sesión Supabase / JWT ──> FastAPI
        │                                            │
        │ <──── JSON y eventos SSE de progreso ──────┤
        │                                            │
        └──── Supabase Auth ──── JWT ────> Supabase (RLS, datos y documentos)
                                                     │
                                      claves cifradas por usuario
                                                     │
                                           OpenAI / Google / Anthropic /
                                           DeepSeek y, opcionalmente, GitHub
```

- El **frontend** (`frontend/`) usa React 19, TanStack Start/Router, React Query, Vite y Supabase JS. Mantiene la sesión del navegador y adjunta su JWT como `Authorization: Bearer ...` a la API.
- El **backend** (`backend/`) usa FastAPI. Valida el JWT con Supabase, ejecuta las operaciones en nombre del usuario para que se apliquen las políticas RLS y expone la API bajo `/api/v1`.
- Las fases de agentes se inician por `POST /api/v1/agents/projects/{project_id}/generate/stream`. La interfaz recibe progreso y evaluaciones por Server-Sent Events (SSE); documentos, specs, propuestas y configuraciones se persisten en Supabase.
- Las claves de proveedores LLM no se colocan en archivos de entorno del frontend: cada usuario las registra desde **Settings → API Keys**. El backend las cifra con `ENCRYPTION_KEY` antes de guardarlas.
- La integración con GitHub es opcional y utiliza la clave GitHub que el usuario registra en esa misma interfaz.

> **Alcance actual:** la aplicación tiene vistas y referencias históricas de generación de código, pero este checkout no contiene código fuente ni un router FastAPI activo para `backend/app/modules/code_agents`. Esta guía no promete un flujo de generación/despliegue de código.

## Requisitos

| Herramienta | Versión requerida | Uso |
| --- | --- | --- |
| Git | Cualquier versión reciente | Clonar el repositorio. |
| Python | **3.11 o superior** | Backend y herramientas de migración. |
| Bun | Versión estable actual | Dependencias, desarrollo y build del frontend. |
| Proyecto Supabase | Requerido | Auth, base de datos y políticas RLS. |
| API key de LLM | Requerida solo para generar/chat con agentes | Se registra en la UI tras iniciar sesión. |

---

## Inicio Rápido con Docker (Recomendado)

Si tienes **Docker** y **Docker Compose** instalados, puedes levantar todo el stack (PostgreSQL local, Backend FastAPI y Frontend TanStack/React) sin necesidad de instalar Python, PostgreSQL ni Bun en tu máquina host:

```bash
# 1. Clonar y entrar al repositorio
git clone <URL_DEL_REPOSITORIO>
cd SDD-PIIF-24-01

# 2. Configurar variables de entorno para Docker
cp .env.docker.example .env.docker

# 3. Iniciar todos los servicios
docker compose up -d --build
```

- **Frontend (Dev con HMR):** [http://localhost:5173](http://localhost:5173)
- **Backend API Docs (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
- **PostgreSQL Local:** `localhost:5432` (Base de datos: `kosmo_db`, usuario: `postgres`)

Para detener los servicios:
```bash
docker compose down
```

Para levantar el frontend empaquetado en modo producción con Nginx en el puerto 3000:
```bash
docker compose --profile prod up -d --build
```

---

## 1. Obtener el código (Instalación Manual)

```bash
git clone <URL_DEL_REPOSITORIO>
cd SDD-PIIF-24-01
```

> Sustituye `<URL_DEL_REPOSITORIO>` por la URL que entregue el equipo. Los comandos siguientes se ejecutan desde la raíz, salvo que se indique otra carpeta.

## 2. Instalar prerrequisitos

### Windows (PowerShell)

1. Instala [Git for Windows](https://git-scm.com/download/win).
2. Instala Python 3.11+ desde [python.org](https://www.python.org/downloads/) y selecciona **Add Python to PATH**.
3. Instala Bun:

   ```powershell
   powershell -c "irm bun.sh/install.ps1 | iex"
   ```

4. Cierra y abre PowerShell, luego verifica:

   ```powershell
   py --version
   bun --version
   git --version
   ```

### macOS (Terminal)

1. Instala las herramientas de línea de comandos de Xcode si aún no existen:

   ```bash
   xcode-select --install
   ```

2. Con [Homebrew](https://brew.sh/), instala Python y Bun:

   ```bash
   brew install python bun
   ```

3. Verifica la instalación:

   ```bash
   python3 --version
   bun --version
   git --version
   ```

### Linux (Ubuntu/Debian)

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl
curl -fsSL https://bun.sh/install | bash
```

Abre una terminal nueva (o carga el `PATH` indicado por el instalador de Bun) y verifica:

```bash
python3 --version
bun --version
git --version
```

En otras distribuciones, instala el equivalente de `git`, Python 3.11+, el módulo `venv`, `pip` y `curl`, y usa el mismo instalador oficial de Bun.

## 3. Configurar Supabase y variables de entorno

La aplicación necesita un proyecto Supabase accesible para ambos servicios. Cree o solicite acceso a un proyecto del equipo y tome sus valores desde **Project Settings → API** y la cadena de conexión de base de datos.

### 3.1 Crear los archivos `.env`

**Windows (PowerShell)**

```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

**macOS/Linux**

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

Los archivos `.env` son locales y no deben subirse al repositorio.

### 3.2 Completar `backend/.env`

Conserve `API_V1_PREFIX=/api/v1` y complete, como mínimo:

| Variable | Valor esperado |
| --- | --- |
| `SUPABASE_URL` | URL HTTPS del proyecto Supabase. |
| `SUPABASE_ANON_KEY` | Clave pública/anon del proyecto. |
| `SUPABASE_SERVICE_ROLE_KEY` | Clave de servicio; necesaria para rutas o tareas administrativas que la requieran. Nunca la exponga al frontend. |
| `ENCRYPTION_KEY` | Clave Fernet persistente para cifrar las API keys de los usuarios. |
| `BACKEND_CORS_ORIGINS` | Orígenes separados por coma que pueden llamar a la API local. |
| `DATABASE_URL` | Solo necesaria para aplicar las migraciones SQL. |

Después de instalar las dependencias del backend (paso 4), genere una clave Fernet si aún no tiene una:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

En Windows puede usar `py -c ...` en lugar de `python -c ...` si ese es su comando disponible.

Para el desarrollo local documentado, configure CORS así para admitir el puerto de desarrollo que usa el frontend y los puertos Vite habituales:

```dotenv
BACKEND_CORS_ORIGINS=http://localhost:8080,http://localhost:3000,http://localhost:5173
```

No cambie `ENCRYPTION_KEY` después de que existan claves LLM guardadas: las claves previamente cifradas no podrán descifrarse con una clave distinta.

### 3.3 Completar `frontend/.env`

Asigne valores del mismo proyecto Supabase a las variables existentes. Las mínimas para el navegador son:

```dotenv
VITE_SUPABASE_URL=https://<project-ref>.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=<publishable-or-anon-key>
VITE_BACKEND_URL=http://localhost:8000
```

Complete también `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_PROJECT_ID` y sus equivalentes `VITE_` que ya están en `.env.example`; algunas rutas de renderizado de servidor usan las variantes sin `VITE_` como respaldo. Las variables `VITE_*` se incluyen en el navegador, por lo que nunca deben contener una `SUPABASE_SERVICE_ROLE_KEY` ni otra credencial privada.

## 4. Instalar y arrancar el backend

Abra una primera terminal.

### Windows (PowerShell)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install "deepagents>=0.6.0" --no-deps
python -m uvicorn app.main:app --reload --port 8000
```

Si PowerShell bloquea la activación de un entorno creado por usted, ejecute una vez en esa sesión `Set-ExecutionPolicy -Scope Process Bypass` y vuelva a ejecutar el comando de activación.

### macOS/Linux

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install "deepagents>=0.6.0" --no-deps
python -m uvicorn app.main:app --reload --port 8000
```

`deepagents` se instala por separado y con `--no-deps` para no reemplazar las versiones fijadas por el backend. No omita ese paso: los módulos de agentes lo importan al iniciar la API.

La API debe quedar disponible en:

- Salud: <http://localhost:8000/health>
- Documentación interactiva: <http://localhost:8000/docs>

## 5. Aplicar migraciones a un proyecto Supabase nuevo

Este paso se realiza **una sola vez por base de datos de desarrollo** y requiere una `DATABASE_URL` válida en `backend/.env`.

Con el entorno virtual activo y desde `backend/`:

```bash
python scripts/apply_migrations.py
```

El script aplica en orden los archivos de `backend/migrations/` y registra cada uno en `private.app_migrations`, por lo que volver a ejecutarlo omite las ya aplicadas. Ejecútelo antes de registrar usuarios en una base nueva.

No ejecute automáticamente también `frontend/supabase/migrations/`: ese árbol contiene migraciones históricas de la integración frontend. Coordine cualquier uso de ambos historiales con el equipo para no crear fuentes de esquema divergentes.

## 6. Instalar y arrancar el frontend

Abra una **segunda** terminal desde la raíz del repositorio.

```bash
cd frontend
bun install
bun run dev
```

En este proyecto el servidor Vite/TanStack Start intenta usar `http://localhost:8080`. Abra la URL que imprima la terminal. Si el puerto está ocupado, libérelo o inicie Vite en un puerto alternativo y agregue ese origen a `BACKEND_CORS_ORIGINS` antes de usar las llamadas a la API.

## 7. Verificar la instalación

Con ambos procesos activos:

**Windows (PowerShell)**

```powershell
Invoke-RestMethod http://localhost:8000/health
```

**macOS/Linux**

```bash
curl http://localhost:8000/health
```

La respuesta esperada tiene esta forma:

```json
{"status":"ok","service":"KOSMO API"}
```

Después, abra el frontend, cree una cuenta o inicie sesión con un usuario del proyecto Supabase y cree un proyecto. Para probar una fase asistida, registre una clave válida de OpenAI, Google, Anthropic o DeepSeek desde **Settings → API Keys** y seleccione el proveedor/modelo en la configuración de agentes.

## Validación para desarrollo

Desde `frontend/`:

```bash
bun run lint
bun run build
```

Desde `backend/`, con el entorno activado:

```bash
python -m ruff format --check .
python -m ruff check .
```

El build frontend fue verificado localmente durante la elaboración de esta guía. Las pruebas de backend requieren el entorno de pruebas elegido por el equipo y no deben usar claves de proveedores reales.

## Problemas frecuentes

| Síntoma | Causa probable y solución |
| --- | --- |
| El frontend abre, pero las llamadas API fallan por CORS. | Añada el origen real del frontend a `BACKEND_CORS_ORIGINS`; para la configuración estándar incluya `http://localhost:8080`. Reinicie FastAPI. |
| El frontend dice que faltan variables Supabase. | Complete `VITE_SUPABASE_URL` y `VITE_SUPABASE_PUBLISHABLE_KEY` en `frontend/.env`, luego reinicie `bun run dev`. |
| El backend no inicia por configuración ausente. | Revise `SUPABASE_URL` y `SUPABASE_ANON_KEY` en `backend/.env`; Pydantic los exige al cargar la aplicación. |
| No se puede guardar una API key. | Configure una `ENCRYPTION_KEY` Fernet válida y estable en `backend/.env`; no use una clave distinta si ya existen claves guardadas. |
| Las tablas no existen o RLS deniega datos. | Compruebe `DATABASE_URL` y ejecute `python scripts/apply_migrations.py` contra el proyecto Supabase de desarrollo correcto. |
| `bun run dev` no puede abrir el puerto 8080. | Libere el puerto o inicie en otro; actualice CORS del backend con el nuevo origen. |

## Seguridad

- No suba `.env`, claves Supabase de servicio, `DATABASE_URL`, tokens GitHub ni API keys LLM.
- Las variables con prefijo `VITE_` son públicas para el navegador; solo use allí URL y clave publicable/anon de Supabase.
- Use un proyecto Supabase de desarrollo para clases, demostraciones y pruebas. No ejecute migraciones contra producción sin respaldo y autorización.
