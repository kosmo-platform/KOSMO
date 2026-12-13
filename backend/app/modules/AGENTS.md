# `app/modules` — Módulos de Dominio y Negocio (Package-by-Feature)

## Responsabilidad y Propósito

El directorio `app/modules/` organiza todas las funcionalidades de negocio del backend de KOSMO siguiendo la arquitectura **Package-by-Feature**. Cada subdirectorio es una rebanada vertical autónoma que encapsula su modelo relacional, capa de acceso a datos, esquemas de transferencia, lógica de dominio y endpoints HTTP.

---

## Estructura de Subdirectorios

```
app/modules/
├── auth/                 # Gestión de identidad, perfiles de usuario y validación de tokens JWT
├── projects/             # Gestión de proyectos, especificaciones (specs), matriz DAG de dependencias y documentos
├── agents/               # Fases SDD (LangGraph 5 fases / 1-Turn 2 fases), chat, traducción y propagación
├── codegen/              # OpenCode persistente, static_gates (.kosmo/check.py), db_profiles (SQLite default / Postgres), SandboxVerifier
├── quality_gates/        # Control de calidad previo al código: checklists, análisis cruzado y clarificación interactiva
├── deployments/          # Automatización de despliegues 1-Click a plataformas Cloud (Render Blueprint)
├── providers/            # Contrato HTTP público (/providers/catalog) sobre core/catalog y core/pricing
├── api_keys/             # Almacenamiento seguro cifrado (Fernet) y resolución de claves API de proveedores LLM
└── github/               # Conexión OAuth 2.0 y operaciones git nativas para sincronización de repositorios
```

---

## Descripción Detallada por Módulo

### 1. `agents/` — Orquestación de Fases SDD y LLMs
- **Responsabilidad**: Ejecución de las fases Discovery, Roadmap, Specs, Overview, Requirements, Design y Tasks (`runners/`, `prompts/`, `common/`), además de chat (`chat/`), traducción (`translation_engine.py`) y propagación (`propagation/`).
- **Flujo**: 5 fases (`discovery`, `roadmap`, `overview`, `requirements`, `tasks`) ejecutan LangGraph Creador ↔ Extensor ↔ Revisor (`phase_graph.py`), mientras `specs` y `design` corren en 1-Turn con resumen post-persistencia (`fast_path_evaluators.py`); `service.py` actúa como fachada de re-exportación.
- **Subpaquete `propagation/`**: Análisis de impacto asistido por LLM y propagación de cambios en cascada downstream a lo largo del DAG de dependencias.

### 2. `projects/` — Núcleo de Proyectos, Especificaciones y Documentos
- **Responsabilidad**: Modela y persiste proyectos, specs (`position`, `localized_names`), dependencias, documentos y traducción multi-idioma (`translation_router.py`, `translation_service.py`, `language.py`, `spec_sync.py`).
- **Entidades Principales**:
  - `Project`: Entidad raíz con `owner_id`, `content_language` (`'es'|'en'`), `repo_name` y `tags`.
  - `Spec`: Módulo funcional con `position` y `localized_names`.
  - `SpecDependency`: Tabla de asociación N:M que define el DAG (`spec_id` ➔ `depends_on_spec_id`).
  - `Document`: Contenido por `doc_key` (`brief`, `roadmap`, `specs`, `overview`, `requirements`, `design_files`, `design`, `tasks`, `technical_requirements`, `design_doc`, `design_research`, `design_review`, etc.).

### 3. `codegen/` — Motor de Generación Autónoma de Código
- **Responsabilidad**: Transforma especificaciones aprobadas en código ejecutable mediante `opencode` y contratos ocultos (`technical_requirements.py`, `tasks_contract.py`, `project_context.py`, `contracts.py`, `traceability.py`).
- **Componentes**:
  - `runner/`: Imagen Docker `kosmo-codegen-runner` (`OPENCODE_VERSION=1.18.34`) con Node 22, Bun, uv, `ripgrep`, Ruff, `playwright-core` + `chromium-headless-shell` (`/opt/playwright`) y OpenCode.
  - `strategies/`: Local (desarrollo), `ContainerStrategy` persistente (`sleep` + `docker exec` conectado al sandbox BD activo y caché `/kosmo-cache`) y cloud placeholder.
  - `db_profiles.py`: Patrón Strategy (`DatabaseTarget` para `sqlite` por defecto y `postgres` opt-in) que gobierna `render.yaml`, `Dockerfile`, `database.py`, `conftest.py`, CI y prompts.
  - `static_gates.py`: Reglas estáticas compartidas entre KOSMO y `.kosmo/check.py` (incluye `--stage smoke` cerrado, navegación transversal e higiene compartida).
  - `verification.py`: `create_db_sandbox()` (`SqliteSandbox` por defecto o `PostgresSandbox` dual `kosmo_verify` + `kosmo_dev`) y `SandboxVerifier` persistente con reverificación selectiva por huellas separadas BE/FE/E2E y checkpoint Git WIP; `_run_generation_pipeline` bloquea entrega (`verification_failed` sin push) ante `hard_verification_blockers` (`Tarea incumplida:` o fallos críticos de compilación/lint/arranque) tras agotar `CODEGEN_MAX_REMEDIATION_ATTEMPTS=2` y entrega con `delivery_warnings` si solo restan advertencias menores (`publish_only` mantiene bloqueo estricto).
  - `lock.py`: `CodegenLock` para integridad durante runs y orden spec-por-spec.

