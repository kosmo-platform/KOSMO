# `app/modules/agents` — Orquestación del Pipeline SDD y Modelos LLM

## Responsabilidad y Propósito

Este módulo gestiona el ciclo de vida del pipeline Spec-Driven Development (SDD) asistido por Inteligencia Artificial:
1. **Discovery (Brief)**: Definición del alcance del producto, visión de negocio y stack técnico de alto nivel.
2. **Roadmap**: Desglose secuencial del sistema en módulos funcionales y Grafo Dirigido Acíclico (DAG) de dependencias.
3. **Specs**: Extracción formal y registro en base de datos de cada módulo especificado en el Roadmap, preservando el orden estricto (`position`) y la matriz de dependencias (`SpecDependency`).
4. **Overview**: Delimitación funcional, límites de responsabilidad ("Qué hace" y "Qué NO hace") y contratos de integración para cada módulo individual.
5. **Requirements**: Especificación formal de requisitos funcionales en sintaxis EARS (*Easy Approach to Requirements Syntax*) con criterios de aceptación estructurados en formato *Given-When-Then*.
6. **Headless Tasks (Compilación Técnica JIT)**: Derivación automatizada en backend del plan prescriptivo de implementación atómico dividido en 4 fases lógicas (Modelos, Endpoints/Lógica, Vistas React, Verificación), asignando a cada tarea el requisito EARS que satisface (`[Satisface REQ-XX]`). En el paradigma *Citizen Developer*, esta fase opera silenciosamente (headless) antes de la generación de código para reducir la variabilidad del LLM sin exponer jerga técnica al usuario.
7. **Design**: Especificación de arquitectura interna del módulo (árbol canónico de directorios y modelo de clases de dominio).

Adicionalmente, el módulo proporciona el asistente conversacional interactivo para refinamiento y propagación de cambios en cascada entre especificaciones downstream.

---

## Estructura de Archivos y Componentes

```
app/modules/agents/
├── router.py                    # Endpoints FastAPI y streaming de Server-Sent Events (SSE)
├── service.py                   # Lógica central del pipeline 1-Turn con pre-carga y persistencia determinista
├── system_prompts.py            # Prompts de sistema de alta calidad para cada fase (sin tool-calling)
├── prompts.py                   # Plantillas de usuario por defecto, rúbricas de evaluación y prompts auxiliares
├── tools.py                     # Herramientas síncronas de LangChain (lectura/escritura DB para chat/compatibilidad)
├── models.py                    # Entidades SQLAlchemy (AgentConfig, ChatMessage, TokenUsageLog)
├── repository.py                # Repositorios de acceso a datos para configuración, chat y telemetría
├── token_tracking_service.py    # Servicio de cálculo y registro asíncrono de consumo y costes de tokens
├── config_service.py            # Jerarquía y resolución de configuraciones de agentes por proyecto y usuario
└── propagation/                 # Submódulo para análisis y propagación de impactos downstream
    ├── AGENTS.md                # Guía de orquestación de propagación
    ├── downstream_fetcher.py    # Recolección del Grafo Dirigido Acíclico (DAG) y artefactos downstream
    ├── downstream_analyzer.py   # Evaluación estructurada de impacto asistida por LLM
    ├── parallel_propagation.py  # Orquestador de flujos de actualización y paralelización
    └── schemas.py               # Contratos Pydantic de propuestas de impacto y trazabilidad
```

---

## Descripción Detallada por Archivo

### 1. `service.py` (Núcleo de Ejecución del Pipeline)
- **Patrón de Ejecución Directa de 1 Turno (Single-Turn)**:
  - Todas las fases (`run_discovery_agent`, `run_roadmap_agent`, `run_specs_agent`, `run_overview_agent`, `run_requirements_agent`, `run_design_agent`, `run_tasks_agent`) siguen el patrón optimizado de invocación en un solo turno.
  - **Pre-carga en Python**: En lugar de depender de que el LLM invoque herramientas de lectura (`read_brief()`, `read_roadmap()`, etc.) con posibles fallos de parsing o bucles de llamadas, todo el contexto previo necesario (documentos upstream, arquitectura acumulada, steering) se recupera de PostgreSQL en Python antes de construir el prompt.
  - **Invocación Estructurada**: Se envía el prompt enriquecido al modelo mediante `resolved_model.invoke(messages)`.
  - **Extracción Determinista**: Se extraen los artefactos limpios de cercas Markdown usando funciones utilitarias (`_clean_markdown_fences`, `_extract_design_artifacts`, `parse_specs_json`).
  - **Persistencia Determinista**: Los documentos y especificaciones se persisten directamente en PostgreSQL mediante SQLAlchemy antes de emitir `complete` (`save_phase_document`/`sync_specs_to_db`); los errores de persistencia se propagan al stream. No depende de que el LLM decida llamar a una herramienta.
  - **Evaluación Fast-Path (0ms)**: Validadores estructurales mecánicos (`_eval_roadmap_mechanically`, `_eval_specs_mechanically`, `_eval_overview_mechanically`, `_eval_requirements_mechanically`, `_eval_design_mechanically`, `_eval_tasks_mechanically`) verifican la presencia de secciones obligatorias y emiten el resultado de rúbrica satisfecho de inmediato sin consumir tiempo ni tokens en llamadas de LLM de evaluación.
