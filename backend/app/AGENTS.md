# `backend/app` — aplicación FastAPI

## Punto de entrada y flujo

`main.py` construye `FastAPI`, configura CORS, expone `GET /health`, `GET /providers/catalog` y registra los routers de autenticación, proyectos, claves API, agentes, GitHub, quality gates, codegen y monitoreo. `core/` contiene configuración/criptografía/errores/catálogo de proveedores, `db/` crea clientes Supabase y `modules/` contiene rebanadas de negocio.

## Reglas de diseño

- Mantén los módulos independientes: `router.py` transporta HTTP, `schemas.py` define payloads y `service.py` implementa casos de uso.
- Protege rutas de usuario con `Depends(get_current_user)` y propaga el `access_token` hacia los servicios que consultan datos del usuario.
- Respeta los nombres de tablas, columnas y llaves de documentos ya persistidos; una modificación de contrato requiere revisar migraciones, UI y consumidores de agentes.
- Añade routers al `create_app()` de `main.py` una única vez. No importes módulos que no tengan fuente versionada.

## Antes de editar

Revisa las guías de `core/`, `db/` y el submódulo de `modules/` afectado. Para una nueva capacidad, define primero su esquema, autorización, errores, prueba y la actualización frontend necesaria.
