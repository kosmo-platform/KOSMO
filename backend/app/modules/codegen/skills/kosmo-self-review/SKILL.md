---
name: kosmo-self-review
description: Use on every KOSMO codegen run to build and verify layer by layer (models/schemas -> backend/tests -> frontend/build -> full check) with .kosmo/check.py before finishing
---

# KOSMO Incremental Self-Review

## Principle

Never generate the entire backend and frontend blindly ("al ojo") and verify only at the end.
Verify each layer immediately after writing it so errors are caught in seconds inside this session.

## Micro-Cycle Workflow

### Layer 1 — Data & Schemas
1. Write `models.py` and `schemas.py` in `src/backend/backend/<module_slug>/`.
2. Immediately run:
   ```bash
   cd src/backend && uv sync && uv run python -c "import backend.<module_slug>.models, backend.<module_slug>.schemas"
   cd ../.. && python3 .kosmo/check.py --stage schemas
   ```
3. Check:
   - All SQLAlchemy models inherit from `backend.database.Base` and can be imported cleanly.
   - Creation/registration Pydantic schemas validate `password` with `min_length=8` (e.g. `password: str = Field(..., min_length=8)`) whenever auth/passwords exist.
   - Do not write manual Alembic migration files or run Alembic against SQLite.

### Layer 2 — Services, Routes & Contract Tests
1. Write `services.py`, `routes.py`, register the router in `src/backend/backend/main.py`, and write the positive + negative contract tests in `src/backend/tests/` using `TestClient` (no live server).
2. Immediately run:
   ```bash
   cd src/backend && uv run ruff check . && uv run python -c "from backend.main import app" && uv run pytest -q
   cd ../.. && python3 .kosmo/check.py --stage backend
   ```
3. Self-review checklist before moving to React:
   - `PUT`/`PATCH` updates do NOT overwrite required fields with `None` or empty strings when omitted or `null`.
   - Duplicate records return semantic `409`; invalid payloads return `422`.
   - When `has_auth` is true: protected routes enforce real backend auth (`401` unauthenticated, `403` wrong role) and never trust `X-Actor-*` headers or `localStorage` roles.
   - Required `test_...` names from the technical contract exist and assert status + persisted effect (positive) and error status + no mutation (negative).

### Layer 3 — Frontend Views, Tests & Build
1. Implement views in `src/frontend/src/views/<module_slug>/`, register routes in `src/frontend/src/App.tsx`, use `apiRequest` with `import.meta.env.VITE_API_URL`, and write Vitest component tests using `render(...)`.
2. Immediately run:
   ```bash
   cd src/frontend && bun install && bunx tsc --noEmit && bunx eslint . && bun run test && bun run build
   cd ../.. && python3 .kosmo/check.py --stage frontend
   ```
3. Self-review checklist:
   - No hardcoded `http://localhost` or `127.0.0.1`, and `API_BASE` preserves `/api` fallback (`|| '/api'`, never blank from empty env var).
   - Every backend business resource and every exported function in `src/frontend/src/api/` is wired to real UI forms/tables/actions (no dead API client exports, no empty placeholder dashboards, no orphan routes in `App.tsx` without navigation links).
   - Forms display server errors (`409`/`422`) and handle loading/empty/all lifecycle states cleanly (e.g. both suspended and deactivated reactivation, role-specific profile rendering).
   - Stable `data-testid` attributes exist on key pages, lists (including empty initial state), forms, submit buttons, and feedback banners.
   - Never mutate `process.env.NODE_ENV` inside `setup.ts` or test scripts.

### Layer 4 — Final Gate Before Response
1. Run `python3 .kosmo/check.py --stage all && python3 .kosmo/check.py --stage smoke` from the workspace root.
2. Fix EVERY reported error before concluding.
3. If `KOSMO_POSTGRES_DEV_URL` / `TEST_DATABASE_URL` is present in the environment, you can point `pytest` tests at that temporary `kosmo_dev` database to validate PostgreSQL constraints/FKs; never create or run `alembic` migrations manually.
4. Never launch manual background servers (`uvicorn &`, `vite dev`, `bun run dev`); `--stage smoke` runs a bounded `/health` + CORS + Chromium check cleanly and KOSMO runs Alembic + full PostgreSQL E2E after your session.