### 4. `quality_gates/` — Puertas de Calidad y Validación Cruzada
- **Responsabilidad**: Ejecuta validaciones formales de completitud, consistencia de arquitectura y clarificación antes de proceder a la fase de implementación.
- **Entidades**: `Checklist`, `AnalysisReport`, `ClarifySession`.
- **Servicios**: Generación de listas de comprobación automáticas, matrices de trazabilidad y entrevistas interactivas de clarificación.

### 5. `auth/` — Autenticación y Autorización
- **Responsabilidad**: `CurrentUser` mediante `LocalAuthProvider` (PostgreSQL + Bcrypt + JWT).
- **Sesión**: access JWT en cliente, refresh rotativo en cookie HttpOnly, `token_version` para revocación y comprobación de `is_active`.
- **Entidades**: `User` y `Profile`.

### 6. `deployments/` — Despliegues Cloud 1-Click
- **Responsabilidad**: Estado del despliegue Render Blueprint (sin API de Render).
- **Entidades**: `Deployment`; escritura mediante `DeploymentService._save_deployment_status`/`update_status`.

### 7. `api_keys/` — Bóveda Cifrada de Credenciales LLM
- **Responsabilidad**: Permite registrar claves de OpenAI, Anthropic, DeepSeek, Google y token de GitHub.
- **Seguridad**: Todas las claves se almacenan cifradas en reposo con `Fernet` derivado por inquilino mediante `PBKDF2HMAC` con `user_id` como sal (`app.core.crypto`).

### 8. `github/` — Integración con Repositorios Git
- **Responsabilidad**: Flujo de autorización OAuth 2.0 (Device Flow) con GitHub, consulta de repositorios/ramas, creación de repositorios, clonación, commits, pull y push nativo (`prepare_workspace_repo` / `commit_and_push_workspace`).

---

## Patrones y Reglas de Arquitectura Compartidas

1. **Estructura Estándar de Capas**: Cada módulo organiza sus archivos siguiendo la jerarquía:
   `models.py` (ORM) ➔ `schemas.py` (DTOs Pydantic) ➔ `service.py` (Lógica de dominio y consultas ORM) ➔ `router.py` (Controlador HTTP) — añadiendo `repository.py` cuando la complejidad de consultas lo amerita.
2. **Aislamiento Multi-Inquilino**: Toda operación de lectura o escritura en base de datos DEBE filtrar obligatoriamente por el `owner_id` o `user_id` del usuario autenticado o el `project_id` correspondiente.
3. **Persistencia Exclusiva vía SQLAlchemy 2.0**: No se permite el uso de SQL plano en cadenas no parametrizadas ni scripts DDL directos; todo cambio de esquema se gestiona con revisiones versionadas de Alembic.
4. **Desacoplamiento de Routers**: Los routers de FastAPI solo deben gestionar validación de entrada, llamada al servicio y serialización de salida; nunca deben contener lógica de persistencia directa ni llamadas bloqueantes a LLM.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Paridad Multi-Inquilino y Anti-IDOR Transversal:**
   - *Amenaza:* Acceso ilícito entre usuarios a entidades de cualquier módulo (proyectos, artefactos de calidad, flujos de codegen, llaves API, repositorios).
   - *Prevención:* Ningún router o servicio confía en identificadores pasados por el cliente sin cruzar con `CurrentUser.id`. La propiedad de proyectos se valida centralizadamente con `get_authorized_project` (`HTTP 404` si no coincide).
2. **Cifrado de Credenciales por Inquilino:**
   - *Amenaza:* Compromiso sistémico de credenciales LLM de todos los usuarios ante fallos de aislamiento en base de datos.
   - *Prevención:* `api_keys` y `crypto` utilizan derivación PBKDF2HMAC con sal individual por usuario (`user_id`).
3. **Control de Frecuencia de Ejecución (Rate Limiting):**
   - *Amenaza:* Saturación y DoS en endpoints de inferencia, autenticación o compilación.
   - *Prevención:* `@rate_limit` usa hash completo del JWT para usuarios, cuotas por cuenta en login/registro y 10-60 req/min según riesgo. El estado es por proceso; para múltiples workers debe externalizarse.
