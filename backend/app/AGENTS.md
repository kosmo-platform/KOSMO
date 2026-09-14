# `backend/app` — aplicación FastAPI

## Punto de entrada y flujo

`main.py` construye `FastAPI`, configura CORS, expone `GET /health`, `GET /providers/catalog` y registra los routers de autenticación, proyectos, claves API, agentes, GitHub, quality gates, codegen, despliegues y monitoreo. `core/` contiene configuración/criptografía/errores/catálogo de proveedores, `db/` provee infraestructura SQLAlchemy 2.0 ORM y soporte de conectividad multi-entorno (PostgreSQL local o Supabase Cloud), y `modules/` contiene las rebanadas de negocio estructuradas por funcionalidad (Package-by-Feature).

## Reglas de diseño

- Mantén la arquitectura en capas estandarizada por módulo: `models.py` (entidades ORM tipadas) → `repository.py` (persistencia y queries relacionales) → `schemas.py` (DTOs y validación Pydantic) → `service.py` (casos de uso y orquestación) → `router.py` (transporte HTTP).
- Protege rutas privadas con `Depends(get_current_user)`. Las operaciones de base de datos se ejecutan a través de repositorios inyectando o abriendo sesiones de `app.db.session` (`get_db_session()`, `get_db_context()` o `get_sync_session()`).
- Respeta los esquemas de tablas, tipos de columnas y claves de documentos; cualquier cambio de modelo debe reflejarse en migraciones SQL y en los esquemas de frontend.
- Añade routers al `create_app()` de `main.py` una única vez. No importes módulos que no tengan fuente versionada.

## Antes de editar

Revisa las guías de `core/`, `db/` y el submódulo de `modules/` afectado. Para una nueva capacidad, define primero su modelo/esquema relacional, autorización, servicio, prueba y la actualización frontend correspondiente.
