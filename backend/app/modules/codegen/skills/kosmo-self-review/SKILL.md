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
   - Use `lambda: datetime.now(UTC)` instead of `datetime.utcnow`. Match ORM `String(N)` lengths with Pydantic `Field(max_length=N)` / regex bounds, and add `postgresql_nulls_not_distinct=True` on unique `Index(...)` containing nullable columns.
   - Creation/registration Pydantic schemas validate `password` with `min_length=8` (e.g. `password: str = Field(..., min_length=8)`) whenever auth/passwords exist.
   - Do not write manual Alembic migration files or run Alembic against SQLite.

### Layer 2 — Services, Routes & Contract Tests
1. Write `services.py`, `routes.py`, register the router in `src/backend/backend/main.py`, and write compact positive + negative contract tests in `src/backend/tests/` using `TestClient` (use `@pytest.mark.parametrize` for sibling invalid states/roles while keeping every `required_tests` name declared).
2. Immediately run:
   ```bash
   cd src/backend && uv run ruff check . && uv run python -c "from backend.main import app" && uv run pytest -q
   cd ../.. && python3 .kosmo/check.py --stage backend
   ```
3. Self-review checklist before moving to React:
   - `PUT`/`PATCH` updates use `payload.model_fields_set` so omitted fields are NEVER overwritten with `None`; expose `GET /.../me/perfil` if `PATCH /.../me/perfil` exists.
   - Duplicate records return semantic `409` (lock/singleton constraint + `try ... except IntegrityError` on setup/transitions and `get_or_create`); invalid payloads return `422` (validate `max_length` / catch `DataError` in batch/sync). Before closing/replacing/cancelling/reassigning an entity (`is_active = False`), verify `current.is_active` first; validate active status on BOTH sides of relations/queries.
   - When `has_auth` is true: include real login (`password_hash` + `POST /auth/login` + `/login`) whenever multiple accounts/roles exist; apply setup guard (`423`) and real backend role `Depends(...)` symmetrically on ALL sibling business routes (authorize `403` before `404`), protect system/immutable records (`is_primary_admin`/`is_system`) in bulk/sync, never trust `X-Actor-*` headers, `localStorage`, or unguarded `/auth/dev-session` in production.
   - Required `test_...` names from the technical contract exist and assert status + persisted effect (positive) and error status + no mutation (negative).

### Layer 3 — Frontend Views, Tests & Build
1. Implement views in `src/frontend/src/views/<module_slug>/`, register routes in `src/frontend/src/App.tsx`, use `apiRequest` with `import.meta.env.VITE_API_URL`, and write Vitest component tests using `render(...)`.
2. Immediately run (run `eslint` only if an eslint config exists):
   ```bash
   cd src/frontend && bun install && bunx tsc --noEmit && bun run test && bun run build
   cd ../.. && python3 .kosmo/check.py --stage frontend
   ```
3. Self-review checklist:
   - No hardcoded `http://localhost` or `127.0.0.1`, and `API_BASE` preserves `/api` fallback (`|| '/api'`, never blank from empty env var). Do not retry non-idempotent mutations (`POST`/`PUT`/`PATCH`/`DELETE`) in `apiRequest`.
   - Every backend business resource and every exported function in `src/frontend/src/api/` is wired to real UI forms/tables/actions (no dead API client exports, no empty placeholder dashboards, no orphan routes in `App.tsx` without navigation links).
   - Never silently auto-call `/auth/dev-session` on anonymous production page load or seed demo records in production code. Configure session cookies for HTTPS cross-site (`samesite="none", secure=True` when `RENDER`/HTTPS, `samesite="lax"` local).
   - Forms display server errors (`409`/`422`), never synthesize dummy field values on empty submit, never silence HTTP errors with `.catch(() => ...)` or show empty states alongside `403`/`404`, disable controls during async submit, verify backend session on mount even when `localStorage` is empty (HttpOnly cookies), include negative Vitest cases (`422`/`403`/`409`), and match every `input[name=...]`/`select[name=...]`/`data-testid` in `.kosmo/e2e/manifest.json`.
   - Never mutate `process.env.NODE_ENV` inside `setup.ts` or test scripts.

### Layer 4 — Final Gate Before Response
1. Run `python3 .kosmo/check.py --stage all` from the workspace root (only re-run `ruff`/`pytest`/`tsc`/`build` if you modified files after Layer 2/3).
2. Fix EVERY reported error before concluding.
3. Never run `--stage smoke` or launch manual background servers (`uvicorn &`, `vite dev`, `bun run dev`); KOSMO runs Alembic migrations, backend/Playwright smoke, and full PostgreSQL E2E inside an isolated verifier container right after your turn.
