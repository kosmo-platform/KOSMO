# `app/db` — infraestructura de persistencia y base de datos

## Responsabilidad

Este módulo provee la capa central de acceso a base de datos de la aplicación mediante **SQLAlchemy 2.0 ORM** conectado directamente a PostgreSQL (`DATABASE_URL`), complementado con el cliente de autenticación de Supabase para la verificación de identidad (JWT).

## Estructura de archivos

- `base.py`: Define la clase base declarativa `Base(DeclarativeBase)` de SQLAlchemy 2.0 utilizada por todos los modelos del sistema.
- `session.py`: Gestión centralizada de motores y sesiones de base de datos:
  - **Motores Singleton**: `get_async_engine()` y `get_sync_engine()` con `@lru_cache`, `pool_pre_ping=True`, y `statement_cache_size=0` para compatibilidad estricta con el Transaction Pooler de Supabase (Supavisor, puerto 6543).
  - **`get_db_session()`**: Generador asíncrono (`AsyncSession`) como dependencia de FastAPI por request (`yield session`). Nota: no autocomitea al salir; endpoints que mutan datos deben llamar `await session.commit()`.
  - **`get_db_context()`**: Context manager asíncrono con commit automático al completar exitosamente; diseñado para background tasks, CLI y workers.
  - **`get_sync_session()`**: Context manager síncrono (`Session`) para herramientas de agentes LangGraph que se ejecutan en hilos síncronos en background.
- `models.py`: Registro central que importa y re-exporta todos los modelos declarativos de los módulos (`Project`, `Spec`, `SpecDependency`, `Document`, `Deployment`, `Checklist`, `AnalysisReport`, `ClarifySession`, `AgentConfig`, `ChatMessage`, `TokenUsageLog`, `ApiKey`, `Profile`), garantizando la detección integral por Alembic y el motor ORM.
- `supabase.py`: Configuración de clientes de Supabase dedicados a la capa de autenticación (GoTrue):
  - `get_supabase_client()`: Cliente anónimo público.
  - `get_supabase_user_client(access_token)`: Cliente autenticado para verificación de tokens JWT y recuperación de perfil de usuario en `auth/dependencies.py`.
  - `get_supabase_admin_client()`: Cliente administrativo con service-role key para tareas operativas puntuales.

## Reglas de desarrollo

1. **Persistencia mediante ORM**: Toda nueva entidad o consulta a tablas de datos debe implementarse mediante modelos declarativos de SQLAlchemy en su respectivo módulo (`app/modules/<feature>/models.py`) y registrarse en `app/db/models.py`.
2. **Uso de Repositorios**: Los servicios y routers no deben construir consultas SQL directas ni llamar a PostgREST (`client.table()`); deben delegar el acceso al repositorio correspondiente (`app/modules/<feature>/repository.py`).
3. **Compatibilidad con Supavisor**: Nunca habilites `statement_cache_size > 0` en los motores asíncronos (`asyncpg`), ya que causa colisiones de prepared statements en Transaction Poolers.
4. **Contextos de sesión adecuados**:
   - En rutas FastAPI async: usa `get_db_session()` o `get_db_context()`.
   - En herramientas de LangChain / hilos de agentes: usa `with get_sync_session() as session:`.
