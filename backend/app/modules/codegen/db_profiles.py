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
    migration_check_name: str
    default_database_url: str
    include_psycopg: bool
    requires_nulls_not_distinct_gate: bool
    forbid_postgres_dialects_gate: bool
    dockerfile_cmd: str
    database_url_missing_warning: str
    conftest_missing_env_warning: str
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
    migration_check_name="migrations sqlite",
    default_database_url="sqlite:///./app.db",
    include_psycopg=False,
    requires_nulls_not_distinct_gate=False,
    forbid_postgres_dialects_gate=True,
    dockerfile_cmd=(
        'CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head '
        '&& uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]\n'
    ),
    database_url_missing_warning="La BD no lee DATABASE_URL del entorno",
    conftest_missing_env_warning=(
        "src/backend/tests/conftest.py hardcodea `sqlite` e ignora `TEST_DATABASE_URL`/`DATABASE_URL`; "
        "lee la URL del entorno y usa un archivo SQLite temporal (tempfile/tmp_path) como fallback."
    ),
    deploy_rule_persistence=(
        "1. backend/database.py: usa DATABASE_URL del entorno (por defecto SQLite embebido `sqlite:///./app.db` con "
        "`PRAGMA foreign_keys=ON` y modo WAL). SQLite es el motor de persistencia y verificación. Todos los modelos "
        "SQLAlchemy del módulo deben heredar de backend.database.Base usando tipos SQLAlchemy portables "
        "(`Uuid(as_uuid=True)`, `JSON`, `DateTime(timezone=True)`, `String(N)` — PROHIBIDO `sqlalchemy.dialects.postgresql`)."
    ),
    deploy_rules_closing=(
        "15. El motor objetivo es SQLite vía `DATABASE_URL` (`sqlite:///./app.db` en Render). Usa SQLAlchemy estándar "
        "compatible con SQLite y Alembic `render_as_batch=True`.\n"
        "16. No ejecutes migraciones temporales ni crees archivos `.db` dentro del repositorio como artefacto de verificación; "
        "KOSMO valida Alembic y E2E contra una BD SQLite efímera aislada.\n"
    ),
    agents_db_rules=(
        "- Persistencia: SQLite vía `DATABASE_URL` (local y Render). Usa tipos estándar SQLAlchemy (NO `sqlalchemy.dialects.postgresql`) y no uses `Base.metadata.create_all` en producción.\n"
        "- Migraciones: no escribas migraciones manualmente ni ejecutes `alembic revision/upgrade/downgrade` temporales en tu turno; KOSMO corre `alembic` con `render_as_batch=True` al terminar.\n"
        "- Concurrencia SQLite: no dependas únicamente de `.with_for_update()` (es no-op en SQLite); garantiza unicidad con `UniqueConstraint`/`Index(..., unique=True)` + `try/except IntegrityError -> 409`.\n"
        "- En `src/backend/tests/conftest.py`, lee `TEST_DATABASE_URL` o `DATABASE_URL` del entorno (usando un archivo SQLite temporal con `tempfile` como fallback si no están definidas), crea el esquema en fixture de sesión y limpia entre tests con `DELETE` en orden inverso de tablas (`reversed(Base.metadata.sorted_tables)`), nunca `TRUNCATE ... CASCADE`.\n\n"
    ),
    build_prompt_model_db_rule=(
        "usa tipos SQLAlchemy portables (`sa.Uuid(as_uuid=True)`, `sa.JSON`, `sa.DateTime(timezone=True)`, nunca `sqlalchemy.dialects.postgresql.*`), "
        "si existen FKs mutuas/circulares o múltiples FKs entre dos tablas asigna un `name=\"fk_...\"` explícito (y `use_alter=True` si hay ciclo) "
        "para que `Base.metadata.drop_all` y Alembic batch mode en SQLite funcionen sin errores de constraint sin nombre, "
        "sincroniza `String(N)` ORM con la longitud máxima TOTAL del regex Pydantic (incluyendo prefijos como `\\+?` / dígitos fijos), "
        "aplica `BeforeValidator(strip)` antes de `EmailStr` y rechaza strings con solo espacios o teléfonos/códigos sin dígitos, "
        "normaliza emails (`.strip().lower()`) e IDs/códigos (`.strip()`), usa `sa.String(N)` en lugar de `sa.Enum(..., native_enum=False)` para columnas de estado evolutivas (valida valores en Pydantic `Literal[...]` y servicios para que Alembic no deje `CHECK` constraints desfasados en SQLite), nunca combines `nullable=False` con `ondelete=\"SET NULL\"`, y recuerda que SQLite permite múltiples `NULL` en índices `unique=True`: "
        "usa `sqlite_where=sa.text(\"col IS NOT NULL\")` para unicidad parcial no nula o valida unicidad/singleton explícitamente en servicios"
    ),
    build_prompt_deploy_summary=(
        "(SQLite vía `DATABASE_URL`, `CORSMiddleware` con `BACKEND_CORS_ORIGINS`, `GET /health`, `apiRequest` sin `localhost`, "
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
        "- La persistencia de ejecución y verificación es SQLite (vía `DATABASE_URL` con `PRAGMA foreign_keys=ON` y WAL). "
        "El esquema se gestiona con migraciones Alembic (`render_as_batch=True`); usa tipos portables SQLAlchemy (nunca `sqlalchemy.dialects.postgresql`) y no uses `Base.metadata.create_all` como estrategia de producción.\n"
        "- No ejecutes migraciones manuales ni dejes archivos `.db` de prueba dentro del repositorio.\n"
    ),
    remediation_migration_hint=(
        "5. Si el fallo es de migraciones SQLite/Alembic:\n"
        "   - Asegúrate de que todos los modelos sean importables desde `backend.*.models` y NO usen `sqlalchemy.dialects.postgresql`.\n"
        "   - Asigna `name=\"fk_...\"` explícito si hay FKs múltiples/circulares para compatibilidad con Alembic batch mode en SQLite.\n"
        "   - No borres ni reescribas migraciones anteriores. Corrige los modelos; KOSMO volverá a autogenerar.\n"
        "   - No uses `Base.metadata.create_all` para ocultar una migración ausente.\n\n"
    ),
)

