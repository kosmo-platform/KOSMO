# Capa de Base de Datos y Persistencia — Guía para agentes (`backend/app/db/`)

## Responsabilidad

Este subdirectorio gestiona la infraestructura de persistencia relacional en PostgreSQL para KOSMO. Provee los motores de conexión de SQLAlchemy 2.0, las fábricas de sesiones (asíncronas y síncronas), la clase base declarativa común y el punto de enlace con el sistema de migraciones de Alembic.

---

## Componentes y Archivos

- `base.py`:
  Declara `Base = declarative_base()`, la clase base de la cual heredan todos los modelos ORM de la aplicación.
- `models.py`:
  Registro central de modelos (`Central ORM Registry`). Re-exporta los 16 modelos ORM (`User`, `Profile`, `ProviderModel`, `ModelPricingRate`, `Project`, `Spec`, `SpecDependency`, `Document`, `AgentConfig`, `ChatMessage`, `TokenUsageLog`, `ClarifySession`, `AnalysisReport`, `Checklist`, `ApiKey`, `Deployment`) para asegurar que `Base.metadata` esté 100% poblado antes de inicializar la aplicación o ejecutar migraciones con Alembic.
- `session.py`:
  Gestiona los motores y el ciclo de vida de las sesiones de SQLAlchemy:
  - `resolve_database_url()`: Traduce la URL de conexión al driver asíncrono (`postgresql+asyncpg://`).
  - `resolve_sync_database_url()`: Traduce la URL de conexión al driver síncrono (`postgresql+psycopg://`), respetando `DATABASE_URL_SYNC` y transformando URLs `postgresql+asyncpg://` o `sqlite+aiosqlite://`.
  - `get_async_engine()`: Motor asíncrono con `pool_pre_ping=True`.
  - `get_sync_engine()`: Motor síncrono para operaciones bloqueantes y herramientas de agentes.
  - `get_db_session()`: Generador de dependencia para FastAPI (`AsyncSession`), requiere commit explícito en rutas con mutaciones.
  - `get_db_context()`: Administrador de contexto asíncrono (`async with`) con auto-commit para tareas en segundo plano.
  - `get_sync_session()`: Administrador de contexto síncrono (`with`) con auto-commit para hilos síncronos de LangChain / ThreadPoolExecutor.

---

## Flujo de Migraciones

El esquema tiene dos capas compatibles:

- `backend/migrations/*.sql`: bootstrap histórico que aplica `scripts/apply_migrations.py` al crear una instalación Docker; no se edita una vez aplicado.
- `backend/alembic/versions/*`: evolución incremental y fuente de verdad para cambios posteriores. `alembic/env.py` importa `app.db.models` para poblar `Base.metadata`.

Nunca apliques SQL manual a una base existente; usa una revisión Alembic nueva.

1. **Configuración (`backend/alembic.ini`):** Plantilla de nombres con timestamp (`YYYYMMDD_HHMM_rev_slug.py`) y zona horaria UTC.
2. **Runner (`backend/alembic/env.py`):** Importa `app.db.models` para cargar `target_metadata = Base.metadata`; resuelve la URL con `resolve_sync_database_url()`. La cadena actual tras `20261111_0001` y `20261111_0002` (`users.token_version`) llega hasta **`20261120_0001`** (`ensure_provider_models`, precedida por `20261119_2330` `model_pricing_rates`, `20261111_2030` `technical_requirements` y `f8d7007fb0cb` `admitir_specs_en_documentos`).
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
6. **Migraciones de datos/auth:** `20261111_0001` hace backfill de usuarios de compatibilidad y elimina solo las FKs de tablas KOSMO hacia `auth.users`; `20261111_0002` añade `token_version` para revocar tokens.

---

## Motor de Base de Datos (PostgreSQL)

Utilizado para PostgreSQL local en Docker (`kosmo_db`), servidores privados (VPS) o bases de datos autohospedadas. Utiliza la caché de sentencias preparada de PostgreSQL para máximo rendimiento.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Paridad de Seguridad y Omisión de RLS (Bypass):**
   - *Amenaza:* Las conexiones directas de SQLAlchemy utilizando la URL de conexión administrativa o de aplicación en PostgreSQL operan con privilegios que omiten las políticas de Row Level Security (RLS). Si un desarrollador confía ciegamente en RLS sin filtrar por `owner_id` en el código, los usuarios podrán leer y modificar registros ajenos.
   - *Prevención:* Todas las consultas relacionales ejecutadas mediante sesiones de `session.py` deben incluir explícitamente el filtro `where(Project.owner_id == uuid.UUID(user_id))` o validar la pertenencia mediante `assert_project_owner()`. El código de la aplicación es el guardián principal de multi-tenancy.
2. **Prevención de SQL Injection y Sentencias Parametrizadas:**
   - *Amenaza:* Inyección de SQL arbitrario al concatenar cadenas en consultas o filtros.
   - *Prevención:* Se prohíbe terminantemente la interpolación de cadenas o f-strings en `session.execute(text(...))`. Todas las consultas textuales deben utilizar parámetros ligados (:param) y tipos nativos o constructores de sentencias `select()`, `update()` e `insert()` de SQLAlchemy 2.0.
3. **Dimensionamiento y Prevención de Agotamiento de Conexiones (`session.py`):**
   - *Amenaza:* Agotamiento de conexiones concurrentes (`QueuePool limit reached`) bajo tráfico simultáneo de múltiples usuarios o subagentes en ejecución paralela.
   - *Prevención:* Ambos motores (`get_async_engine()` y `get_sync_engine()`) configuran `pool_size=20, max_overflow=20, pool_timeout=30, pool_pre_ping=True`, permitiendo hasta 40 conexiones simultáneas por motor con reciclado proactivo de conexiones muertas.
