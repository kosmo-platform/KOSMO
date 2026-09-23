# Capa de Base de Datos y Persistencia — Guía para agentes (`backend/app/db/`)

## Responsabilidad

Este subdirectorio gestiona la infraestructura de persistencia relacional en PostgreSQL para KOSMO. Provee los motores de conexión de SQLAlchemy 2.0, las fábricas de sesiones (asíncronas y síncronas), la clase base declarativa común y el punto de enlace con el sistema de migraciones de Alembic.

---

## Componentes y Archivos

- `base.py`:
  Declara `Base = declarative_base()`, la clase base de la cual heredan todos los modelos ORM de la aplicación.
- `models.py`:
  Registro central de modelos (`Central ORM Registry`). Re-exporta todos los modelos de los módulos (`User`, `Profile`, `Project`, `Spec`, `Document`, etc.) para asegurar que `Base.metadata` esté 100% poblado antes de inicializar la aplicación o ejecutar migraciones con Alembic.
- `session.py`:
  Gestiona los motores y el ciclo de vida de las sesiones de SQLAlchemy:
  - `resolve_database_url()`: Traduce la URL de conexión al driver asíncrono (`postgresql+asyncpg://`).
  - `resolve_sync_database_url()`: Traduce la URL de conexión al driver síncrono (`postgresql+psycopg://`), respetando `DATABASE_URL_SYNC` y transformando URLs `postgresql+asyncpg://` o `sqlite+aiosqlite://`.
  - `get_async_engine()`: Motor asíncrono con `pool_pre_ping=True`. Si `DB_PROVIDER=supabase` o se detecta el pooler en el puerto 6543, inyecta `statement_cache_size=0`.
  - `get_sync_engine()`: Motor síncrono para operaciones bloqueantes y herramientas de agentes.
  - `get_db_session()`: Generador de dependencia para FastAPI (`AsyncSession`), requiere commit explícito en rutas con mutaciones.
  - `get_db_context()`: Administrador de contexto asíncrono (`async with`) con auto-commit para tareas en segundo plano.
  - `get_sync_session()`: Administrador de contexto síncrono (`with`) con auto-commit para hilos síncronos de LangChain / ThreadPoolExecutor.
- `supabase.py`:
  Fábrica para clientes de Supabase (`Client`), con configuración de certificados SSL para desarrollo en Windows y clientes autenticados con JWT (`get_supabase_user_client`).

---

## Flujo de Migraciones con Alembic

Alembic es la **única fuente de verdad** para el esquema de la base de datos:

1. **Configuración (`backend/alembic.ini`):** Configurado con plantilla de nombres con timestamp (`YYYYMMDD_HHMM_rev_slug.py`) y zona horaria UTC.
2. **Runner (`backend/alembic/env.py`):** Importa `app.db.models` para cargar `target_metadata = Base.metadata` y resuelve dinámicamente la URL con `resolve_sync_database_url()`.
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

---

## Modos de Proveedor de Base de Datos (`DB_PROVIDER`)

- `DB_PROVIDER=postgres` (Default):
  Utilizado para PostgreSQL local en Docker (`kosmo_db`), servidores privados (VPS) o bases de datos autohospedadas. Utiliza la caché de sentencias preparada de PostgreSQL para máximo rendimiento.
- `DB_PROVIDER=supabase`:
  Utilizado cuando la base de datos es una instancia de Supabase en la nube. Adapta la conexión a las restricciones del pooler de transacciones Supavisor (puerto 6543).

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Paridad de Seguridad y Omisión de RLS (Bypass):**
   - *Amenaza:* Las conexiones directas de SQLAlchemy utilizando la URL de conexión administrativa o de aplicación en PostgreSQL operan con privilegios que omiten las políticas de Row Level Security (RLS). Si un desarrollador confía ciegamente en RLS sin filtrar por `owner_id` en el código, los usuarios podrán leer y modificar registros ajenos.
   - *Prevención:* Todas las consultas relacionales ejecutadas mediante sesiones de `session.py` deben incluir explícitamente el filtro `where(Project.owner_id == uuid.UUID(user_id))` o validar la pertenencia mediante `assert_project_owner()`. El código de la aplicación es el guardián principal de multi-tenancy.
2. **Prevención de SQL Injection y Sentencias Parametrizadas:**
   - *Amenaza:* Inyección de SQL arbitrario al concatenar cadenas en consultas o filtros.
   - *Prevención:* Se prohíbe terminantemente la interpolación de cadenas o f-strings en `session.execute(text(...))`. Todas las consultas textuales deben utilizar parámetros ligados (:param) y tipos nativos o constructores de sentencias `select()`, `update()` e `insert()` de SQLAlchemy 2.0.
3. **Aislamiento en Transaction Pooler (`statement_cache_size=0`):**
   - *Amenaza:* Colisión o fuga de estado de sentencias preparadas entre conexiones compartidas en Supavisor.
   - *Prevención:* En `session.py`, `get_async_engine()` detecta automáticamente conexiones al pooler (puerto 6543) o `DB_PROVIDER=supabase` y fuerza `statement_cache_size=0` para evitar referencias cruzadas entre sesiones.