_POSTGRES_TARGET = DatabaseTarget(
    engine_id="postgres",
    label="PostgreSQL",
    migration_check_name="migrations postgres",
    default_database_url="sqlite:///./app.db",
    include_psycopg=True,
    requires_nulls_not_distinct_gate=True,
    forbid_postgres_dialects_gate=False,
    dockerfile_cmd=(
        'CMD ["sh", "-c", "alembic -c backend/alembic.ini upgrade head '
        '&& uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]\n'
    ),
    database_url_missing_warning="La BD no lee DATABASE_URL del entorno (Render usa PostgreSQL)",
    conftest_missing_env_warning=(
        "src/backend/tests/conftest.py hardcodea `sqlite` e ignora `TEST_DATABASE_URL`/`KOSMO_POSTGRES_DEV_URL`; "
        "lee la URL del entorno y usa SQLite solo como fallback."
    ),
    deploy_rule_persistence=(
        "1. backend/database.py: usa DATABASE_URL del entorno. En producción Render usa PostgreSQL; "
        "SQLite solo se usa en pruebas locales aisladas; PostgreSQL es el motor de producción y verificación. Todos los modelos SQLAlchemy del módulo deben heredar de backend.database.Base."
    ),
    deploy_rules_closing=(
        "15. SQLite solo se usa para pruebas locales aisladas. La verificación y Render usan PostgreSQL.\n"
        "16. No ejecutes migraciones contra SQLite ni crees `app.db` como base de verificación. KOSMO usa un PostgreSQL efímero.\n"
    ),
    agents_db_rules=(
        "- Persistencia: PostgreSQL en Render; SQLite solo para pruebas locales aisladas. No uses `Base.metadata.create_all` en producción.\n"
        "- Migraciones: no escribas migraciones manualmente ni ejecutes `alembic revision/upgrade/downgrade` temporales en tu turno; KOSMO corre `alembic` determinísticamente al terminar.\n"
        "- En `src/backend/tests/conftest.py`, lee `TEST_DATABASE_URL` o `KOSMO_POSTGRES_DEV_URL` para ejecutar `pytest` contra PostgreSQL real (SQLite solo como fallback si no están definidas), y limpia PostgreSQL entre tests con un único `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` (dejando `DELETE` por tabla solo para SQLite).\n\n"
    ),
    build_prompt_model_db_rule=(
        "si existen FKs mutuas/circulares o múltiples FKs entre dos tablas asigna un `name=\"fk_...\"` explícito (y `use_alter=True` si hay ciclo) "
        "para que `Base.metadata.drop_all` y Alembic en PostgreSQL funcionen sin errores de constraint sin nombre, "
        "sincroniza `String(N)` ORM con la longitud máxima TOTAL del regex Pydantic (incluyendo prefijos como `\\+?` / dígitos fijos), "
        "aplica `BeforeValidator(strip)` antes de `EmailStr` y rechaza strings con solo espacios o teléfonos/códigos sin dígitos, "
        "normaliza emails (`.strip().lower()`) e IDs/códigos (`.strip()`), usa `sa.String(N)` en lugar de `sa.Enum(..., native_enum=False)` para columnas de estado evolutivas (valida valores en Pydantic `Literal[...]` y servicios), nunca combines `nullable=False` con `ondelete=\"SET NULL\"`, y define `Index(..., unique=True, postgresql_nulls_not_distinct=True)` si hay columnas nullable"
    ),
    build_prompt_deploy_summary=(
        "(PostgreSQL vía `DATABASE_URL`, `CORSMiddleware` con `BACKEND_CORS_ORIGINS`, `GET /health`, `apiRequest` sin `localhost`, "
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
        "- La persistencia de producción y verificación es PostgreSQL. SQLite solo se usa en pruebas locales aisladas. El esquema se gestiona con migraciones Alembic; no uses `Base.metadata.create_all` como estrategia de producción.\n"
        "- No ejecutes migraciones contra SQLite ni crees `app.db` como base de verificación.\n"
    ),
    remediation_migration_hint=(
        "5. Si el fallo es de migraciones PostgreSQL/Alembic:\n"
        "   - Asegúrate de que todos los modelos sean importables desde `backend.*.models`.\n"
        "   - No borres ni reescribas migraciones anteriores. Corrige los modelos; KOSMO volverá a autogenerar.\n"
        "   - No uses `Base.metadata.create_all` para ocultar una migración ausente.\n\n"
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