- **Preservación del Grafo de Dependencias (DAG)**:
  - `_sync_specs_to_db` recibe el array estructurado de specs generado desde el Roadmap, asigna el orden `position = i` en la entidad `Spec`, y registra las dependencias upstream en la tabla de asociación `spec_dependencies` (`SpecDependency(spec_id, depends_on_spec_id)`).
  - `_read_upstream_requirements_from_db` consulta las dependencias registradas en `spec_dependencies` para inyectar los requisitos de módulos previos en la generación de requisitos de la spec actual.

### 2. `router.py` (Transporte HTTP y Streaming SSE)
- Expone el endpoint de streaming:
  `POST /agents/projects/{project_id}/generate/stream`
- **Control de Bloqueo e Integridad**: Valida mediante `_assert_phase_writable` (`app/modules/codegen/lock.py`) que el proyecto no esté en ejecución activa de generación de código antes de iniciar una fase.
- **Resolución de Configuración**: Obtiene claves API de `ApiKeysService` y configuraciones personalizadas de `AgentConfigService`.
- **Canal de Eventos SSE**:
  - Emite eventos `thinking` en tiempo real informando al usuario de cada paso (`Paso 1: Pre-cargando contexto...`, `Paso 2: Generando...`, `Paso 3: Persistiendo...`, `Paso 4: Validación aprobada...`).
  - Emite eventos `rubric_evaluation` con los criterios satisfechos.
  - Emite evento `complete` con el contenido final persistido.
- **Gestión Asíncrona**: Ejecuta las funciones síncronas de generación en un `ThreadPoolExecutor` y traslada los eventos de estado a la cola asíncrona de FastAPI mediante `loop.call_soon_threadsafe`.

### 3. `system_prompts.py` (Definición de Roles y Estándares de Calidad)
- Define los system prompts de cada fase con directrices estrictas de rol senior y arquitectura:
  - `DISCOVERY_CREATOR_SYSTEM`: Enfoque consultor estratégico, arquitectura de solución y restricciones no negociables.
  - `ROADMAP_CREATOR_SYSTEM`: Orden de ejecución, modularización de software y DAG explícito de dependencias.
  - `SPECS_CREATOR_SYSTEM`: Extracción limpia de especificaciones modulares en formato JSON plano con descripciones ejecutivas concisas (2–3 líneas, 30–50 palabras).
  - `OVERVIEW_CREATOR_SYSTEM`: Límites explícitos de alcance y contratos con el resto del sistema.
  - `REQUIREMENTS_CREATOR_SYSTEM`: Sintaxis formal EARS (*Ubiquitous*, *Event-driven*, *State-driven*, *Unwanted behaviour*, *Optional*) y criterios de aceptación *Given-When-Then*.
  - `DESIGN_CREATOR_SYSTEM`: Árbol de directorios canónico con raíz `src/` indicando `[Existente]` / `[Nuevo]` y diagrama de clases de software con tipado estricto de Python 3.12+.
  - `TASKS_CREATOR_SYSTEM`: Tareas atómicas con identificadores `TASK-XXX`, archivos de destino, clases/métodos a implementar y criterios de verificación. El planificador recibe el contrato canónico de arquitectura y no puede inventar rutas de compatibilidad.
- **Eliminación Total de Directivas de Herramientas**: No contiene instrucciones que induzcan al LLM a emitir llamadas sintácticas o bloques de herramientas (`<｜DSML｜>`, `read_...()`, `save_...()`).

### 4. `prompts.py` (Plantillas y Rúbricas)
- Contiene plantillas de usuario personalizables y rubricas de evaluación (`ROADMAP_RUBRIC`, `SPECS_RUBRIC`, `OVERVIEW_RUBRIC`, `REQUIREMENTS_RUBRIC`, `DESIGN_RUBRIC`, `TASKS_RUBRIC`).
- Actualizado para asegurar que ninguna rúbrica exija llamadas a herramientas de guardado como criterio de aprobación.

### 5. `tools.py` (Herramientas LangChain Síncronas)
- Contiene herramientas decoradas con `@tool` para lectura y persistencia (`read_full_brief`, `read_full_roadmap`, `save_roadmap`, etc.).
- Se ejecutan con sesiones síncronas (`get_sync_session()`) operando sobre `Document`, `Spec` y `SpecDependency`.
- Se usan por el asistente interactivo de chat por subfase; no son el mecanismo de persistencia de las fases generativas.

### 6. `models.py` y `repository.py` (Persistencia de Agentes)
- **`models.py`**:
  - `AgentConfig`: Sobrescritura de prompts y modelos por usuario/proyecto.
  - `ChatMessage`: Historial de conversación interactiva por fase y spec.
  - `TokenUsageLog`: Registro granular de tokens de entrada/salida y costes.
