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
│   └── versions/                 # Revisiones secuenciales (0001_baseline_schema.py, ...)
├── app/
│   ├── main.py                   # Fábrica de aplicación FastAPI, configuración CORS y montaje de rutas
│   ├── core/                     # Configuración, errores, catálogo de LLMs, rate limiting y workspace seguro
│   ├── db/                       # Base declarativa, sesiones SQLAlchemy (async/sync) y conexión de base de datos
│   └── modules/                  # Rebanadas verticales de negocio (Package-by-Feature):
│       ├── auth/                 # Identidad, perfiles de usuario y hashing de credenciales
│       ├── projects/             # Proyectos, specs, dependencias (DAG) y documentos generados
│       ├── agents/               # Pipeline SDD 1-Turn, orquestación LLM, chat y propagación de impacto
│       ├── codegen/              # Generación de código, runner Docker, verificación sandbox y publicación
│       ├── quality_gates/        # Checklists, análisis de consistencia de arquitectura y clarificación
│       ├── deployments/          # Automatización de despliegues a infraestructura Cloud (Render)
│       ├── api_keys/             # Bóveda cifrada (Fernet) de claves API de LLMs por usuario
│       └── github/               # Integración OAuth 2.0 y gestión de repositorios Git
├── Dockerfile                    # Imagen de producción basada en Python 3.12-slim
├── entrypoint.sh                 # Inicializador en contenedor (espera DB + alembic upgrade + uvicorn)
├── pyproject.toml                # Configuración de herramientas (Ruff, Pytest) y empaquetado
├── requirements.txt              # Dependencias del proyecto fijadas
└── tests/                        # Suite automatizada de pruebas unitarias y de integración
```

---

## Patrones Arquitectónicos y Convenciones Clave

### 1. Flujo de Peticiones por Capas
```
Cliente HTTP / SSE ──> Router (FastAPI + Pydantic)
                             │
                             ▼
                        Service (Lógica de Dominio)
                             │
                             ▼
                        Repository (Consultas SQLAlchemy)
                             │
                             ▼
                        Models (Entidades ORM relacionales)
```

### 2. Pipeline SDD: 1-Turno y Persistencia Determinista
- **Pre-carga de Contexto**: Python consulta previamente en memoria todos los documentos de contexto requeridos (Roadmap, Overview, Requisitos Upstream, Steering de tecnología) y construye el prompt completo antes de invocar al LLM.
- **Sin Tool-Calling Estocástico**: Se eliminaron las directivas que instruían al LLM a llamar funciones de lectura o guardado (`read_...()`, `save_...()`), evitando llamadas fallidas, truncamientos o bloqueos sintácticos (`<｜DSML｜>`).
- **Persistencia Determinista**: Tras la respuesta del LLM, Python limpia cercas Markdown y persiste los documentos con SQLAlchemy antes de emitir `complete`; los errores de persistencia se propagan al stream.
- **Validación Fast-Path (0ms)**: Los evaluadores mecánicos (`_eval_*_mechanically`) verifican la estructura y reglas sintácticas del contenido, aprobando la rúbrica al instante sin invocar evaluadores LLM lentos y costosos.

### 3. Preservación del Grafo de Dependencias (DAG)
- La jerarquía y dependencias de módulos definidas en el Roadmap se guardan en la tabla relacional `spec_dependencies` y el campo `position` de la tabla `specs`.
- Los módulos posteriores heredan automáticamente la arquitectura y requisitos de los módulos precedentes.

### 4. Aislamiento Multi-Inquilino (Multi-Tenancy)
Toda consulta o escritura en base de datos debe filtrar estrictamente por el `owner_id` del usuario autenticado o el `project_id` correspondiente. La identidad se obtiene a través de la dependencia FastAPI `Depends(get_current_user)`.

---

## Comandos de Verificación y Desarrollo

```powershell
# Compilar y verificar sintaxis de archivos modificados
.venv\Scripts\python.exe -m py_compile app/modules/agents/service.py app/modules/agents/router.py

# Ejecutar la suite de pruebas automatizadas
.venv\Scripts\python.exe -m pytest tests/ -q

# Lint del backend (incluye migraciones)
ruff check app tests alembic

# Ejecutar pruebas específicas de agentes o propagación
.venv\Scripts\python.exe -m pytest tests/ -k "agent or propagation" -v

# Gestionar migraciones de base de datos con Alembic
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
   - La verificación se ejecuta en un contenedor sin red ni secretos (`app/modules/codegen/verification.py`); si Docker no está disponible, el pipeline falla cerrado.
