"""Estrategias y fábrica de motor de base de datos para proyectos generados por KOSMO.

Centraliza mediante el patrón Strategy + Registry/Factory todas las diferencias
entre ``sqlite`` (modo MVP por defecto) y ``postgres`` (opt-in vía
``CODEGEN_DB_ENGINE=postgres``), evitando condicionales dispersos en prompts,
plantillas de despliegue, verificadores y compuertas estáticas.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import DbEngine, settings


@dataclass(frozen=True)
class DatabaseTarget:
    """Contrato inmutable de comportamiento para un motor de BD objetivo."""

    engine_id: DbEngine
    label: str
    runtime_display_name: str
    migration_check_name: str
    include_psycopg: bool
    dockerfile_cmd: str
    deploy_rule_persistence: str
    deploy_rules_closing: str
    agents_db_rules: str
    build_prompt_model_db_rule: str
    build_prompt_deploy_summary: str
    readme_deploy_note: str
    steering_orm_line: str
    steering_db_section: str
    tasks_prompt_persistence_rule: str
    design_system_steering_line: str
    tasks_system_phase1_target: str
    technical_requirements_db_rules: str
    remediation_migration_hint: str

    def render_yaml_header_note(self) -> str:
        if self.engine_id == "sqlite":
            return (
                "# Modo SQLite embebido: permite desplegar múltiples proyectos en Render Free.\n"
                "# Nota: el almacenamiento del contenedor Web Service Free es efímero tras redeploys/reinicios.\n"
            )
        return (
            "# PostgreSQL Free persiste los datos, pero Render lo elimina 30 días después\n"
            "# de su creación. Para producción real: plan pago o PostgreSQL externo.\n"
        )

    def render_yaml_databases_block(self, slug: str) -> str:
        if self.engine_id == "sqlite":
            return ""
        return (
            "databases:\n"
            f"  - name: {slug}-db\n"
            "    plan: free\n"
            f"    databaseName: {slug.replace('-', '_')}\n"
        )

    def render_yaml_database_env(self, slug: str) -> str:
        if self.engine_id == "sqlite":
            return (
                "      - key: DATABASE_URL\n"
                "        value: sqlite:///./app.db\n"
            )
        return (
            "      - key: DATABASE_URL\n"
            "        fromDatabase:\n"
            f"          name: {slug}-db\n"
            "          property: connectionString\n"
        )

    def ci_backend_services_block(self) -> str:
        if self.engine_id == "sqlite":
            return ""
        return (
            "    services:\n"
            "      postgres:\n"
            "        image: postgres:16-alpine\n"
            "        env:\n"
            "          POSTGRES_USER: postgres\n"
            "          POSTGRES_PASSWORD: postgres\n"
            "          POSTGRES_DB: app_test\n"
            "        ports: ['5432:5432']\n"
            "        options: >-\n"
            "          --health-cmd pg_isready --health-interval 5s --health-timeout 5s --health-retries 10\n"
        )

    def ci_backend_env_block(self) -> str:
        if self.engine_id == "sqlite":
            return (
                "    env:\n"
                "      DATABASE_URL: sqlite:///./ci_verify.db\n"
                "      TEST_DATABASE_URL: sqlite:///./ci_test.db\n"
            )
        return (
            "    env:\n"
            "      DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/app_test\n"
            "      TEST_DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/app_test\n"
        )


_SQLITE_TARGET = DatabaseTarget(
    engine_id="sqlite",
    label="SQLite",
    runtime_display_name="SQLite · SQLAlchemy 2.0 · Alembic",
    migration_check_name="migrations sqlite",
    include_psycopg=False,
    dockerfile_cmd=(
        'CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head '
        '&& uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]\n'
    ),
    deploy_rule_persistence=(
        "1. backend/database.py: read DATABASE_URL from env (default embedded SQLite `sqlite:///./app.db` with "
        "`PRAGMA foreign_keys=ON` and WAL mode). SQLite is the persistence and verification engine. All SQLAlchemy "
        "models MUST inherit from backend.database.Base using portable SQLAlchemy types "
        "(`Uuid(as_uuid=True)`, `JSON`, `DateTime(timezone=True)`, `String(N)` — NEVER `sqlalchemy.dialects.postgresql`)."
    ),
    deploy_rules_closing=(
        "15. Target DB engine is SQLite via `DATABASE_URL` (`sqlite:///./app.db` on Render). Use standard SQLAlchemy "
        "compatible with SQLite and Alembic `render_as_batch=True`.\n"
        "16. Do not run temporary migrations or leave `.db` files in the repo as verification artifacts; "
        "KOSMO validates Alembic and real E2E against an isolated ephemeral SQLite DB.\n"
    ),
    agents_db_rules=(
        "- Persistence: SQLite via `DATABASE_URL` (local and Render). Use portable SQLAlchemy types (NEVER `sqlalchemy.dialects.postgresql`) and never use `Base.metadata.create_all` in production.\n"
        "- Migrations: do not write migrations manually or run temporary `alembic revision/upgrade/downgrade`; KOSMO runs `alembic` with `render_as_batch=True` at the end.\n"
        "- SQLite concurrency: do not rely solely on `.with_for_update()` (no-op in SQLite); enforce uniqueness with `UniqueConstraint`/`Index(..., unique=True)` + `try/except IntegrityError -> 409`.\n"
        "- In `src/backend/tests/conftest.py`, read `TEST_DATABASE_URL` or `DATABASE_URL` from env via `os.environ.get(...)` (falling back to a `tempfile` SQLite file only if unset), create schema in a session fixture, and clean between tests with `DELETE` in reverse `Base.metadata.sorted_tables` order (never `TRUNCATE ... CASCADE`).\n\n"
    ),
    build_prompt_model_db_rule=(
        "use portable SQLAlchemy types (`sa.Uuid(as_uuid=True)`, `sa.JSON`, `sa.DateTime(timezone=True)`, never `sqlalchemy.dialects.postgresql.*`), "
        "for circular or multiple FKs between two tables assign an explicit `name=\"fk_...\"` (and `use_alter=True` on cycles) "
        "so `Base.metadata.drop_all` and Alembic SQLite batch mode work cleanly, "
        "match ORM `String(N)` max length to the TOTAL Pydantic regex max length (including prefixes like `\\+?` / fixed digits), "
        "apply `BeforeValidator(strip)` before `EmailStr` and reject whitespace-only strings or phone/code values without digits, "
        "normalize emails (`.strip().lower()`) and IDs/codes (`.strip()`), use `sa.String(N)` instead of `sa.Enum(..., native_enum=False)` for evolving status columns (validate values in Pydantic `Literal[...]` and services so Alembic never leaves stale SQLite `CHECK` constraints), never combine `nullable=False` with `ondelete=\"SET NULL\"`, and remember SQLite allows multiple `NULL`s in `unique=True` indexes: "
        "use `sqlite_where=sa.text(\"col IS NOT NULL\")` for partial non-null uniqueness or enforce uniqueness/singleton explicitly in services"
    ),
    build_prompt_deploy_summary=(
        "(SQLite via `DATABASE_URL`, `CORSMiddleware` with `BACKEND_CORS_ORIGINS`, `GET /health`, `apiRequest` without `localhost`, "
    ),
    readme_deploy_note=(
        "El Blueprint configura `DATABASE_URL=sqlite:///./app.db` automáticamente en el API\n"
        "(con `uvicorn --workers 1` y `alembic upgrade head` al arrancar).\n"
        "Nota: el almacenamiento del plan gratuito de Render es efímero entre redeploys o reinicios."
    ),
    steering_orm_line="- ORM: SQLAlchemy 2.0; SQLite embebido vía DATABASE_URL",
    steering_db_section=(
        "- Motor: SQLite vía DATABASE_URL (`sqlite:///./app.db` con `PRAGMA foreign_keys=ON` y WAL).\n"
        "- Tipos portables: SQLAlchemy estándar (`Uuid(as_uuid=True)`, `JSON`, `DateTime(timezone=True)`).\n"
        "- Migraciones: Alembic versionado (`render_as_batch=True`); `alembic upgrade head` al arrancar.\n"
        "- Prohibido usar `Base.metadata.create_all` como estrategia de producción.\n"
        "- No modificar migraciones publicadas; los cambios de esquema requieren una nueva revisión."
    ),
    tasks_prompt_persistence_rule=(
        "5. Persistencia: SQLite con SQLAlchemy 2.0 es el motor de persistencia y verificación; Alembic gestiona el esquema. "
        "Usa tipos portables (nunca `sqlalchemy.dialects.postgresql`) ni crees migraciones manualmente; KOSMO ejecutará autogenerate y validará con SQLite.\n"
    ),
    design_system_steering_line="- Convenciones tecnológicas obligatorias (Steering: FastAPI, React + Vite, SQLite + Alembic, TypeScript).\n  La verificación de KOSMO se ejecuta contra SQLite efímero; no crees migraciones manuales.",
    tasks_system_phase1_target="The target is SQLite on Render via DATABASE_URL (use portable SQLAlchemy column types only, never vendor-specific dialect types).",
    technical_requirements_db_rules=(
        "- Persistence and verification run on SQLite (via `DATABASE_URL` with `PRAGMA foreign_keys=ON` and WAL). "
        "Schema is managed via Alembic (`render_as_batch=True`); use portable SQLAlchemy types (never `sqlalchemy.dialects.postgresql`) and never use `Base.metadata.create_all` in production.\n"
        "- Do not run manual migrations or leave `.db` test files in the repository.\n"
    ),
    remediation_migration_hint=(
        "5. If the failure is in SQLite/Alembic migrations:\n"
        "   - Ensure all models are importable from `backend.*.models` and NEVER use `sqlalchemy.dialects.postgresql`.\n"
        "   - Assign explicit `name=\"fk_...\"` for multiple/circular FKs so Alembic SQLite batch mode succeeds.\n"
        "   - Do not delete or rewrite prior migrations. Fix the models; KOSMO will re-run autogenerate.\n"
        "   - Never use `Base.metadata.create_all` in production to hide a missing migration.\n\n"
    ),
)

_POSTGRES_TARGET = DatabaseTarget(
    engine_id="postgres",
    label="PostgreSQL",
    runtime_display_name="PostgreSQL 16 · SQLAlchemy 2.0 · Alembic",
    migration_check_name="migrations postgres",
    include_psycopg=True,
    dockerfile_cmd=(
        'CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head '
        '&& uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]\n'
    ),
    deploy_rule_persistence=(
        "1. backend/database.py: read DATABASE_URL from env. Render production uses PostgreSQL; "
        "SQLite is only for isolated local unit tests; PostgreSQL is the production and verification engine. All SQLAlchemy models MUST inherit from backend.database.Base."
    ),
    deploy_rules_closing=(
        "15. SQLite is only for isolated local tests. Verification and Render use PostgreSQL.\n"
        "16. Never run migrations against SQLite or create `app.db` as a verification database. KOSMO uses an ephemeral PostgreSQL DB.\n"
    ),
    agents_db_rules=(
        "- Persistence: PostgreSQL on Render; SQLite only for isolated local tests. Never use `Base.metadata.create_all` in production.\n"
        "- Migrations: do not write migrations manually or run temporary `alembic revision/upgrade/downgrade`; KOSMO runs `alembic` deterministically at the end.\n"
        "- In `src/backend/tests/conftest.py`, read `TEST_DATABASE_URL` or `KOSMO_POSTGRES_DEV_URL` via `os.environ.get(...)` to run `pytest` against real PostgreSQL (falling back to SQLite only if unset), and clean PostgreSQL between tests with a single `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` (keeping per-table `DELETE` only for SQLite).\n\n"
    ),
    build_prompt_model_db_rule=(
        "for circular or multiple FKs between two tables assign an explicit `name=\"fk_...\"` (and `use_alter=True` on cycles) "
        "so `Base.metadata.drop_all` and Alembic on PostgreSQL work cleanly, "
        "match ORM `String(N)` max length to the TOTAL Pydantic regex max length (including prefixes like `\\+?` / fixed digits), "
        "apply `BeforeValidator(strip)` before `EmailStr` and reject whitespace-only strings or phone/code values without digits, "
        "normalize emails (`.strip().lower()`) and IDs/codes (`.strip()`), use `sa.String(N)` instead of `sa.Enum(..., native_enum=False)` for evolving status columns (validate values in Pydantic `Literal[...]` and services), never combine `nullable=False` with `ondelete=\"SET NULL\"`, and define `Index(..., unique=True, postgresql_nulls_not_distinct=True)` for nullable unique columns"
    ),
    build_prompt_deploy_summary=(
        "(PostgreSQL via `DATABASE_URL`, `CORSMiddleware` with `BACKEND_CORS_ORIGINS`, `GET /health`, `apiRequest` without `localhost`, "
    ),
    readme_deploy_note=(
        "El Blueprint crea PostgreSQL Free y conecta `DATABASE_URL` automáticamente.\n"
        "ATENCIÓN: PostgreSQL Free de Render expira a los 30 días. Para producción real,\n"
        "usa un plan pago o un PostgreSQL externo. El contenedor ejecuta\n"
        "`alembic upgrade head` al arrancar."
    ),
    steering_orm_line="- ORM: SQLAlchemy 2.0; PostgreSQL vía DATABASE_URL (SQLite solo en pruebas locales aisladas)",
    steering_db_section=(
        "- Desarrollo local: SQLite solo como respaldo aislado de pruebas.\n"
        "- Producción y verificación: PostgreSQL vía DATABASE_URL.\n"
        "- Migraciones: Alembic versionado; `alembic upgrade head` al arrancar.\n"
        "- Prohibido usar `Base.metadata.create_all` como estrategia de producción.\n"
        "- Prohibido verificar migraciones contra SQLite o crear `app.db` como base de verificación.\n"
        "- No modificar migraciones publicadas; los cambios de esquema requieren una nueva revisión."
    ),
    tasks_prompt_persistence_rule=(
        "5. Persistencia: PostgreSQL es el motor de producción y verificación; Alembic gestiona el esquema. "
        "No crees migraciones manualmente ni verifiques migraciones contra SQLite; KOSMO ejecutará autogenerate y validará con PostgreSQL.\n"
    ),
    design_system_steering_line="- Convenciones tecnológicas obligatorias (Steering: FastAPI, React + Vite, PostgreSQL + Alembic, TypeScript).\n  La verificación de KOSMO se ejecuta contra PostgreSQL efímero; no uses SQLite para validar migraciones.",
    tasks_system_phase1_target="The target is PostgreSQL on Render.",
    technical_requirements_db_rules=(
        "- Production and verification persistence run on PostgreSQL. SQLite is only for isolated local unit tests. Schema is managed via Alembic; never use `Base.metadata.create_all` in production.\n"
        "- Never run migrations against SQLite or create `app.db` as a verification database.\n"
    ),
    remediation_migration_hint=(
        "5. If the failure is in PostgreSQL/Alembic migrations:\n"
        "   - Ensure all models are importable from `backend.*.models`.\n"
        "   - Do not delete or rewrite prior migrations. Fix the models; KOSMO will re-run autogenerate.\n"
        "   - Never use `Base.metadata.create_all` in production to hide a missing migration.\n\n"
    ),
)

DB_TARGETS: dict[DbEngine, DatabaseTarget] = {
    "sqlite": _SQLITE_TARGET,
    "postgres": _POSTGRES_TARGET,
}


def resolve_db_engine(engine: str | None = None) -> DbEngine:
    """Resuelve el motor activo validado (default desde ``settings.codegen_db_engine``)."""
    raw = settings.codegen_db_engine if engine is None else engine
    cleaned = str(raw or "sqlite").strip().lower()
    if cleaned == "postgresql":
        cleaned = "postgres"
    if cleaned not in DB_TARGETS:
        raise ValueError(f"Motor de BD no soportado en CODEGEN_DB_ENGINE: {raw!r}")
    return cleaned  # type: ignore[return-value]


def get_db_target(engine: str | None = None) -> DatabaseTarget:
    """Fábrica simple: devuelve el ``DatabaseTarget`` para ``sqlite`` o ``postgres``."""
    return DB_TARGETS[resolve_db_engine(engine)]


def build_default_steering_markdown(engine: str | None = None) -> str:
    """Construye la constitución técnica por defecto acorde al motor de BD configurado."""
    target = get_db_target(engine)
    return f"""## Convenciones Tecnológicas del Proyecto

