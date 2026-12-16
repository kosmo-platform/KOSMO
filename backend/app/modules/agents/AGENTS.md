# `app/modules/agents` — Orquestación del Pipeline SDD y Modelos LLM

## Responsabilidad y Propósito

Este módulo gestiona el ciclo de vida del pipeline Spec-Driven Development (SDD) asistido por Inteligencia Artificial:
1. **Discovery (Brief)**: Definición del alcance del producto, visión de negocio y stack técnico de alto nivel.
2. **Roadmap**: Desglose secuencial del sistema en módulos funcionales y Grafo Dirigido Acíclico (DAG) de dependencias.
3. **Specs**: Extracción formal y registro en base de datos de cada módulo especificado en el Roadmap, preservando el orden estricto (`position`) y la matriz de dependencias (`SpecDependency`).
4. **Overview**: Delimitación funcional, límites de responsabilidad ("Qué hace" y "Qué NO hace") y contratos de integración para cada módulo individual.
5. **Requirements**: Requisitos funcionales claros y verificables para *Citizen Developers*: cada `Requisito N` integra su historia de usuario directamente (sin etiqueta `Objetivo`) y agrupa sus comportamientos bajo `#### Funcionalidades` (`#### Features` en inglés) en el idioma configurado del proyecto, sin mezclar palabras clave EARS en inglés dentro de documentos en español.
6. **Headless Tasks (Compilación Técnica JIT)**: Derivación automatizada en backend del plan prescriptivo de implementación atómico dividido en 4 fases lógicas (Modelos, Endpoints/Lógica, Vistas React, Verificación), asignando a cada tarea el requisito EARS que satisface (`[Satisface REQ-XX]`). En el paradigma *Citizen Developer*, esta fase opera silenciosamente (headless) antes de la generación de código para reducir la variabilidad del LLM sin exponer jerga técnica al usuario.
7. **Design**: Especificación de arquitectura interna del módulo (árbol canónico de directorios y modelo de clases de dominio).

Adicionalmente, el módulo proporciona el asistente conversacional interactivo para refinamiento y propagación de cambios en cascada entre especificaciones downstream.

---

## Estructura de Archivos y Componentes

```
app/modules/agents/
├── router.py                    # Endpoints FastAPI y streaming SSE
├── service.py                   # AgentsService (orquestación de fases, chat y registros PHASE_RUNNERS/CHAT_RUNNERS)
├── schemas.py                   # Contratos Pydantic de peticiones y propuestas de fases
├── system_prompts.py            # Prompts de sistema por fase (sin tool-calling)
├── llm_errors.py                # Normalización de errores de proveedores IA
├── design_generation.py         # Generación/extracción estructurada de design + design_files
├── translation_engine.py        # Motor LLM de traducción de documentos por idioma de proyecto
├── translation_diagnostics.py   # Métricas y trazas de traducción
├── tools.py                     # Helpers síncronos de lectura/persistencia y contexto acumulado (ORM)
├── models.py                    # Entidades SQLAlchemy (AgentConfig, ChatMessage, TokenUsageLog)
├── token_tracking_service.py    # Cálculo y registro de consumo/costos de tokens
├── config_service.py            # Jerarquía y resolución de configuraciones por proyecto/usuario
├── prompts/                     # Plantillas de usuario y rúbricas por fase (8 archivos + __init__)
├── common/                      # LangGraph (phase_graph.py), contexto, sanitización, fast-path, idioma
├── runners/                     # Orquestación por fase (7 runners *_runner.py)
├── chat/                        # Asistente conversacional SSE y progreso (5 archivos)
└── propagation/                 # Análisis y propagación de impacto downstream en el DAG
```

---

## Descripción Detallada por Archivo

### 1. `service.py` y `runners/` (Orquestación de Fases)
- **`service.py` (`AgentsService`)** centraliza la resolución de runners vía registros declarativos (`PHASE_RUNNERS` y `CHAT_RUNNERS`), credenciales (`ApiKeysService` + `AgentConfigService`), construcción de `PhaseExecutionContext`, guard de `CodegenLock` (`assert_phase_writable`) y persistencia del chat contextual; la lógica de ejecución por fase vive en `runners/*_runner.py`, `prompts/*_prompts.py` y `common/`.
- **Dos modos de ejecución según fase:**
  - **LangGraph Creador ↔ Extensor ↔ Revisor (`common/phase_graph.py`, `max_iterations=3`):** usado por 5 fases (**`discovery`**, **`roadmap`**, **`overview`**, **`requirements`**, **`tasks`**) con recuperación automática de truncamiento (`draft_extender`) y auditoría estructurada LLM (`quality_auditor`).
  - **1-Turno + Validación Real + Resumen SSE:** usado por **`specs_runner.py`** (detectando truncamiento antes de parsear JSON) y **`design_runner.py`** (`design_generation.py` + `validate_design_artifacts`), emitiendo tarjetas de resumen SSE vía `fast_path_evaluators.py`.
