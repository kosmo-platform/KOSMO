# Backend — Guía para agentes

## Responsabilidad y Alcance

El directorio `backend/` alberga el núcleo de la API REST de KOSMO, construida con FastAPI y Python 3.12. Es responsable de:
1. Exponer la API HTTP bajo el prefijo configurado (`/api/v1`).
2. Gestionar la persistencia relacional en PostgreSQL mediante SQLAlchemy 2.0 ORM y repositorios modulares.
3. Garantizar el versionado y evolución del esquema de datos con Alembic como única fuente de verdad.
4. Resolver la autenticación y autorización mediante un patrón desacoplado (Local JWT/Bcrypt o Supabase GoTrue).
5. Orquestar los flujos de agentes inteligentes (LangGraph) para generación y validación de especificaciones, análisis de calidad (Quality Gates) y generación autónoma de código (`app/modules/codegen/`).

---

## Estructura Interna

```
backend/
├── alembic.ini                   # Archivo de configuración central de Alembic
├── alembic/                      # Entorno y revisiones de migraciones de base de datos
│   ├── env.py                    # Runner de migraciones conectado a Base.metadata
│   ├── script.py.mako            # Plantilla para generación de scripts de migración
│   └── versions/                 # Revisiones versionadas (0001_baseline_schema.py, ...)
├── app/
│   ├── main.py                   # Fábrica de aplicación FastAPI, middlewares (CORS) y montaje de routers
│   ├── core/                     # Configuración central (config.py), errores (errors.py), catálogo de LLMs
│   ├── db/                       # Base declarativa, sesiones SQLAlchemy (async/sync) y clientes
│   └── modules/                  # Módulos verticales orientados a dominio:
│       ├── auth/                 # Estrategia de autenticación, usuarios, perfiles y JWTs
│       ├── projects/             # Proyectos, specs, dependencias y documentos de fase
│       ├── agents/               # Ajustes de agentes LLM, chats y contabilidad de tokens
│       ├── codegen/              # Pipeline de generación de código (opencode y git-native)
│       ├── quality_gates/        # Checklists, reportes de análisis y clarificación interactiva
│       ├── deployments/          # Gestión de despliegues y estados
│       └── api_keys/             # Almacenamiento seguro cifrado (Fernet) de API keys de LLMs
├── Dockerfile                    # Definición de contenedor backend (Python 3.12-slim)
├── entrypoint.sh                 # Script de inicialización en contenedor (espera DB + alembic + uvicorn)
├── requirements.txt              # Dependencias fijadas del proyecto
└── tests/                        # Pruebas unitarias y de integración
```

---

## Patrones de Diseño y Convenciones

- **Flujo de Peticiones por Capas:**
  `Router (FastAPI + Pydantic)` ➔ `Service (Lógica de negocio)` ➔ `Repository (Consultas SQLAlchemy)` ➔ `ORM Models (Entidades)`.
- **Identidad del Usuario (`CurrentUser`):**
  Todos los endpoints protegidos inyectan la dependencia `current_user: CurrentUser = Depends(get_current_user)`. La identidad se resuelve de forma transparente a través del proveedor activo (`LocalAuthProvider` o `SupabaseAuthProvider`).
- **Aislamiento Multi-Inquilino (Multi-Tenancy):**
  El aislamiento se garantiza a nivel de consultas en los repositorios filtrando obligatoriamente por el `owner_id` o `user_id` del usuario autenticado:
  ```python
  stmt = select(Project).where(Project.id == project_id, Project.owner_id == user_id)
  ```
- **Manejo de Sesiones de Base de Datos:**
  - Rutas FastAPI estándar: Inyectar `session: AsyncSession = Depends(get_db_session)`.
  - Tareas en segundo plano / CLI: `async with get_db_context() as session: ...`.
  - Herramientas síncronas de agentes (LangGraph): `with get_sync_session() as session: ...`.
- **Cero SQL Manual:**
  Nunca ejecutes DDL manual en la base de datos. Cualquier modificación en los modelos requiere generar una revisión de Alembic con `alembic revision --autogenerate -m "descripcion"`.

---

## Comandos Esenciales

```powershell
# Verificar formato y linter
python -m ruff format --check .
python -m ruff check .

# Ejecutar suite de pruebas
pytest

# Gestionar migraciones de base de datos
alembic current                  # Ver versión actual aplicada
alembic upgrade head             # Aplicar migraciones pendientes
alembic check                    # Validar si los modelos difieren de la base de datos
alembic revision --autogenerate -m "nombre_cambio"  # Crear nueva migración
```