### Frontend
- Framework: React 19 con Vite
- Lenguaje: TypeScript estricto
- Estilos: TailwindCSS v4
- Iconos: lucide-react
- Ruteo: react-router-dom@6
- Cliente API: Todo consumo de red debe realizarse mediante `apiRequest` en `src/api/client.ts` usando la variable de entorno `VITE_API_URL`. Prohibido terminantemente hardcodear URLs con `localhost` o `127.0.0.1`.
- Estilo visual: rounded-2xl, shadow-sm, bg-slate-50, text-slate-900, transition-all

### Backend
- Framework: FastAPI
{target.steering_orm_line}
- Validación: Pydantic v2
- Health Check: Endpoint GET `/health` obligatorio devolviendo {{"status": "ok"}}
- CORS: Middleware CORSMiddleware habilitado leyendo BACKEND_CORS_ORIGINS y soportando subdominios de despliegue en la nube (*.onrender.com)

### Base de Datos
{target.steering_db_section}

### API
- Estilo: REST
- Formato: JSON
- Autenticación: La define el contrato de cada spec; si el diseño incluye auth, implementar el mecanismo indicado de forma local con endpoints seguros y documentar sus dependencias.

### Entorno y Despliegue
- Compatible con ejecución local y despliegue autónomo en la nube (Render Blueprint)
- Sin dependencias de servicios externos obligatorios; totalmente autocontenido
"""


def ui_language_policy(content_language: str | None = "es") -> str:
    """Explicit UI/domain language policy for codegen LLM prompts (sandwich pattern)."""
    lang = "en" if str(content_language or "").strip().lower() == "en" else "es"
    lang_name = "English" if lang == "en" else "Spanish"
    return (
        f"PROJECT UI & DOMAIN LANGUAGE: {lang_name} ({lang}).\n"
        f"- ALL user-facing text — page titles, navigation links, buttons, form labels, placeholders, "
        f"table headers, badges, empty-state messages, validation messages, and HTTP error `detail` strings — "
        f"MUST be written strictly in {lang_name}.\n"
        f"- Keep internal code identifiers (file/folder names, classes, functions, TypeScript types, comments, "
        f"and test names) in clean English, EXCEPT preserve existing upstream table/column/API/route names "
        f"on incremental specs so cross-module contracts never break."
    )
