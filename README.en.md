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

## Quick Start with Docker (Recommended)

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
- **Local PostgreSQL:** `localhost:5432` (Database: `kosmo_db`, User: `postgres`)

To stop the services:
```bash
docker compose down
```

To run the production-ready packaged stack with Nginx on port 3000:
```bash
docker compose --profile prod up -d --build
```

---

## Manual Local Setup (Without Docker)

### 1. Requirements

| Tool | Required Version | Purpose |
| --- | --- | --- |
| **Git** | Any recent version | Clone and manage repository. |
| **Python** | **3.11 or newer** (3.12 recommended) | Backend FastAPI, SQLAlchemy, and CLI tools. |
| **Bun** | Current stable version | Frontend dependencies, development, and build. |
| **PostgreSQL** or **Supabase** | PostgreSQL 15+ | Relational persistence. |
| **Docker** (Optional) | Latest | Required only if running `ContainerStrategy` for codegen. |

---

### 2. Install Prerequisites

#### Windows (PowerShell)
1. Install [Git for Windows](https://git-scm.com/download/win).
2. Install Python 3.11+ from [python.org](https://www.python.org/downloads/) and select **Add Python to PATH**.
3. Install Bun:
   ```powershell
   powershell -c "irm bun.sh/install.ps1 | iex"
   ```
4. Verify installations:
   ```powershell
   python --version
   bun --version
   git --version
   ```

#### macOS (Terminal)
```bash
xcode-select --install
brew install python bun git
```

#### Linux (Ubuntu/Debian)
```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl
curl -fsSL https://bun.sh/install | bash
```

---

### 3. Environment Configuration

KOSMO supports two operational modes via environment variables:

#### Mode A: 100% Local / Self-Hosted (Default & Recommended)
* Uses local PostgreSQL or Docker database.
* Native JWT authentication (`AUTH_PROVIDER=local`, `DB_PROVIDER=postgres`).
* Does not require external cloud accounts.

#### Mode B: Supabase Managed Cloud
* Uses Supabase Auth (`AUTH_PROVIDER=supabase`, `DB_PROVIDER=supabase`).
* Connects to Supabase Transaction Pooler (port 6543) and GoTrue API.

#### Setup `.env` files:

**Windows (PowerShell):**
```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

**macOS/Linux:**
```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```

#### Key Variables to Set in `backend/.env`:
1. `ENCRYPTION_KEY`: Symmetric Fernet key for encrypting user BYOK API keys.
   Generate one via:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
2. `AUTH_PROVIDER`: `local` (default) or `supabase`.
3. `DATABASE_URL`: `postgresql+asyncpg://postgres:postgres@localhost:5432/kosmo_db` (or your Supabase pooler URL).
4. `DATABASE_URL_SYNC`: `postgresql://postgres:postgres@localhost:5432/kosmo_db` (synchronous driver for migrations).
5. `JWT_SECRET_KEY`: Random 32+ character secret string for signing local JWTs.
6. `CODEGEN_STRATEGY`: `container` (Docker-isolated) or `local` (host subprocess).

#### Key Variables to Set in `frontend/.env`:
1. `VITE_BACKEND_URL`: `http://localhost:8000`
2. `VITE_AUTH_PROVIDER`: `local` (or `supabase`)
3. `VITE_SUPABASE_URL` / `VITE_SUPABASE_PUBLISHABLE_KEY`: (Only required if `VITE_AUTH_PROVIDER=supabase`).

---

### 4. Backend Setup & Startup

Open a terminal in `backend/`:

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

**macOS/Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

---

### 5. Apply Database Migrations

Run this once to create all database schemas and indexes:

```bash
cd backend
python scripts/apply_migrations.py
```

---

### 6. Frontend Setup & Startup

Open a second terminal in `frontend/`:

```bash
cd frontend
bun install
bun run dev
```

The frontend will be available at [http://localhost:5173](http://localhost:5173) (or [http://localhost:8080](http://localhost:8080)).

---

### 7. Code Generation via Docker Runner

KOSMO executes full-stack code generation using isolated, multi-runtime Docker containers (`kosmo-codegen-runner:latest`):

1. **Build the Runner Image:**
   ```bash
   docker build -t kosmo-codegen-runner:latest backend/app/modules/codegen/runner/
   ```
2. **Incremental Code Generation:**
   - When generating code for **Spec 1**, the container writes the project scaffold in `src/backend` and `src/frontend`.
   - When generating **Spec 2**, KOSMO mounts the exact same project workspace in `/workspace`. OpenCode imports the existing interfaces from Spec 1, implements the new routers and services defined in `specs/{spec_2}/design_files.md`, and validates that all unit tests pass without overwriting prior modules.
3. **Hard Verification Quality Gates:**
   Before marking any code generation run as successful, the runner executes:
   - Backend: `uv sync`, `python -m compileall app`, `ruff check .`, `pytest`
   - Frontend: `bun install`, `bunx tsc --noEmit`, `bunx eslint .`, `bun test`, `bun run build`

---

### 8. Concurrency Benchmark Suite (`benchmarks/`)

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

## Security Best Practices

- **Never commit `.env` or `.env.docker` files:** All secrets and credentials must remain in your local environment.
- **BYOK (Bring Your Own Key):** User LLM API keys are encrypted at rest with Fernet (`ENCRYPTION_KEY`) in PostgreSQL.
- **Isolated Execution:** Code generated by LLMs runs strictly inside ephemeral containers with bounded CPU and memory quotas to prevent host contamination.
