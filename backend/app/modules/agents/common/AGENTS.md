# Módulo Común de Agentes SDD (`app/modules/agents/common/`)

Este paquete centraliza las utilidades de ejecución, sanitización y orquestación multi-agente en LangGraph para las fases del pipeline SDD de KOSMO.

## Arquitectura y Componentes Principales

### 1. Orquestador de Fases (`phase_graph.py`)
Implementa el patrón **Creador-Revisor con Prevención Determinista de Truncamiento** mediante una máquina de estados `StateGraph` de LangGraph:

- **`draft_creator` (`generate_draft_node`)**:
  Genera la propuesta inicial o el borrador corregido según las observaciones de la rúbrica. Inspecciona `response_metadata` mediante `is_model_output_truncated`.
- **`draft_extender` (`extend_truncated_draft_node`)**:
  Nodo reactivo de prevención que se activa cuando el modelo de IA interrumpe la salida por límite de tokens (`finish_reason in ("length", "max_tokens")` o `stop_reason == "max_tokens"`). Envía una instrucción de continuación anclada a los últimos 500 caracteres y ensambla el contenido sin duplicar texto ni encabezados.
- **`quality_auditor` (`audit_quality_node`)**:
  Audita el documento consolidado contra la rúbrica oficial de la fase mediante esquemas Pydantic estructurados (`RubricReviewResult`). Al recibir siempre el documento íntegro, elimina falsos rechazos en la rúbrica por corte abrupto.

#### Aristas Condicionales y Enrutamiento:
- **`route_draft_completion`**:
  - Si `is_truncated == True` y `continuation_count < max_continuations` (techo de seguridad = 4) $\rightarrow$ transita a `draft_extender`.
  - Si la salida finalizó naturalmente (`finish_reason == "stop"`) o alcanzó el límite de extensiones $\rightarrow$ transita a `quality_auditor`.
- **`route_quality_verdict`**:
  - Si la rúbrica es satisfecha (`status == "satisfied"`) o alcanza el límite de iteraciones $\rightarrow$ finaliza (`END`).
  - Si requiere correcciones (`status == "needs_revision"`) $\rightarrow$ retorna a `draft_creator`.

### 2. Sanitizadores y Detección de Metadatos (`content_sanitizers.py`)
- **`is_model_output_truncated(model_response)`**:
  Inspecciona los metadatos de respuesta del proveedor para detectar si la generación fue cortada por límite de tokens (`finish_reason in ("length", "max_tokens")` en OpenAI/DeepSeek, `stop_reason == "max_tokens"` en Anthropic, `finish_reason == "MAX_TOKENS"` en Google).
- **`strip_markdown_code_fences(raw_content)`**:
  Limpia bloques envolventes Markdown para normalizar el texto.
- **`extract_response_text(model_response)`**:
  Extrae el contenido textual unificado de objetos `AIMessage` o listas de bloques multimodales.

### 3. Contexto de Ejecución (`execution_context.py`)
Estructura `PhaseExecutionContext` con credenciales, proveedores, modelos, rúbricas, listeners SSE, `cancelled` (Event) y `deadline` (timestamp monotónico). Los nodos deben comprobar ambos antes y después de cada invocación LLM.

### 3.1 Persistencia y token tracking
`save_phase_document` persiste de forma síncrona/awaitable antes de `complete`; `TokenUsageLoggerCallback` registra tokens de creador/revisor y propagación sin duplicar el uso. El `timeout` del modelo se calcula como `deadline - monotonic()`, nunca como timestamp absoluto.

### 4. Fábrica de Modelos (`model_factory.py`)
Resuelve e instancia dinámicamente modelos de chat LangChain (`ChatOpenAI`, `ChatAnthropic`, `ChatGoogleGenAI`, `ChatDeepSeek`) mapeando configuraciones de `max_tokens` y temperaturas adecuadas para razonamiento o redacción formal.