- **Pre-carga y Persistencia Determinista:** Python carga en memoria el contexto previo (Roadmap, Overview, Upstream Specs, Steering) y persiste directamente en PostgreSQL (`save_phase_document` / `sync_specs_to_db`) antes de emitir `complete`.
- **Preservación del Grafo de Dependencias (DAG):** `sync_specs_to_db` asigna `position = i` y registra `SpecDependency(spec_id, depends_on_spec_id)` para inyección upstream posterior.

### 2. `router.py` (Transporte HTTP y Streaming SSE)
- Expone el endpoint de streaming:
  `POST /agents/projects/{project_id}/generate/stream`
- **Control de Bloqueo e Integridad**: Valida `validate_phase_scope` y delega en `AgentsService.assert_phase_writable` (`app/modules/codegen/lock.py` + `locked_error_to_http_exception`, **HTTP 423** o **409**) tanto en `POST /generate/stream` como en `POST /chat` y `POST /chat/stream` (cuando reciben `spec_id`) que el proyecto no esté en ejecución activa ni viole `CODEGEN_STRICT_SPEC_ORDER`.
- **Resolución de Configuración**: Delegada en `AgentsService.prepare_phase_generation` y `AgentsService.resolve_chat_credentials` (`ApiKeysService` + `AgentConfigService` + fallback `DEFAULT_RUBRICS`).
- **Canal de Eventos SSE**:
  - Emite eventos `thinking` en tiempo real informando al usuario de cada paso (`Paso 1: Pre-cargando contexto...`, `Paso 2: Generando...`, `Paso 3: Persistiendo...`, `Paso 4: Validación aprobada...`).
  - Emite eventos `rubric_evaluation` con los criterios satisfechos.
  - Emite evento `complete` con el contenido final persistido.
- **Gestión Asíncrona**: Ejecuta las funciones síncronas de generación en un `ThreadPoolExecutor` y traslada los eventos de estado a la cola asíncrona de FastAPI mediante `loop.call_soon_threadsafe`.

### 3. `system_prompts.py` (Definición de Roles y Estándares de Calidad)
- Define los system prompts de cada fase con directrices estrictas de rol senior y arquitectura:
  - `DISCOVERY_CREATOR_SYSTEM`: Enfoque consultor estratégico, arquitectura de solución y restricciones no negociables.
  - `ROADMAP_CREATOR_SYSTEM`: Particionamiento equilibrado por afinidad de dominio (*Domain Ownership & Lean Foundation*, regla anti-fragmentación, habitualmente 3–5 áreas para alcance focalizado o 4–7 para sistemas multi-dominio, evitando sobrecargar el Área 1) y DAG explícito de dependencias.
  - `SPECS_CREATOR_SYSTEM`: Extracción limpia de especificaciones modulares en formato JSON plano con descripciones ejecutivas concisas (2–3 líneas, 30–50 palabras).
  - `OVERVIEW_CREATOR_SYSTEM`: Límites explícitos de alcance y contratos con el resto del sistema.
  - `REQUIREMENTS_CREATOR_SYSTEM`: Requisitos orientados a *Citizen Developer* con historia de usuario integrada (sin `Objetivo`), subsección `#### Funcionalidades` (`#### Features` en inglés) y redacción limpia en el idioma configurado del proyecto.
  - `get_design_creator_system()` (plantilla `_DESIGN_CREATOR_TEMPLATE`): Árbol de directorios canónico con raíz `src/` indicando `[Existente]` / `[Nuevo]` y diagrama de clases de software con tipado estricto de Python 3.12+.
  - `get_tasks_creator_system()` (plantilla `_TASKS_CREATOR_TEMPLATE`): Tareas atómicas con identificadores `TASK-XXX`, archivos de destino, clases/métodos a implementar y criterios de verificación; complementado por `prompts/tasks_prompts.py` (tests por cada `acceptance_criteria` y rama crítica, test Vitest cuando hay `ui_obligations` y tope de 16–20 tareas). El planificador recibe el contrato canónico de arquitectura y no puede inventar rutas de compatibilidad.
