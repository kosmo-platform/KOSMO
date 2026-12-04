---
name: kosmo-self-review
description: Use on every KOSMO codegen run to build and verify layer by layer (models/schemas -> backend/tests -> frontend/build -> full check) with .kosmo/check.py before finishing
---

# KOSMO Incremental Self-Review

## Principle

Never generate the entire backend and frontend blindly ("al ojo") and verify only at the end.
Verify each layer immediately ONCE after writing its files in parallel batches, so errors are caught without wasting exploration or re-run turns.
Never inspect `.kosmo/check.py` or `.kosmo/e2e/runner.mjs`, never run `find` over `.kosmo/`/`node_modules`/`.venv`, and never write standalone Playwright/Chromium/proxy or Alembic/DB inspection scripts.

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
   - Use `lambda: datetime.now(UTC)` instead of `datetime.utcnow`. Match ORM `String(N)` lengths strictly against total regex length (including optional prefixes like `\+?`) and Pydantic `Field(max_length=N)`. Follow the project's target DB rules in `AGENTS.md`: for SQLite use portable SQLAlchemy types (`sa.Uuid`, `sa.JSON`, `sa.DateTime(timezone=True)` — never `sqlalchemy.dialects.postgresql`) and `sqlite_where` / service checks for nullable uniqueness; for PostgreSQL add `postgresql_nulls_not_distinct=True` on unique `Index(...)` containing nullable columns.
   - Do not write manual Alembic migration files, do not run temporary `alembic revision` / `upgrade` / `downgrade`, and do not launch long DB validation loops during generation — KOSMO runs `alembic` and full DB tests in SandboxVerifier.

### Layer 2 — Services, Routes & Contract Tests
1. Write `services.py`, `routes.py`, register the router in `src/backend/backend/main.py`, and write compact positive + negative contract tests in `src/backend/tests/` using `TestClient` (use `@pytest.mark.parametrize` for sibling invalid states/roles while keeping every `required_tests` name declared).
2. Execute `uv run ruff check . && uv run python -c "from backend.main import app"` and run **only the tests of this module** (plus any touched upstream module tests), NOT the full historical suite — KOSMO SandboxVerifier runs the entire accumulated suite deterministically in Phase 4:
   ```bash
   cd src/backend && uv run ruff check . && uv run python -c "from backend.main import app" && uv run pytest tests/test_<modulo_o_prefijo>*.py -q
   cd ../.. && python3 .kosmo/check.py --stage backend
   ```
3. Self-review checklist before moving to React:
   - Use explicit constraint names (`name="fk_..."`, plus `use_alter=True` on mutual cycles) on circular or multi-path FKs in `models.py` so `Base.metadata.drop_all` and Alembic batch/migrations succeed cleanly.
   - `PUT`/`PATCH` updates use `payload.model_fields_set` so omitted fields are NEVER overwritten with `None`; expose `GET /.../{id}` alongside `PATCH`/`PUT` when parameterized detail views exist, use `joinedload`/`selectinload` to prevent `N+1` queries, and wrap JSON UUID strings in `uuid.UUID(...)` before `db.get(...)` on `Uuid(as_uuid=True)` columns.
   - Duplicate records return semantic `409` (lock/singleton constraint + `try ... except IntegrityError` on setup/transitions and `get_or_create`); invalid payloads return `422` (`BeforeValidator(strip)` before `EmailStr`, validate `max_length` / catch `DataError` in batch/sync). Before closing/replacing/cancelling/reassigning an entity (`is_active = False`), verify `current.is_active` first; validate active status on BOTH sides of relations/queries.
   - When `has_auth` is true: if multiple accounts/roles exist, make initial admin `password` required in setup, support setting/activating passwords for created/synced users so all roles can sign in via `POST /auth/login` + `/login`, replicate `secure`/`samesite` flags in `delete_cookie` on logout, apply setup guard (`423`) and role `Depends(...)` symmetrically (authorize `403` before `404`), protect system records in bulk/sync, and ensure `tests/conftest.py` reads `TEST_DATABASE_URL` / `DATABASE_URL` (using a `tempfile`/isolated SQLite DB when unset) with a session-scoped fixture that creates missing tables via `Base.metadata.create_all(bind=engine)` on startup and cleans tables between tests compatibly with the active DB engine (`create_all` is only forbidden in production code under `src/backend/backend/`).
   - Cross-module coherence: reuse existing auth/audit tables and base RBAC (`roles.permisos` / `requerir_permiso`) instead of creating parallel denied-access tables per module; in cross-module mutations use `db.flush()` in sub-services and a single `db.commit()` in the orchestrator with canonical `with_for_update()` lock order; never use bare `assert` in `services.py` (raise explicit `HTTPException`).
   - Required `test_...` names from the technical contract exist and assert status + persisted effect (positive) and error status + no mutation (negative).

