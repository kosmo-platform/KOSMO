<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# KOSMO — Plataforma de Desarrollo Guiada por Especificaciones (SDD)

KOSMO es una plataforma web para diseñar software modular (**Proyecto:** Brief, Roadmap, Specs; **Por Spec:** Visión, Requisitos, Código — con diseño arquitectónico, tareas y contrato técnico generados en segundo plano) y construir aplicaciones full-stack funcionales con asistencia de Inteligencia Artificial (OpenAI, Anthropic, Google Gemini, DeepSeek).

```mermaid
flowchart LR
    subgraph SDD["Flujo SDD (Citizen Developer)"]
        P["Proyecto: Brief -> Roadmap -> Specs"] --> S["Por Spec: Vision -> Requisitos"]
        S --> H["Headless: Technical Contract + Tasks + Context"]
    end
    subgraph CG["Codegen (Contenedor Persistente + SQLite default / Postgres opt-in)"]
        H --> OC["OpenCode Runner (.kosmo/check.py + pytest de la spec + build)"]
        OC --> K["KOSMO Sella (render.yaml, Dockerfile) + Alembic (SqliteSandbox / kosmo_verify) + smoke + E2E"]
        K -->|"Hasta 2 remediaciones en caliente"| OC
        K -->|"Entrega sin bloqueo (+ warnings)"| GH["GitHub -> Render"]
    end
```

---

## Elige tu Método de Instalación

| Método | ¿Qué necesitas tener instalado? | Ideal para |
| :--- | :--- | :--- |
| **Opción 1: Con Docker Compose** | Docker Desktop (o Docker Engine + Compose) | Inicio rápido. Todo el stack y el daemon de codegen corren en contenedores. |
| **Opción 2: Instalación Local** | Python 3.11+ (rec. 3.12), PostgreSQL 16+, Bun (o Node 20+), Git y Docker | Para desarrollar y editar código directamente en tu equipo. |

---

## Opción 1: Instalación con Docker Compose

```mermaid
flowchart TB
    FE["frontend (:5173 dev / :3000 prod)"] --> BE["backend FastAPI (:8000)"]
    BE --> DB["db PostgreSQL 16 (:5432)"]
    BE -->|"/run/docker.sock"| DD["codegen-daemon (docker:29-dind)"]
    DD --> CR["kosmo-codegen-runner (OpenCode + Chromium)"]
    DD --> PGV["Sandbox BD (SqliteSandbox default / PostgresSandbox dual si CODEGEN_DB_ENGINE=postgres)"]
    DD --> SV["SandboxVerifier (alembic, pytest, build, E2E)"]
```

### 1. Requisitos
* **Docker Desktop** (Windows/macOS) o **Docker Engine + Docker Compose v2.24+** (Linux) en ejecución.

### 2. Preparar configuración
Abre tu terminal en la raíz del proyecto y ejecuta:

```bash
python prepare.py
```
> *Genera automáticamente `.env.docker` con `POSTGRES_PASSWORD`, `JWT_SECRET_KEY` y `ENCRYPTION_KEY` únicos.*

### 3. Iniciar servicios
```bash
docker compose --env-file .env.docker up -d --build
```
*(Es importante pasar `--env-file .env.docker` para que Docker Compose cargue `ENCRYPTION_KEY` y las credenciales generadas.)*

### 4. Puntos de Acceso y Servicios
* **Frontend Web (Vite):** [http://localhost:5173](http://localhost:5173) *(perfil alternativo prod: `--profile prod` en `:3000`)*
* **Documentación API (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **Salud del Sistema:** [http://localhost:8000/health](http://localhost:8000/health)
* **PostgreSQL 16:** `localhost:5432` (base `kosmo_db`)
* **`codegen-daemon` (`docker:29-dind`):** daemon aislado sin puertos expuestos; la imagen `kosmo-codegen-runner:latest` (perfil `codegen`) se auto-construye en el primer run si no existe.

Para detener conservando los datos:
```bash
docker compose --env-file .env.docker down
```

En Windows, Docker Desktop debe usar contenedores Linux/WSL 2. Si la generación falla con `CODEGEN_HOST_WORKSPACE_ROOT must be configured`, ejecuta de nuevo `docker compose --env-file .env.docker up -d --build` y, si persiste, recrea el backend con `docker compose --env-file .env.docker up -d --force-recreate backend`.

---

## Opción 2: Instalación Local

### 1. Requisitos previos en tu equipo
* **Git**
* **Python 3.11 o superior** (recomendado 3.12, con `pip` y `venv`)
* **PostgreSQL 16 o superior** corriendo en `localhost:5432`
* **Bun** (recomendado) o **Node.js 20+**
* **Docker:** requerido si mantienes el valor por defecto `CODEGEN_STRATEGY=container` (si prefieres correr OpenCode directo en el host, configura `CODEGEN_STRATEGY=local` en `backend/.env` con `opencode` en `PATH`)

### 2. Preparar archivos de entorno
En la raíz del proyecto ejecuta:

```bash
python prepare.py
```
> *Crea `backend/.env` y `frontend/.env` con claves criptográficas válidas (`JWT_SECRET_KEY` y `ENCRYPTION_KEY` Fernet) e intenta crear `kosmo_db` si PostgreSQL está activo.*

### 3. Inicializar base de datos y arrancar Backend (FastAPI)
```bash
cd backend

# 1. Crear y activar el entorno virtual
python -m venv .venv
source .venv/bin/activate       # En Windows: .\.venv\Scripts\Activate.ps1

# 2. Instalar dependencias
pip install --upgrade pip
pip install -r requirements.txt

# 3. Bootstrap SQL + Auth schema (en BD nueva) y migraciones Alembic
psql "$DATABASE_URL_SYNC" -f ../docker/postgres/init-auth.sql
python scripts/apply_migrations.py
alembic upgrade head

# 4. Iniciar el servidor
uvicorn app.main:app --reload --port 8000
```

### 4. Iniciar el Frontend (React + Vite)
En una segunda terminal:

```bash
cd frontend
bun install
bun run dev
```
*(Si usas Node.js, ejecuta `npm install` y `npm run dev`).* Abre [http://localhost:5173](http://localhost:5173).

---

## Primeros Pasos tras la Instalación

1. **Crear tu cuenta:** En [http://localhost:5173](http://localhost:5173), regístrate e inicia sesión.
2. **Configurar API Keys:** En **Ajustes → API Keys**, registra tu clave de OpenAI, Anthropic, Google Gemini o DeepSeek.
3. **GitHub (requerido si `CODEGEN_SYNC_GITHUB=true`):** En Docker Compose viene activo por defecto. Conecta tu cuenta en **Ajustes → Integraciones** (Device Flow) y vincula un repositorio en los ajustes del proyecto, o cambia `CODEGEN_SYNC_GITHUB=false` y `CODEGEN_RETENTION=keep` en `.env.docker` para trabajar solo en local.
4. **Generar tu proyecto:** Crea un proyecto y avanza por **Brief → Roadmap → Specs** y **Visión → Requisitos → Código**.

---

## Comandos Útiles

| Acción | Comando |
| :--- | :--- |
| **Verificar archivos de configuración** | `python prepare.py --check` |
| **Regenerar claves y archivos .env** | `python prepare.py --force` |
| **Pruebas y lint del backend** | `cd backend && ruff check app tests alembic && pytest -q` |
| **Pruebas, lint y build del frontend** | `cd frontend && bun test && bun run lint && bun run build` |
