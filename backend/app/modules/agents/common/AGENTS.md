# Módulo Común de Agentes SDD (`app/modules/agents/common/`)

Este paquete centraliza las utilidades de ejecución, sanitización y orquestación multi-agente en LangGraph para las fases del pipeline SDD de KOSMO.

## Arquitectura y Componentes Principales

### 1. Orquestador de Fases (`phase_graph.py`)
Implementa el patrón **Creador-Revisor con Prevención Determinista de Truncamiento** mediante una máquina de estados `StateGraph` de LangGraph:

```mermaid
stateDiagram-v2
    [*] --> draft_creator
    draft_creator --> draft_extender : "is_truncated && continuation < 4"
    draft_extender --> draft_extender : "still truncated"
    draft_extender --> quality_auditor : "completed or max_continuations"
    draft_creator --> quality_auditor : "finish_reason stop"
    quality_auditor --> [*] : "satisfied or max_iterations (3)"
    quality_auditor --> draft_creator : "needs_revision"
```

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
  Extrae el contenido textual unificado de objetos `AIMessage` o listas de bloques multimodales, descartando explícitamente bloques no textuales de razonamiento/herramientas (`thinking`, `redacted_thinking`, `reasoning`, `reasoning_content`, `tool_use`, `tool_call`, `server_tool_use` y bloques con `thought=True`).

- **`compact_design_classes_for_prompt(raw)`**: compacta diagramas Apollon eliminando coordenadas visuales y dejando solo clases, atributos, métodos y relaciones.

### 3. Contexto, Persistencia, Idioma y Fast-Path
- **`execution_context.py`**: `PhaseExecutionContext` con credenciales, proveedor/modelo, listeners SSE, `cancelled` (`threading.Event`) y `deadline` monotónico (importa `TokenUsageLoggerCallback` desde `agents/token_tracking_service.py`).
- **`persistence_helpers.py`**: `save_phase_document` (persistencia síncrona/awaitable antes de `complete`) y sincronización determinista de specs/dependencias.
- **`document_language.py`**: `project_document_model`, `DOCUMENT_PHASES`, `phase_prompt_messages` y utilidades de idioma del proyecto (`es`/`en`).
- **`fast_path_evaluators.py`**: constructores explícitos de tarjetas resumen SSE post-persistencia (`build_phase_verification_summary`, `build_specs_verification_summary`, `build_design_verification_summary`, `serialize_evaluation`).
- **`notification_helpers.py` & `phase_messages.py`**: helpers para emisión de progreso/eventos SSE y construcción de mensajes por iteración sin duplicar borradores previos.

### 4. Fábrica de Modelos (`model_factory.py`)
Resuelve e instancia dinámicamente modelos de chat LangChain (`ChatOpenAI`, `ChatAnthropic`, `ChatGoogleGenAI`, y para DeepSeek usa `init_chat_model` con `lc_provider="openai"` y `base_url="https://api.deepseek.com"`, conservando el monkeypatch sobre `ChatDeepSeek`) ajustando el tope de tokens de salida según `PricingCatalogService` (`max_output_tokens`, sin exceder el máximo real del modelo ni el umbral no-streaming de Anthropic, y ampliando modelos razonadores/DeepSeek Thinking hasta `32768`), evitando `thinking_budget=0` en variantes `pro`/`thinking` de Gemini, omitiendo `temperature` dinámicamente según `PricingCatalogService.supports_temperature(provider, model_name)` y familias razonadoras (`o1`/`o3`/`o4`/`gpt-5`/`gpt-6`/`deepseek-v4-pro`/`reasoner`), y envolviendo toda instancia en `_AdaptiveChatModel` (que intercepta rechazos `400`/`422` de `temperature` o `thinking_budget`, aprende la restricción en `PricingCatalogService.mark_temperature_unsupported` y reintenta transparentemente).
