# Backend — Guía de Arquitectura para Agentes

## Responsabilidad y Alcance

El directorio `backend/` alberga el núcleo de la API REST y el motor de Spec-Driven Development (SDD) de KOSMO, construido sobre Python 3.12 y FastAPI. Sus responsabilidades fundamentales son:
1. **API REST y Streaming SSE**: Exponer la API HTTP bajo el prefijo `/api/v1`, ofreciendo canales Server-Sent Events (SSE) para el seguimiento en tiempo real de la generación de especificaciones y código.
2. **Persistencia Relacional PostgreSQL**: Gestionar el modelo de datos relacional mediante SQLAlchemy 2.0 ORM, con repositorios modulares y sesiones desacopladas (asíncronas para HTTP, síncronas para workers en segundo plano).
3. **Evolución del Esquema con Alembic**: Garantizar el versionado estricto y seguro de la base de datos sin ejecutar DDL manual.
4. **Autenticación Desacoplada**: Proveer validación de identidad e inyección de contexto de usuario (`CurrentUser`) mediante proveedores intercambiables (Local JWT/Bcrypt o Supabase GoTrue).
5. **Pipeline SDD de 1 Turno con Persistencia Determinista**: Orquestar las 7 fases de especificación técnica (Discovery, Roadmap, Specs, Overview, Requirements, Design, Tasks) con pre-carga de contexto en memoria, prompts de alta calidad sin llamadas a herramientas y persistencia directa en base de datos.
6. **Generación Autónoma de Código (`codegen`)**: Convertir tareas y diseños validados en proyectos ejecutables mediante el agente `opencode` en entornos nativos o contenedores aislados.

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
│   ├── core/                     # Configuración central (config.py), errores (errors.py) y catálogo de LLMs
│   ├── db/                       # Base declarativa, sesiones SQLAlchemy (async/sync) y conexión de base de datos
│   └── modules/                  # Rebanadas verticales de negocio (Package-by-Feature):
│       ├── auth/                 # Identidad, perfiles de usuario y hashing de credenciales
│       ├── projects/             # Proyectos, specs, dependencias (DAG) y documentos generados
│       ├── agents/               # Pipeline SDD 1-Turn, orquestación LLM, chat y propagación de impacto
│       ├── codegen/              # Motor de generación autónoma de código (opencode y contenedores)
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
- **Persistencia en Segundo Plano**: Tras la respuesta del LLM, Python limpia cercas Markdown y persiste los documentos de forma determinista usando SQLAlchemy (`_bg_save_document`).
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
.venv\Scripts\python.exe -m pytest tests/ -v

# Ejecutar pruebas específicas de agentes o propagación
.venv\Scripts\python.exe -m pytest tests/ -k "agent or propagation" -v

# Gestionar migraciones de base de datos con Alembic
alembic current
alembic upgrade head
alembic revision --autogenerate -m "descripcion_cambio"
```
