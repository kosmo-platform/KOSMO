# KOSMO Backend

FastAPI service for KOSMO (Spec-Driven Development platform). Requires **Python 3.11+** (3.12 recommended) and **PostgreSQL 16+** with **100% local PostgreSQL + native JWT (Bcrypt + HS256)**.

```mermaid
flowchart LR
    API["FastAPI Routers (app/main.py)"] --> MODS["Domain Services (auth, projects, agents, quality_gates, codegen, deployments, github, api_keys)"]
    MODS --> DB["SQLAlchemy 2.0 ORM (asyncpg + psycopg) + Alembic (20261120_0001)"]
    MODS --> CG["OpenCode Container + Sandbox BD (SqliteSandbox default / PostgresSandbox dual) + SandboxVerifier"]
```

## Environment Setup

Prefer running the root wizard (`python ../prepare.py`) so `backend/.env` gets a valid Fernet `ENCRYPTION_KEY` and secure `JWT_SECRET_KEY`. Copying `.env.example` manually requires replacing `ENCRYPTION_KEY` with a real Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).

## Run Locally (Manual)

### Windows (PowerShell)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
psql "$env:DATABASE_URL_SYNC" -f ..\docker\postgres\init-auth.sql   # fresh DB only
python scripts/apply_migrations.py
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### Linux / macOS
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
psql "$DATABASE_URL_SYNC" -f ../docker/postgres/init-auth.sql   # fresh DB only
python scripts/apply_migrations.py
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

## Database Configuration & Migrations

- Point `DATABASE_URL` (`postgresql+asyncpg://...`) and `DATABASE_URL_SYNC` (`postgresql://...`) in `backend/.env` to PostgreSQL.
- Migrations run **sequentially** (matching `entrypoint.sh`):
  1. `docker/postgres/init-auth.sql` on a fresh database (creates `auth` schema, roles, and `pgcrypto`).
  2. `python scripts/apply_migrations.py` (historical SQL bootstrap in `backend/migrations/`).
  3. `alembic upgrade head` (versioned schema evolution in `backend/alembic/versions/`, current head `20261120_0001`).
- Alternatively for disposable local dev schemas only, `python scripts/init_db.py` creates tables directly via ORM metadata (incompatible with later `apply_migrations.py` on the same DB).

## Codegen & Quality Checks

- **Codegen environment:** Default `CODEGEN_STRATEGY=container` requires Docker running locally (or set `CODEGEN_STRATEGY=local` with `opencode` in `PATH`). Key defaults: `CODEGEN_DB_ENGINE=sqlite` (SQLite embedded default for multi-project Render Free; `postgres` opt-in), `CODEGEN_MAX_REMEDIATION_ATTEMPTS=2`, `CODEGEN_MAX_CONCURRENT=5`, `CODEGEN_MAX_CONCURRENT_PER_USER=2`, `CODEGEN_POSTGRES_IMAGE=postgres:16-alpine`, `CODEGEN_POSTGRES_CPUS=1.0`, `CODEGEN_POSTGRES_MEMORY=768m`, `CODEGEN_PKG_CACHE_VOLUME=kosmo_pkg_cache` (mounted at `/kosmo-cache` in containers).
- **Lint & Tests:**
  ```bash
  cd backend
  ruff check app tests alembic
  pytest -q
  ```
