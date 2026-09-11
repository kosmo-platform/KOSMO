# Backend — guía para agentes

## Responsabilidad

`backend/` aloja la API FastAPI de SDD-PIIF. Orquesta la persistencia relacional directa en PostgreSQL mediante SQLAlchemy 2.0 ORM y el Patrón Repositorio, autenticación JWT con Supabase GoTrue, gestión de proyectos, especificaciones, preferencias de agentes, claves cifradas, calidad de especificaciones y generación de código. `app/main.py` crea la aplicación y monta los routers bajo el prefijo configurado (actualmente `/api/v1`).

## Estructura

- `app/`: código ejecutable (capas `core/`, `db/` y `modules/`); consulta su guía antes de cambios internos.
- `migrations/`: scripts SQL de evolución de base de datos y políticas RLS en Supabase.
- `tests/`: pruebas unitarias y de integración de agentes, calidad, codegen y propagación.
- `scripts/apply_migrations.py`: aplicador de migraciones que requiere `DATABASE_URL`.
- `framework-*-kit/`: contratos, prompts, rúbricas y esquemas de fases; son documentación/activos de framework, no sustitutos de rutas en ejecución.

El módulo `app/modules/codegen/` orquesta la generación de código con opencode (ver su AGENTS.md:
estrategias de entorno + motor, preflight, pipeline GitHub git-native y retención). Requiere `git` en el servidor.

## Convenciones

- Los routers deben validar entrada con esquemas Pydantic y delegar la lógica a servicios.
- La identidad del usuario se obtiene mediante `CurrentUser`/`get_current_user` vía validación del token JWT con Supabase Auth.
- La persistencia de datos se gestiona exclusivamente a través de **SQLAlchemy 2.0 ORM** y los **repositorios modulares** (`app/modules/*/repository.py`). El aislamiento multi-inquilino se garantiza a nivel de consultas filtrando por `owner_id` y `project_id`.
- La gestión de sesiones de base de datos se realiza mediante las herramientas de `app/db/session.py` (`get_db_session()` para FastAPI, `get_db_context()` para tareas async y `get_sync_session()` para hilos de agentes).
- Centraliza configuración en `app/core/config.py` y errores HTTP en `app/core/errors.py`.
- Trata las API keys como datos secretos: los endpoints devuelven valores enmascarados, no los escribas en logs ni documentación.
- No agregues un router sin registrarlo deliberadamente en `app/main.py` y sin revisar CORS, autenticación y contrato de respuesta.

## Comandos

```powershell
python -m ruff format --check .
python -m ruff check .
pytest
python scripts/apply_migrations.py
```

Usa el último comando solo con una `DATABASE_URL` autorizada y para migraciones ya revisadas; las migraciones no se reescriben después de aplicarse.
