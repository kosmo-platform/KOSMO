# `backend/app` — aplicación FastAPI

## Punto de entrada y flujo

`main.py` construye `FastAPI`, configura CORS, expone `GET /health`, `GET /providers/catalog` y registra los routers de autenticación, proyectos (incl. `translation_router`), claves API, agentes, GitHub, quality gates, codegen, despliegues y monitoreo. `core/` contiene configuración/criptografía/errores/workspace/catálogo de proveedores, `db/` provee infraestructura SQLAlchemy 2.0 ORM sobre PostgreSQL, y `modules/` contiene las rebanadas de negocio estructuradas por funcionalidad (Package-by-Feature).

## Reglas de diseño

- Mantén la arquitectura en capas estandarizada por módulo: `models.py` (entidades ORM tipadas) → `repository.py` (persistencia y queries relacionales) → `schemas.py` (DTOs y validación Pydantic) → `service.py` (casos de uso y orquestación) → `router.py` (transporte HTTP).
- Protege rutas privadas con `Depends(get_current_user)`. Las operaciones de base de datos se ejecutan a través de repositorios inyectando o abriendo sesiones de `app.db.session` (`get_db_session()`, `get_db_context()` o `get_sync_session()`).
- Respeta los esquemas de tablas, tipos de columnas y claves de documentos; cualquier cambio de modelo debe reflejarse en migraciones SQL y en los esquemas de frontend.
- Añade routers al `create_app()` de `main.py` una única vez. No importes módulos que no tengan fuente versionada.

## Antes de editar

Revisa las guías de `core/`, `db/` y el submódulo de `modules/` afectado. Para una nueva capacidad, define primero su modelo/esquema relacional, autorización, servicio, prueba y la actualización frontend correspondiente.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Gestión Centralizada de Excepciones y Fuga de Información:**
   - *Amenaza:* Divulgación involuntaria de trazas de ejecución, cadenas de conexión de base de datos o lógica interna mediante excepciones no atrapadas en endpoints HTTP.
   - *Prevención:* En `main.py`, el manejador global de excepciones registra la traza completa internamente mediante el logger del sistema y responde al cliente con código 500, un identificador opaco `error_id` (primeros 8 caracteres de un UUIDv4) y un mensaje genérico en producción (cuando `app_env != "production"`, incluye `: {exc}` en `detail`).
2. **Defensa en Profundidad Multi-Inquilino:**
   - *Amenaza:* Elusión de controles de acceso si un endpoint se registra sin autenticación o sin verificar el propietario del proyecto.
   - *Prevención:* Cada router en `modules/` debe exigir `Depends(get_current_user)` en rutas protegidas y validar la pertenencia de proyectos mediante `assert_project_owner` o `get_authorized_project`.
3. **Limitación de Tasa (Rate Limiting) Global:**
   - *Amenaza:* Ataques de denegación de servicio (DoS) o fuerza bruta contra la aplicación.
   - *Prevención:* Se aplica el decorador `@rate_limit` de `app.core.limiter` en todas las rutas públicas y sensibles con cuotas diferenciadas (10 req/min para autenticación, codegen y flujos LLM; 30-60 req/min para operaciones CRUD).

---

## Estado actual de seguridad y ejecución

- Auth: access JWT en cliente, refresh rotativo en cookie `HttpOnly`, `users.token_version` y comprobación de `is_active`.
- Rate limiting: hash completo del JWT, cuota por cuenta en login/register y `X-Forwarded-For` solo desde proxies configurados.
- Codegen: runner DinD dedicado con contenedor persistente, sandbox BD seleccionable vía `CODEGEN_DB_ENGINE` (`SqliteSandbox` por defecto con `sqlite`, o `PostgresSandbox` dual con `postgres`), `SandboxVerifier` sin secretos y entrega con advertencias tras agotar remediaciones.
- DB: bootstrap SQL + Alembic; head actual **`20261120_0001`** (`ensure_provider_models`, precedida por `20261119_2330` y `20261111_2030`).
