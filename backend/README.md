# KOSMO Backend

FastAPI service for KOSMO (Spec-Driven Development platform). The backend manages application logic, specification pipelines, downstream cascading propagation, and code generation, powered by **100% Local PostgreSQL + native JWT (Bcrypt + HS256)**.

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

The backend connects directly to PostgreSQL using SQLAlchemy 2.0 (`asyncpg` for asynchronous endpoints and `psycopg` for synchronous workers and migrations):
- Set `AUTH_PROVIDER=local`, `DB_PROVIDER=postgres`.
- Point `DATABASE_URL` (`postgresql+asyncpg://...`) and `DATABASE_URL_SYNC` (`postgresql://...`) to your PostgreSQL database.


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