- **Eliminación Total de Directivas de Herramientas**: No contiene instrucciones que induzcan al LLM a emitir llamadas sintácticas o bloques de herramientas (`<｜DSML｜>`, `read_...()`, `save_...()`).

### 4. `prompts/` (Paquete de Plantillas y Rúbricas)
Reemplazó al antiguo `prompts.py`. Contiene `templates.py` y 7 módulos (`discovery_prompts.py`, `roadmap_prompts.py`, `specs_prompts.py`, `overview_prompts.py`, `requirements_prompts.py`, `design_prompts.py`, `tasks_prompts.py`) con plantillas de usuario y rúbricas por fase. Ver [prompts/AGENTS.md](prompts/AGENTS.md).

### 5. `tools.py` (Helpers Síncronos de Persistencia y Contexto)
- Expone `_read_document`, `_save_document`, `get_default_steering`, `DEFAULT_STEERING` y `fetch_accumulated_project_context`.
- Se ejecutan con sesiones síncronas (`get_sync_session()`) operando sobre `Document` y `Spec`.

### 6. `models.py` (Persistencia de Agentes)
- **`models.py`**:
  - `AgentConfig`: Sobrescritura de proveedor y modelo por usuario/proyecto (la edición de prompts desde UI/API fue retirada; `PUT /configs/{slot_key}` limpia/ignora `system_prompt`).
  - `ChatMessage`: Historial de conversación interactiva por fase y spec.
  - `TokenUsageLog`: Registro granular de tokens de entrada/salida y costes.

### 7. `token_tracking_service.py` y `app/core/pricing/`
- Registra consumo y estima costos dinámicamente con `PricingCatalogService` (`models.dev` con caché L1 RAM / L2 PostgreSQL y fallback estático en `app/core/model_metadata.py`) para OpenAI, Anthropic, DeepSeek y Google; soporta descuentos de caché (`cache_read` / `cache_write`), `reasoning_tokens`, múltiples tramos de contexto (`context_tiers`) y `precalculated_costs` por paso (usado por Codegen).
- Los metadatos normalizados y crudos del SDK son alternativas: nunca sumes ambos.
- No inventes tarifas para modelos desconocidos ni recalcules el historial con tarifas nuevas.
- La configuración efectiva combina valores base y snapshot por proyecto (sin herencia dinámica global que sobrescriba proyectos existentes). Completa slots ausentes con la primera clave LLM disponible (incluyendo `translator` y `chat`). Para el slot `code`, `AgentConfigService` resuelve el modelo por defecto vía `opencode_default_model_for(provider)` y valida en `save()` que pertenezca a `opencode_models_for(provider)` (`is_opencode_model_supported`), rechazando modelos incompatibles con `HTTP 400 ("opencode_unsupported_model")`.

---

## Flujo de Datos del Pipeline SDD

```mermaid
flowchart TD
    UI["Cliente Web (POST /agents/projects/{id}/generate/stream)"] --> RT["router.py (Valida CodegenLock + API Keys)"]
    RT --> RUN["runners/*_runner.py en ThreadPoolExecutor"]
    RUN -->|"discovery, roadmap, overview, requirements, tasks"| LG["common/phase_graph.py (LangGraph: Creador <-> Extensor <-> Auditor)"]
    RUN -->|"specs, design"| OT["1-Turn + fast_path_evaluators.py / design_generation.py"]
    LG --> SAVE["save_phase_document() / sync_specs_to_db()"]
    OT --> SAVE
    SAVE -->|"Eventos SSE: thinking, rubric_evaluation, complete"| UI
```

---

## Reglas de Implementación y Mantenimiento

