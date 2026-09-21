# KOSMO Backend

FastAPI service for KOSMO (Spec-Driven Development platform). The backend manages application logic, specification pipelines, downstream cascading propagation, and code generation. It supports both **100% Local PostgreSQL + native JWT** and **Supabase Cloud**.

## Run Locally (Manual)

### Windows (PowerShell)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --port 8000
```

### Linux / macOS
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

## Database Configuration

The backend is agnostic to the database provider:
- **Local PostgreSQL (Recommended):** Set `AUTH_PROVIDER=local`, `DB_PROVIDER=postgres`, and point `DATABASE_URL` / `DATABASE_URL_SYNC` to your local PostgreSQL instance (`localhost:5432`).
- **Supabase Cloud:** Set `AUTH_PROVIDER=supabase`, `DB_PROVIDER=supabase`, and provide `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, and the pooler `DATABASE_URL`.

## Migrations

SQL migrations live in `backend/migrations`. Apply them with:

```bash
python scripts/apply_migrations.py
```

Or via Alembic:
```bash
alembic upgrade head
```

The migration runner requires `DATABASE_URL` or `DATABASE_URL_SYNC` defined in `.env`.
