<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# KOSMO — Spec-Driven Software Development Platform (SDD)

KOSMO is a web platform to design modular software (**Project:** Brief, Roadmap, Specs; **Per Spec:** Overview, Requirements, Code — with architecture design, tasks, and technical contract synthesized in the background) and generate full-stack applications assisted by Artificial Intelligence (OpenAI, Anthropic, Google Gemini, DeepSeek).

```mermaid
flowchart LR
    subgraph SDD["SDD Flow (Citizen Developer)"]
        P["Project: Brief -> Roadmap -> Specs"] --> S["Per Spec: Overview -> Requirements"]
        S --> H["Headless: Technical Contract + Tasks + Context"]
    end
    subgraph CG["Codegen (Persistent Container + SQLite default / Postgres opt-in)"]
        H --> OC["OpenCode Runner (.kosmo/check.py + spec pytest + build)"]
        OC --> K["KOSMO Seals (render.yaml, Dockerfile) + Alembic (SqliteSandbox / kosmo_verify) + smoke + E2E"]
        K -->|"Up to 2 hot remediations"| OC
        K -->|"Non-blocking delivery (+ warnings)"| GH["GitHub -> Render"]
    end
```

---

## Choose Your Installation Method

| Method | Requirements | Best for |
| :--- | :--- | :--- |
| **Option 1: With Docker Compose** | Docker Desktop (or Docker Engine + Compose) | Quick start. The full stack and codegen daemon run inside containers. |
| **Option 2: Local Setup** | Python 3.11+ (rec. 3.12), PostgreSQL 16+, Bun (or Node 20+), Git, and Docker | Direct development and editing on your machine. |

---

## Option 1: Installation with Docker Compose

```mermaid
flowchart TB
    FE["frontend (:5173 dev / :3000 prod)"] --> BE["backend FastAPI (:8000)"]
    BE --> DB["db PostgreSQL 16 (:5432)"]
    BE -->|"/run/docker.sock"| DD["codegen-daemon (docker:29-dind)"]
    DD --> CR["kosmo-codegen-runner (OpenCode + Chromium)"]
    DD --> PGV["DB Sandbox (SqliteSandbox default / Dual PostgresSandbox if CODEGEN_DB_ENGINE=postgres)"]
    DD --> SV["SandboxVerifier (alembic, pytest, build, E2E)"]
```

### 1. Requirements
* **Docker Desktop** (Windows/macOS) or **Docker Engine + Docker Compose v2.24+** (Linux) running.

### 2. Prepare configuration
From the repository root, run:

```bash
python prepare.py
```
> *Automatically generates `.env.docker` with unique `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, and `ENCRYPTION_KEY`.*

### 3. Start services
```bash
docker compose --env-file .env.docker up -d --build
```
*(Always pass `--env-file .env.docker` so Docker Compose loads `ENCRYPTION_KEY` and the generated secrets.)*

### 4. Access Points & Services
* **Frontend Web (Vite):** [http://localhost:5173](http://localhost:5173) *(optional prod profile: `--profile prod` on `:3000`)*
* **API Documentation (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **System Health:** [http://localhost:8000/health](http://localhost:8000/health)
* **PostgreSQL 16:** `localhost:5432` (`kosmo_db`)
* **`codegen-daemon` (`docker:29-dind`):** isolated daemon with no host ports exposed; `kosmo-codegen-runner:latest` (`codegen` profile) builds automatically on first codegen if missing.

To stop containers while keeping data:
```bash
docker compose --env-file .env.docker down
```

On Windows, Docker Desktop must use Linux/WSL 2 containers. If code generation fails with `CODEGEN_HOST_WORKSPACE_ROOT must be configured`, run `docker compose --env-file .env.docker up -d --build` again and, if needed, recreate the backend with `docker compose --env-file .env.docker up -d --force-recreate backend`.

---

## Option 2: Local Setup

### 1. Host Requirements
* **Git**
* **Python 3.11 or newer** (3.12 recommended, including `pip` and `venv`)
* **PostgreSQL 16 or newer** running on `localhost:5432`
* **Bun** (recommended) or **Node.js 20+**
* **Docker:** required with the default `CODEGEN_STRATEGY=container` (or set `CODEGEN_STRATEGY=local` in `backend/.env` with `opencode` in `PATH`)

### 2. Prepare environment files
From the project root, run:

```bash
python prepare.py
```
> *Creates `backend/.env` and `frontend/.env` with valid cryptographic keys (`JWT_SECRET_KEY` and Fernet `ENCRYPTION_KEY`) and creates `kosmo_db` if PostgreSQL is reachable.*

### 3. Initialize Database & Start Backend (FastAPI)
```bash
cd backend

# 1. Create and activate the virtual environment
python -m venv .venv
source .venv/bin/activate       # On Windows: .\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 3. Bootstrap auth schema (fresh DB) + SQL migrations + Alembic head
psql "$DATABASE_URL_SYNC" -f ../docker/postgres/init-auth.sql
python scripts/apply_migrations.py
alembic upgrade head

# 4. Start the server
uvicorn app.main:app --reload --port 8000
```

### 4. Start Frontend (React + Vite)
In a second terminal:

```bash
cd frontend
bun install
bun run dev
```
*(If using Node.js, run `npm install` and `npm run dev`).* Open [http://localhost:5173](http://localhost:5173).

---

## Getting Started After Installation

1. **Create an account:** At [http://localhost:5173](http://localhost:5173), sign up and log in.
2. **Set up your AI API Keys:** Under **Settings → API Keys**, save keys for OpenAI, Anthropic, Google Gemini, or DeepSeek.
3. **GitHub (when `CODEGEN_SYNC_GITHUB=true`):** Enabled by default in Docker Compose. Connect GitHub in **Settings → Integrations** (Device Flow) and link a repository in project settings, or set `CODEGEN_SYNC_GITHUB=false` and `CODEGEN_RETENTION=keep` in `.env.docker` for local-only retention.
4. **Build your project:** Create a project and move through **Brief → Roadmap → Specs** and **Overview → Requirements → Code**.

---

## Useful Commands

| Task | Command |
| :--- | :--- |
| **Verify configuration files** | `python prepare.py --check` |
| **Regenerate keys and .env files** | `python prepare.py --force` |
| **Run backend lint & tests** | `cd backend && ruff check app tests alembic && pytest -q` |
| **Run frontend tests, lint & build** | `cd frontend && bun test && bun run lint && bun run build` |
