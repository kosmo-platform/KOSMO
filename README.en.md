<div align="right">
  <a href="README.md">🇪🇸 Español</a> | <a href="README.en.md">🇬🇧 English</a>
</div>

# SDD-PIIF-24-01 — KOSMO Platform

Web platform for **Spec-Driven Software Development (SDD)**. Authenticated users design full-stack software projects, break them down into modular *specs*, and advance through Discovery, Roadmap, Specifications, Overview, Requirements (EARS), Architecture Design (UML + Directory Tree), Tasks, and Automated Isolated Code Generation with multi-provider LLM assistance (OpenAI, Anthropic, Google Gemini, DeepSeek).

---

## Architecture & How It Works

```text
React 19 + TanStack Start/Router ── JWT / Session ──> FastAPI (SQLAlchemy 2.0 ORM)
         │                                                      │
         │ <──── Real-time SSE Progress & JSON Telemetry ───────┤
         │                                                      │
         └──── Auth (Local JWT or Supabase) ────────────> PostgreSQL (Local or Supabase)
                                                                │
                                                User-Encrypted BYOK Keys (Fernet)
                                                                │
                                            OpenAI / Google / Anthropic / DeepSeek
                                                                │
                                                Docker ContainerStrategy
                                                                │
                                            kosmo-codegen-runner:latest
                                            (OpenCode CLI, Python 3.12, Node 22, Bun, uv)
```

- **Frontend (`frontend/`)**: Built with React 19, TanStack Router/Start, React Query, Vite, and Tailwind/Vanilla CSS. Supports both independent local JWT authentication and Supabase Auth.
- **Backend (`backend/`)**: Built with FastAPI and SQLAlchemy 2.0 ORM with the Repository pattern. Exposes REST API and Server-Sent Events (SSE) under `/api/v1`.
- **Database & Auth (Agnostic)**: Supports 100% self-hosted local PostgreSQL with Passlib/Bcrypt and native JWT, as well as managed Supabase Cloud with Row-Level Security (RLS).
- **Specification Engine**: High-density, deterministic single-turn pipelines for document generation with 0 ms mechanical Fast-Path evaluations.
- **Code Generation Engine (`backend/app/modules/codegen/`)**: Multi-runtime execution engine supporting `ContainerStrategy` (ephemeral Docker containers with cgroups CPU/RAM limits) and `LocalStrategy` (subprocess), with strict topological spec order (`CODEGEN_STRICT_SPEC_ORDER`) and incremental code accumulation.

---

## Available Installation Methods

KOSMO supports **4 installation options** tailored to your development environment:

| Method | Requires Docker? | Requires Supabase? | Best For |
|---|:---:|:---:|---|
| **1. Complete Docker Compose** | Yes | No | Fastest 1-command startup without installing Python, PostgreSQL, or Bun on host. |
| **2. 100% Native Local** | **No** | **No** | Sovereign local development without containers, virtualization, or cloud dependencies. |
| **3. Hybrid (DB in Docker + Local App)** | Yes (DB only) | No | Fast development with hot-reload without installing the PostgreSQL system service. |
| **4. Supabase Managed Cloud** | Optional | Yes | Cloud deployments or teams using Supabase GoTrue Auth and RLS. |

---

## Option 1: Quick Start with Docker Compose (Recommended)

If you have **Docker** and **Docker Compose** installed, you can launch the complete stack (Local PostgreSQL, Backend FastAPI, and Frontend React/Vite) without needing to install Python, PostgreSQL, or Bun on your host machine:

```bash
# 1. Clone the repository and navigate into it
git clone <REPOSITORY_URL>
cd SDD-PIIF-24-01

# 2. Configure Docker environment variables
cp .env.docker.example .env.docker

# 3. Build and launch all services
docker compose up -d --build
```