- **`repository.py`**:
  - `AgentConfigRepository`: CRUD de configuraciones.
  - `ChatRepository`: Gestión del historial conversacional.
  - `TelemetryRepository`: Métricas analíticas de consumo y costes agregados.

### 7. `token_tracking_service.py` y `app/core/model_metadata.py`
- Registra consumo y estima costos con el catálogo central de tarifas verificadas de OpenAI,
  Anthropic, DeepSeek y Google; incluye descuentos de caché y contexto largo.
- Los metadatos normalizados y crudos del SDK son alternativas: nunca sumes ambos.
- No inventes tarifas para modelos desconocidos ni recalcules el historial con tarifas nuevas.
- La configuración efectiva combina valores base, globales y de proyecto. Completa slots
  heredados con la primera clave LLM disponible; omitir un prompt al cambiar modelo lo conserva.

---

## Flujo de Datos del Pipeline SDD

```
[Cliente Web (SSE)] 
        │ POST /generate/stream
        ▼
[router.py] ──> Valida Codegen Lock y Carga API Keys
        │
        ├──> Despacha a ThreadPoolExecutor
        │       │
        │       ▼
        │   [service.py: run_*_agent]
        │       │
        │       ├── 1. Pre-carga contexto de PostgreSQL en memoria
        │       │      (Brief, Roadmap, Overview, Upstream Specs, Steering)
        │       │
        │       ├── 2. Construye Prompt estructurado (system + context + human)
        │       │
        │       ├── 3. Invoca LLM (1 Solo Turno: res = model.invoke(messages))
        │       │
        │       ├── 4. Limpia cercas Markdown y extrae artefactos estructurados
        │       │
        │       ├── 5. Persistencia determinista antes de `complete`
        │       │      (`save_phase_document`/`sync_specs_to_db`)
        │       │
        │       └── 6. Ejecuta validador mecánico Fast-Path (0ms)
        │
        ├──< Emite eventos SSE en tiempo real:
        │      - "thinking" (Paso 1..4)
        │      - "rubric_evaluation" (Satisfecho)
        │      - "complete" (Contenido final persistido)
        │
        ▼
[Frontend UI] ──> Actualiza vista reactiva sin recarga
```

---

## Reglas de Implementación y Mantenimiento

1. **Nunca Reintroducir Tool-Calls en Fases de Generación**: Las fases generativas del pipeline SDD operan bajo el patrón de 1 turno directo con pre-carga de contexto en Python. No agregues instrucciones al LLM de invocar funciones `save_...` o `read_...`.
2. **Preservar el DAG de Specs**: Toda modificación a `_sync_specs_to_db` o al Roadmap debe garantizar que las dependencias entre specs queden registradas en `spec_dependencies` y el orden de specs en la columna `position`.
3. **Persistencia Determinista Obligatoria**: La persistencia de documentos debe realizarse siempre en Python mediante SQLAlchemy. Nunca asumas que el LLM invocará una herramienta de guardado.
4. **Validaciones Fast-Path de 0ms**: Mantén los validadores mecánicos (`_eval_*_mechanically`) actualizados ante cambios en las secciones o sintaxis requerida por los prompts de sistema.
5. **Aislamiento Multi-Inquilino**: Toda lectura y persistencia de documentos o specs debe estar acotada a `project_id` y `spec_id`.
6. **Resolución Unificada de Modelos (`init_chat_model`)**: Todos los modelos LLM (OpenAI, Anthropic, Google Gemini, DeepSeek) se instancian a través de `_resolve_model()` utilizando la fábrica canónica `init_chat_model()` de LangChain.
7. **Arquitectura limpia**: El módulo opera con LangChain estándar, FastAPI y SQLAlchemy 2.0 ORM; las fases generativas no usan tool-calling.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Multi-Inquilino y Anti-IDOR en Agentes y Flujos SSE:**
   - *Amenaza:* Un atacante que inicia un flujo de streaming SSE (`/projects/{project_id}/generate/stream` o `/chat/stream`) o consulta el historial de chat con un `project_id` ajeno podría leer o modificar la propiedad intelectual de otro usuario.
   - *Prevención:* Todos los endpoints en `router.py` inyectan `_authorized_project=Depends(get_authorized_project)`. Si el proyecto no pertenece a `current_user.id`, el sistema aborta de inmediato con `HTTP 404 Not Found`.
2. **Autorización en Aplicación de Propuestas de Chat:**
   - *Amenaza:* Manipulación no autorizada del estado de una propuesta (`applied` / `discarded`) en mensajes de chat (`/chat-messages/{message_id}/status`).
   - *Prevención:* `service.py` (`update_chat_message_proposal_status`) realiza un join relacional verificando que el mensaje pertenezca a un proyecto cuyo `owner_id` coincida con el `user_id` autenticado. Mensajes ajenos retornan `None` desencadenando un error 404.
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
