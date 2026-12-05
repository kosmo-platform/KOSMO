# Backend — Guía de Arquitectura para Agentes

## Responsabilidad y Alcance

El directorio `backend/` alberga el núcleo de la API REST y el motor de Spec-Driven Development (SDD) de KOSMO, construido sobre Python 3.12 y FastAPI. Sus responsabilidades fundamentales son:
1. **API REST y Streaming SSE**: Exponer la API HTTP bajo el prefijo `/api/v1`, ofreciendo canales Server-Sent Events (SSE) para el seguimiento en tiempo real de la generación de especificaciones y código.
2. **Persistencia Relacional PostgreSQL**: Gestionar el modelo de datos relacional mediante SQLAlchemy 2.0 ORM, con repositorios modulares y sesiones desacopladas (asíncronas para HTTP, síncronas para workers en segundo plano).
3. **Evolución del Esquema con Alembic**: Garantizar el versionado estricto y seguro de la base de datos sin ejecutar DDL manual.
4. **Autenticación Local Nativa**: Proveer validación de identidad e inyección de contexto de usuario (`CurrentUser`) mediante PostgreSQL, Bcrypt y JWT (HS256).
5. **Pipeline SDD y Persistencia Determinista**: Orquestar las fases del flujo Citizen Developer con pre-carga de contexto en memoria, prompts sin tool-calling estocástico y persistencia directa/awaitable en base de datos antes de emitir `complete`.
6. **Generación Autónoma de Código (`codegen`)**: Convertir especificaciones validadas en proyectos ejecutables mediante `opencode` en contenedores aislados, con planificación headless, telemetría de tokens y verificación determinista en sandbox.

---

## Estructura del Directorio Backend

```
backend/
├── alembic.ini                   # Configuración central del motor de migraciones Alembic
├── alembic/                      # Entorno y revisiones versionadas de la base de datos
│   ├── env.py                    # Runner de migraciones conectado a Base.metadata
│   ├── script.py.mako            # Plantilla para generación de scripts de migración
│   └── versions/                 # Revisiones secuenciales (20260914_0302_cf06e128b2e6_baseline_schema.py ... 20261120_0001_ensure_provider_models.py)
├── app/
│   ├── main.py                   # Fábrica de aplicación FastAPI, configuración CORS, warm-up de pricing y montaje de rutas
│   ├── core/                     # Config, crypto, errors, limiter, workspace, catálogo dinámico de modelos (`catalog/`) y tarifas (`pricing/`)
│   ├── db/                       # Base declarativa, sesiones SQLAlchemy (async/sync) y registro central de 16 modelos ORM
│   └── modules/                  # Rebanadas verticales de negocio (Package-by-Feature):
│       ├── auth/                 # Identidad, perfiles de usuario y hashing de credenciales
│       ├── projects/             # Proyectos, specs, DAG, traducción multi-idioma y documentos
│       ├── agents/               # Fases SDD (LangGraph 5 fases / 1-Turn 2 fases), chat, traducción y propagación
│       ├── codegen/              # OpenCode persistente, static_gates (.kosmo/check.py), db_profiles (SQLite default / Postgres), SandboxVerifier
│       ├── quality_gates/        # Checklists, análisis de consistencia de arquitectura y clarificación
│       ├── deployments/          # Automatización de despliegues a infraestructura Cloud (Render)
│       ├── api_keys/             # Bóveda cifrada (Fernet + PBKDF2HMAC) de claves API por usuario
│       └── github/               # Integración OAuth Device Flow y operaciones Git nativas
├── framework-*-kit/              # Prompts y esquemas de asistentes SDD, diseño y quality gates
├── migrations/                   # Bootstrap SQL histórico (ejecutar vía scripts/apply_migrations.py antes de Alembic)
├── scripts/                      # init_db.py y apply_migrations.py
├── Dockerfile                    # Imagen multi-stage basada en Python 3.12-slim (target api liviano sin gcc/libpq-dev/Node/Bun/OpenCode; target local opcional)
├── entrypoint.sh                 # Inicializador en contenedor (espera DB + apply_migrations.py + alembic upgrade + uvicorn)
├── pyproject.toml                # Configuración de herramientas (Python >=3.11, Ruff, Pytest) y uv.lock
├── README.md                     # Guía de arranque local del backend
├── requirements.txt              # Dependencias del proyecto fijadas
└── tests/                        # Suite automatizada (44 archivos, 445 passed / 25 skipped en BD descartable; 470 tests recolectados)
```

---

## Patrones Arquitectónicos y Convenciones Clave

### 1. Flujo de Peticiones por Capas
```mermaid
flowchart LR
    C["Cliente HTTP / SSE"] --> R["Router (FastAPI + Pydantic)"] --> S["Service (Dominio)"] --> RE["Repository (SQLAlchemy)"] --> M["Models (ORM)"]
```

