# Capa de Base de Datos y Persistencia — Guía para agentes (`backend/app/db/`)

## Responsabilidad

Este subdirectorio gestiona la infraestructura de persistencia relacional en PostgreSQL para KOSMO. Provee los motores de conexión de SQLAlchemy 2.0, las fábricas de sesiones (asíncronas y síncronas), la clase base declarativa común y el punto de enlace con el sistema de migraciones de Alembic.

---

## Componentes y Archivos

- `base.py`:
  Declara `Base = declarative_base(metadata=MetaData(naming_convention=NAMING_CONVENTION))`, la clase base con convención estándar de nombres (`ix_`, `uq_`, `ck_`, `fk_`, `pk_`).
- `models.py`:
  Registro central de modelos (`Central ORM Registry`). Re-exporta los 15 modelos ORM (`User`, `ProviderModel`, `ModelPricingRate`, `Project`, `Spec`, `SpecDependency`, `Document`, `AgentConfig`, `ChatMessage`, `TokenUsageLog`, `ClarifySession`, `AnalysisReport`, `Checklist`, `ApiKey`, `Deployment`) para asegurar que `Base.metadata` esté 100% poblado antes de inicializar la aplicación o ejecutar migraciones con Alembic.
- `session.py`:
  Gestiona el motor síncrono y el ciclo de vida de sesiones de SQLAlchemy:
  - `resolve_sync_database_url()`: Traduce la URL de conexión al driver síncrono (`postgresql+psycopg://`), respetando `DATABASE_URL_SYNC` y transformando URLs `postgresql+asyncpg://` o `sqlite+aiosqlite://`.
  - `get_sync_engine()`: Motor síncrono con `pool_pre_ping=True`.
  - `get_sync_session()`: Administrador de contexto síncrono (`with`) con auto-commit para endpoints síncronos, tareas en segundo plano e hilos de LangGraph / `ThreadPoolExecutor`.

---

## Flujo de Migraciones

El esquema está consolidado en una sola capa declarativa + versionada:

- `docker/postgres/init.sql`: habilita la extensión `pgcrypto` al inicializar un contenedor PostgreSQL limpio.
- `backend/alembic/versions/*`: fuente única de verdad para crear y evolucionar el esquema en PostgreSQL. `alembic/env.py` importa `app.db.models` para poblar `Base.metadata`.

Nunca apliques SQL manual a una base existente; usa una revisión Alembic nueva.

1. **Configuración (`backend/alembic.ini`):** Plantilla de nombres con timestamp (`YYYYMMDD_HHMM_rev_slug.py`) y zona horaria UTC.
2. **Runner (`backend/alembic/env.py`):** Importa `app.db.models` para cargar `target_metadata = Base.metadata`; resuelve la URL con `resolve_sync_database_url()`. La cadena arranca en `cf06e128b2e6` (capaz de hacer bootstrap completo en bases vacías) y llega actualmente hasta **`20261214_0002`** (`normalize_postgres_schema_and_fks`, precedida por `20261214_0001` limpieza de legado Supabase, `20261208_0001`, `20261120_0001`, `20261119_2330`, `20261111_2030` y `f8d7007fb0cb`).
3. **Generación de Migraciones:**
   Tras modificar o agregar cualquier columna, relación o modelo en `app/modules/*/models.py`, ejecuta:
   ```bash
   alembic revision --autogenerate -m "describir_el_cambio"
   ```
4. **Aplicación:**
   ```bash
   alembic upgrade head
   ```
5. **Reversión (Rollback):**
   ```bash
   alembic downgrade -1
   ```
6. **Normalización y soberanía PostgreSQL (`20261214_0001` + `20261214_0002`):** Eliminan el esquema legacy `auth`, RLS/roles residuales y la tabla redundante `profiles` (fusionada en `public.users`), restauran FKs estrictas hacia `public.users(id)` y `projects(id)` (`ON DELETE CASCADE`), normalizan `agent_configs` con columna `project_id` y usan JSONB/checks/convenciones estándar (`ix_`, `uq_`, `fk_`, `ck_`).

---

## Motor de Base de Datos (PostgreSQL)

Utilizado para PostgreSQL local en Docker (`kosmo_db`), servidores privados (VPS) o bases de datos autohospedadas. Utiliza la caché de sentencias preparada de PostgreSQL para máximo rendimiento.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Prevención de Fuga entre Inquilinos (IDOR) en Capa de Aplicación:**
   - *Amenaza:* Con acceso directo desde la aplicación sin filtros estrictos por propietario, un usuario malicioso podría intentar consultar o modificar registros de otro inquilino usando su UUID.
   - *Prevención:* Todas las consultas relacionales ejecutadas mediante sesiones de `session.py` deben incluir explícitamente el filtro `where(Project.owner_id == uuid.UUID(user_id))` o validar la pertenencia mediante `assert_project_owner()`. El código de la aplicación es el guardián principal de multi-tenancy.
2. **Prevención de SQL Injection y Sentencias Parametrizadas:**
   - *Amenaza:* Inyección de SQL arbitrario al concatenar cadenas en consultas o filtros.
   - *Prevención:* Se prohíbe terminantemente la interpolación de cadenas o f-strings en `session.execute(text(...))`. Todas las consultas textuales deben utilizar parámetros ligados (:param) y tipos nativos o constructores de sentencias `select()`, `update()` e `insert()` de SQLAlchemy 2.0.
3. **Dimensionamiento y Prevención de Agotamiento de Conexiones (`session.py`):**
   - *Amenaza:* Agotamiento de conexiones concurrentes (`QueuePool limit reached`) bajo tráfico simultáneo de múltiples usuarios o subagentes en ejecución paralela.
   - *Prevención:* El motor síncrono (`get_sync_engine()`) configura `pool_size=20, max_overflow=20, pool_timeout=30, pool_pre_ping=True`, permitiendo hasta 40 conexiones simultáneas con reciclado proactivo de conexiones muertas.