1. **Nunca Reintroducir Tool-Calls en Fases de Generación**: Las fases generativas pre-cargan el contexto y persisten determinísticamente desde Python (tanto LangGraph en `phase_graph.py` como 1-Turn). No pidas al LLM llamar `save_...` o `read_...`.
2. **Preservar el DAG de Specs**: Toda modificación a `sync_specs_to_db` o al Roadmap debe garantizar que las dependencias queden registradas en `spec_dependencies` y el orden en `position`.
3. **Persistencia Determinista Obligatoria**: La persistencia se realiza siempre en Python vía `common/persistence_helpers.py`.
4. **Validadores y Rúbricas Sincronizados**: Mantén alineados los prompts en `prompts/`, los evaluadores en `common/fast_path_evaluators.py` y la auditoría de `phase_graph.py`.
5. **Aislamiento Multi-Inquilino**: Toda lectura y persistencia debe estar acotada a `project_id` y `spec_id`.
6. **Resolución Unificada de Modelos**: Todos los modelos LLM (OpenAI, Anthropic, Google Gemini, DeepSeek) se instancian a través de `common/model_factory.py` (`init_chat_model`).
7. **Chat separado de Fases**: El asistente interactivo (`chat/`) y la propagación (`propagation/`) pueden generar propuestas JSON o diffs sin mutar documentos sin confirmación.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Multi-Inquilino y Anti-IDOR en Agentes y Flujos SSE:**
   - *Amenaza:* Un atacante que inicia un flujo de streaming SSE (`/projects/{project_id}/generate/stream` o `/chat/stream`) o consulta el historial de chat con un `project_id` ajeno podría leer o modificar la propiedad intelectual de otro usuario.
   - *Prevención:* Todos los endpoints en `router.py` inyectan `_authorized_project=Depends(get_authorized_project)`. Si el proyecto no pertenece a `current_user.id`, el sistema aborta de inmediato con `HTTP 404 Not Found`.
2. **Autorización en Aplicación de Propuestas de Chat:**
   - *Amenaza:* Manipulación no autorizada del estado de una propuesta (`applied` / `discarded`) en mensajes de chat (`/chat-messages/{message_id}/status`).
   - *Prevención:* `AgentsService.update_proposal_status` (`chat/chat_persistence.py`: `update_chat_message_proposal_status`) realiza un join relacional verificando que el mensaje pertenezca a un proyecto cuyo `owner_id` coincida con el `user_id` autenticado. Mensajes ajenos retornan `None` desencadenando un error 404.
3. **Control de Abuso y Consumo de Tokens (Rate Limiting):**
   - *Amenaza:* Agotamiento de cuotas de tokens de LLM y sobrecarga de procesamiento concurrente.
   - *Prevención:*
     - Generación de fase SSE (`POST /generate/stream`): limitado estrictamente a **10 peticiones por minuto**.
     - Asistente de chat interactivo (`POST /chat` y `POST /chat/stream`): limitado a **15 peticiones por minuto**.
     - Consulta de historial (`GET /chat-history`): limitado a **60 peticiones por minuto**.
4. **Ocultación de Trazas de Error en Canales SSE:**
   - *Amenaza:* Fuga de excepciones internas de LangChain, credenciales o nombres de archivo en eventos `event: error`.
   - *Prevención:* Los bloques try/except registran la traza completa internamente y emiten un payload JSON genérico; no se envía `traceback` ni `str(exc)` al cliente.
5. **Prevención de Desbordamiento de Ventana de Contexto y Resiliencia en LangGraph (`common/phase_graph.py`, `runners/tasks_runner.py`, `runners/design_runner.py`):**
   - *Deduplicación de Contexto en Ciclos Revisor-Creador:* En iteraciones > 1, `phase_graph.py` no duplica el borrador previo dentro de `HumanMessage` cuando ya existe en el historial como `AIMessage`, ahorrando miles de tokens de entrada.
   - *Acumulación Completa de Auditorías:* `PhaseGraphState` preserva la lista histórica de todas las iteraciones en `evaluations: list[dict]`, evitando sobrescribir la auditoría de iteraciones previas.
   - *Compactación Semántica de Diagramas para Tareas:* `tasks_runner.py` ejecuta `compact_design_classes_for_prompt()`, despojando coordenadas visuales de UI (bounds x, y, width, height, strokeColor) y pasando únicamente las clases, atributos, métodos y relaciones requeridas.
   - *Truncamiento y parseo:* `specs_runner.py` aborta si detecta truncamiento antes de parsear; no se eliminan specs a partir de una respuesta parcial. `json_repair` se usa solo para tolerar formato, no para aceptar contenido cortado.
   - *Cancelación y deadline:* `phase_graph.py` comprueba `context.cancelled`/`context.deadline` en cada nodo; al desconectar el cliente no se sigue consumiendo tokens ni se persiste trabajo tardío.