### Layer 3 — Frontend Views, Tests & Build
1. Implement views in `src/frontend/src/views/<module_slug>/`, register routes in `src/frontend/src/App.tsx` using module-prefixed import aliases (`import <Modulo>OrdenesPage from ...`) to avoid `TS2300` name collisions across modules, use `apiRequest` with `import.meta.env.VITE_API_URL`, and write Vitest component tests using `render(...)`.
2. Immediately run (run `eslint` only if an eslint config exists; when prior modules exist, scope Vitest to `src/views/<module_slug>/` and leave the full regression suite for Phase 4):
   ```bash
   cd src/frontend && bun install && bunx tsc --noEmit && bunx vitest run src/views/<module_slug>/ && bun run build
   cd ../.. && python3 .kosmo/check.py --stage frontend
   ```
3. Self-review checklist:
   - No hardcoded `http://localhost` or `127.0.0.1`, and `API_BASE` preserves `/api` fallback (`|| '/api'`, never blank from empty env var). Do not retry non-idempotent mutations (`POST`/`PUT`/`PATCH`/`DELETE`) in `apiRequest`.
   - Every backend business resource and every exported function in `src/frontend/src/api/` is wired to real UI forms/tables/actions (no dead API client exports, no empty placeholder dashboards, no orphan routes in `App.tsx` without navigation links — keep global nav links intact for ALL modules, not just the current one).
   - Centralize shared UI helpers (`errores.ts`, `guardas.tsx` with `data-testid="acceso-bloqueado"` and link `"/"`) in `src/frontend/src/shared/`; never lock a form permanently on `409`/`422`, never create duplicate `src/frontend/e2e-manifest.json` files (only `.kosmo/e2e/manifest.json` is executed).
   - When real auth (`POST /auth/login` + passwords) exists, NEVER auto-call `/auth/dev-session` on `401` or `403` in `AuthContext`/`SessionProvider` (`401` must keep `user = null`; `403` must display the blocked/forbidden state), and NEVER seed demo records in production code. Configure session cookies for HTTPS cross-site (`samesite="none", secure=True` when `RENDER`/HTTPS, `samesite="lax"` local).
   - Forms use `<form noValidate>`, display server errors (`409`/`422`) with exact backend field keys (no raw `JSON.stringify` banners), reset inputs when `:id` changes, never synthesize dummy field values on empty submit, never call admin-only endpoints like `GET /users` from non-admin/profile views (resolve self via `GET /auth/me`), keep primary view loading (e.g. own profile) in a separate `try/catch` from secondary related fetches (e.g. assigned tutor) so a `403` on the secondary call does not block the primary view, never silence HTTP errors with `.catch(() => ...)` or show empty states alongside `403`/`404`, disable controls during async submit, verify backend session on mount even when `localStorage` is empty (HttpOnly cookies) and clear stored tokens on `401`, redirect post-login by `role`, include negative Vitest cases (`422`/`403`/`409`) in 1-2 consolidated test files, and keep `data-testid` targets mounted while saving.
   - Never mutate `process.env.NODE_ENV` inside `setup.ts` or test scripts.

### Layer 4 — Final Gate Before Response
1. Ensure `.kosmo/e2e/manifest.json` is runnable on an empty migrated DB (uses `@example.com`/`@empresa.com` emails, never `.test`/`.local`, completes `/setup` before `/login`, adds `expect_url`/`expect_text` after submit clicks before `goto`, logs out between different user accounts, and creates every referenced code/record before using it).
2. Run `python3 .kosmo/check.py --stage all` from the workspace root (only re-run `ruff`/`pytest`/`tsc`/`build` if you modified files after Layer 2/3).
3. Fix EVERY reported error before concluding.
4. Never run `--stage smoke` or launch manual background servers (`uvicorn &`, `vite dev`, `bun run dev`); KOSMO runs Alembic migrations, backend/Playwright smoke, and full DB E2E inside an isolated verifier container right after your turn.