### 2. Pipeline SDD: LangGraph Multi-Turno vs 1-Turno y Persistencia Determinista
- **Pre-carga de Contexto**: Python consulta previamente en memoria los documentos requeridos (Roadmap, Overview, Requisitos Upstream, Steering) antes de invocar al LLM.
- **Ejecución por Fases (`agents/runners/`):** 5 de 7 fases (`discovery`, `roadmap`, `overview`, `requirements`, `tasks`) ejecutan el grafo **LangGraph Creador ↔ Extensor ↔ Revisor** (`agents/common/phase_graph.py`, `max_iterations=3`) con auditor LLM; solo `specs_runner.py` y `design_runner.py` operan en **1-Turn** con evaluación mecánica (`fast_path_evaluators.py`).
- **Sin Tool-Calling Estocástico en Fases:** Python limpia cercas Markdown y persiste determinísticamente antes de emitir `complete`, propagando errores al stream.

### 3. Preservación del Grafo de Dependencias (DAG)
- La jerarquía y dependencias de módulos definidas en el Roadmap se guardan en la tabla relacional `spec_dependencies` y el campo `position` de la tabla `specs`.
- Los módulos posteriores heredan automáticamente la arquitectura y requisitos de los módulos precedentes.

### 4. Aislamiento Multi-Inquilino (Multi-Tenancy)
Toda consulta o escritura en base de datos debe filtrar estrictamente por el `owner_id` del usuario autenticado o el `project_id` correspondiente. La identidad se obtiene a través de la dependencia FastAPI `Depends(get_current_user)`.

---

## Comandos de Verificación y Desarrollo

```bash
# Compilar y verificar sintaxis (Linux/macOS; en Windows usar .venv\Scripts\python.exe)
PYTHONPATH=. python3 -m py_compile app/modules/agents/service.py app/modules/agents/router.py

# Ejecutar la suite de pruebas automatizadas y filtros específicos
PYTHONPATH=. pytest tests/ -q
PYTHONPATH=. pytest tests/ -k "agent or propagation or static_gates" -v

# Lint del backend (incluye migraciones)
ruff check app tests alembic

# Migraciones (en BD nueva ejecutar antes init-auth.sql + python scripts/apply_migrations.py)
alembic current
alembic upgrade head
alembic revision --autogenerate -m "descripcion_cambio"
```

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Defensa contra IDOR en Capa de Aplicación:**
   - *Amenaza:* Acceso a documentos, especificaciones, ejecuciones de codegen o historial de chat pertenecientes a otro usuario mediante manipulación de `{project_id}` en la URL.
   - *Prevención:* Todos los routers deben inyectar la dependencia `_project=Depends(get_authorized_project)` de `app.modules.projects.guards` o invocar `assert_project_owner(project_id, user_id)`. Se responde invariablemente `404 Not Found` ante proyectos inexistentes o no autorizados.
2. **Cifrado Multi-Inquilino de Claves LLM:**
   - *Amenaza:* Fuga global de credenciales de OpenAI/Anthropic/GitHub si se compromete la base de datos o una clave simétrica única.
   - *Prevención:* Todo cifrado en `app.core.crypto` utiliza PBKDF2HMAC con `user_id` como sal. Ningún usuario puede descifrar las claves de otro usuario.
3. **Manejo Seguro de Excepciones y Ocultación de Trazas:**
   - *Amenaza:* Fuga de esquemas internos, credenciales o stack traces en respuestas HTTP 500 al cliente.
   - *Prevención:* En `app.main.py` el manejador global de excepciones no controladas registra el error completo internamente y devuelve únicamente un UUID `error_id` opaco con mensaje genérico.
4. **Protección contra Abuso y Agotamiento de Recursos (Rate Limiting):**
   - *Amenaza:* Peticiones automatizadas masivas a endpoints de inferencia LLM, codegen o autenticación.
   - *Prevención:* El decorador `@rate_limit` (`app.core.limiter`) identifica usuarios por hash completo del JWT, aplica cuotas por cuenta en login/register y solo confía en `X-Forwarded-For` desde proxies configurados. El estado es por proceso; para múltiples workers debe externalizarse.
5. **Validación de Secretos en Arranque:**
   - *Amenaza:* Despliegue en producción con claves de desarrollo por defecto.
   - *Prevención:* `app.core.config.validate_production_secrets()` se invoca al construir la app y aborta el inicio si `APP_ENV=production` y `JWT_SECRET_KEY` o `ENCRYPTION_KEY` son inseguras.
6. **Aislamiento de Codegen y Verificación:**
   - El runner Docker usa socket Unix dedicado, sin acceso al socket del host, con `cap_drop=ALL`, `no-new-privileges`, `pids_limit`, `read_only` y una sola clave LLM.
   - `create_db_sandbox()` (`SqliteSandbox` por defecto con `CODEGEN_DB_ENGINE=sqlite`, o `PostgresSandbox` dual `kosmo_dev`/`kosmo_verify` si `CODEGEN_DB_ENGINE=postgres`) y `SandboxVerifier` persistente ejecutan en contenedor aislado; tras `CODEGEN_MAX_REMEDIATION_ATTEMPTS=2`, `_pipeline` entrega con `delivery_warnings` (salvo `publish_only`, que valida contrato estricto).