### Access Points:
- **Frontend (Dev with HMR):** [http://localhost:5173](http://localhost:5173)
- **Backend API Interactive Docs (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
- **API Health Check:** [http://localhost:8000/health](http://localhost:8000/health)
- **Local PostgreSQL:** `localhost:5432` (Database: `kosmo_db`, User: `postgres`, Password: `postgres`)

To stop the services:
```bash
docker compose down
```

To run the production-ready packaged stack with Nginx on port 3000:
```bash
docker compose --profile prod up -d --build
```

---

## Option 2: 100% Local Setup (Without Docker & Without Supabase)

You can install and run everything directly on your host machine **without Docker and without any Supabase account**.

### 1. Host Requirements
- **Git**: Recent version.
- **Python**: **3.11 or newer** (3.12 recommended) with `pip` and `venv`.
- **Bun**: Current stable version (`https://bun.sh`).
- **PostgreSQL**: PostgreSQL 15+ server installed directly on your OS (e.g. Windows installer, `brew install postgresql` on macOS, or `sudo apt install postgresql` on Linux).

### 2. Create the Local Database
Ensure your PostgreSQL service is running and create the `kosmo_db` database:

**Windows (cmd / PowerShell with psql):**
```powershell
psql -U postgres -c "CREATE DATABASE kosmo_db;"
```

**Linux / macOS:**
```bash
sudo -u postgres createdb kosmo_db
```

### 3. Configure `.env` Files
Copy example configuration files in `backend/` and `frontend/`:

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

#### In `backend/.env` (100% Local Configuration):
```dotenv
AUTH_PROVIDER=local
DB_PROVIDER=postgres
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db
DATABASE_URL_SYNC=postgresql://postgres:postgres@localhost:5432/kosmo_db
JWT_SECRET_KEY=your-secure-random-jwt-secret-key-at-least-32-chars
BACKEND_CORS_ORIGINS=http://localhost:3000,http://localhost:5173,http://localhost:8080
CODEGEN_STRATEGY=local
```

Generate your Fernet encryption key for user BYOK API keys:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
And set it in `backend/.env`:
```dotenv
ENCRYPTION_KEY=<generated_fernet_key>
```
*(In local mode, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` can be left blank).*

#### In `frontend/.env` (100% Local Configuration):
```dotenv
VITE_BACKEND_URL=http://localhost:8000
VITE_AUTH_PROVIDER=local
```
*(No Supabase keys are needed).*

### 4. Install & Start Backend
Open a first terminal:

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

### 5. Apply Database Migrations
With the virtual environment active and inside `backend/`:
```bash
python scripts/apply_migrations.py
```
*(Automatically creates the `private` schema, user tables, projects, specs, documents, and audit logs).*

### 6. Start Backend Server
```bash
python -m uvicorn app.main:app --reload --port 8000
```
Verify health: <http://localhost:8000/health>

### 7. Install & Start Frontend
Open a second terminal:
```bash
cd frontend
bun install
bun run dev
```
Open the URL printed by Vite (typically [http://localhost:5173](http://localhost:5173)).
You can now register a new account on the login screen directly into your local PostgreSQL database with native JWT.

---

## Option 3: Hybrid Mode (DB in Docker + Host Backend & Frontend)

If you want the speed of local Python and Bun development without installing the PostgreSQL system service on your OS:

1. Run only PostgreSQL in a lightweight container:
   ```bash
   docker run -d --name kosmo-postgres -p 5432:5432 -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=kosmo_db postgres:16-alpine
   ```
2. Follow the steps from **Option 2** for backend and frontend using `DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db`.

---

## Option 4: Managed Cloud Mode with Supabase

If your team uses Supabase Cloud for GoTrue authentication and database with RLS:

1. In `backend/.env`:
   ```dotenv
   AUTH_PROVIDER=supabase
   DB_PROVIDER=supabase
   SUPABASE_URL=https://<your-project>.supabase.co
   SUPABASE_ANON_KEY=<your-anon-key>
   SUPABASE_SERVICE_ROLE_KEY=<your-service-role-key>
   DATABASE_URL=postgresql+asyncpg://postgres.<ref>:<password>@aws-0-region.pooler.supabase.com:6543/postgres
   DATABASE_URL_SYNC=postgresql://postgres.<ref>:<password>@aws-0-region.pooler.supabase.com:6543/postgres
   ```
2. In `frontend/.env`:
   ```dotenv
   VITE_AUTH_PROVIDER=supabase
   VITE_SUPABASE_URL=https://<your-project>.supabase.co
   VITE_SUPABASE_PUBLISHABLE_KEY=<your-anon-key>
   VITE_BACKEND_URL=http://localhost:8000
   ```
3. Apply migrations to your Supabase project:
   ```bash
   cd backend
   python scripts/apply_migrations.py
   ```

---

## LLM API Keys (BYOK - Bring Your Own Key)

To enable KOSMO agents to generate documents and code:
1. Log into the platform (local mode or Supabase).
2. Go to **Settings → API Keys**.
3. Register your API key for **OpenAI, Google Gemini, Anthropic, or DeepSeek**.
4. The backend stores them encrypted with `ENCRYPTION_KEY`. Do not place LLM keys directly in `.env` files.

---

## Code Generation via Docker Runner (Optional)

When using `CODEGEN_STRATEGY=container`, KOSMO executes full-stack code generation using isolated, multi-runtime Docker containers (`kosmo-codegen-runner:latest`):

1. **Build the Runner Image:**
   ```bash
   docker build -t kosmo-codegen-runner:latest backend/app/modules/codegen/runner/
   ```
2. **Incremental Code Generation:**
   - When generating code for **Spec 1**, the container creates the scaffold in `src/backend` and `src/frontend`.
   - When generating **Spec 2**, KOSMO mounts the exact same project workspace in `/workspace`. OpenCode imports the existing interfaces from Spec 1, implements the new routers and services defined in `specs/{spec_2}/design_files.md`, and validates that all unit tests pass without overwriting prior modules.
3. **Hard Verification Quality Gates:**
   Before marking any code generation run as successful, the runner executes:
   - Backend: `uv sync`, `python -m compileall app`, `ruff check .`, `pytest`
   - Frontend: `bun install`, `bunx tsc --noEmit`, `bunx eslint .`, `bun test`, `bun run build`

---

## Concurrency Benchmark Suite (`benchmarks/`)

The repository includes a standalone stress and benchmark suite in `benchmarks/`:

```bash
cd benchmarks
python -m venv .venv
source .venv/bin/activate  # on Windows: .venv\Scripts\Activate.ps1
pip install docker psutil python-dotenv
python benchmark_docker_concurrency.py --concurrency 10
```

- Generates real-time 1 Hz hardware telemetry (`reports/informe_estres_N_docker.csv`).
- Produces corporate white reports with 3 stacked interactive Chart.js charts (`reports/informe_rendimiento_N_docker.html`).

---

## Development Validation & Linting

```bash
# Frontend validation
cd frontend
bun run lint
bun run build

# Backend validation
cd backend
python -m ruff format --check .
python -m ruff check .
pytest
```

---

## Troubleshooting

| Symptom | Cause & Solution |
|---|---|
| **CORS error in browser** | Add frontend origin (e.g. `http://localhost:5173` or `http://localhost:8080`) to `BACKEND_CORS_ORIGINS` in `backend/.env` and restart FastAPI. |
| **Error `DATABASE_URL is required`** | Make sure `DATABASE_URL` and `DATABASE_URL_SYNC` are set in `backend/.env`. |
| **Cannot save API keys** | Configure a valid, stable Fernet key in `ENCRYPTION_KEY` in `backend/.env`. |
| **Local PostgreSQL connection failure** | Ensure the PostgreSQL service is running on port 5432 and that the `kosmo_db` database was created. |
| **`opencode` not found (Codegen)** | If using `CODEGEN_STRATEGY=local`, install `opencode` on your system or switch to `CODEGEN_STRATEGY=container` to execute inside Docker. |
