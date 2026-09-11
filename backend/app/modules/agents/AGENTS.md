# `modules/agents` — orquestación SDD y LLM

## Responsabilidad

Este módulo implementa las fases asistidas por LLM y su conversación: discovery, roadmap, specs, overview, requirements, design y tasks. El router SSE `POST /agents/projects/{project_id}/generate/stream` selecciona la fase mediante `doc_key`, carga claves y preferencias del usuario y transmite progreso/evaluaciones de rúbrica.

## Arquitectura de Persistencia y Modelos (`models.py` y `repository.py`)

- **`models.py`**:
  - `AgentConfig`: configuraciones de agentes y prompts por usuario y proyecto (`agent_configs`).
  - `ChatMessage`: mensajes del asistente conversacional por fase y especificación (`chat_messages`).
  - `TokenUsageLog`: registro de consumo de tokens y costes asociados (`token_usage_logs`).
- **`repository.py`**:
  - `AgentConfigRepository`: lectura jerárquica y guardado de configuraciones de agentes.
  - `ChatRepository`: persistencia y recuperación del historial conversacional por fase y módulo.
  - `TelemetryRepository`: registro y agregaciones analíticas de tokens consumidos.
- **Herramientas de Agentes (`tools.py`)**:
  - Las herramientas de LangChain invocadas por los agentes se ejecutan en hilos síncronos y gestionan la persistencia mediante sesiones síncronas de SQLAlchemy (`get_sync_session()`), operando directamente sobre las entidades `Document`, `Spec` y `SpecDependency`.
- **Logging**:
  - Toda la orquestación y streaming utiliza logging estructurado mediante `logger = logging.getLogger(__name__)` en lugar de `print()`.

## Artefactos y configuración

- El contenido de fase se persiste como documentos del proyecto/spec; conserva las claves de documento activas y valida cualquier cambio contra sus lectores.
- **Convención del árbol de directorios (`design_files`)**: la raíz es `src/` (sin raíces
  inventadas tipo `proyecto/`); backend canónico `src/backend/pyproject.toml` +
  `src/backend/backend/` (paquete `backend`, import `backend.main` — coincide con el Dockerfile
  del codegen); scaffold marcado [Existente] cuando ya se generó. Ver `system_prompts.py`
  (DESIGN_CREATOR) y el docstring de `save_design_files`. Cambios aquí afectan directamente a la
  generación de código: coordinar con `codegen/templates.py` (reglas del prompt + gate de contrato).
- `config_service.py` mezcla valores por defecto con preferencias globales y overrides `project_{project_id}.<slot>`.
- `prompts.py`, `system_prompts.py` y las rúbricas forman parte del comportamiento del producto: modifícalos con la misma revisión que código y contratos.
- `propagation/` analiza impactos hacia specs posteriores; consulta su guía local.

## Reglas de ejecución

- No llames un proveedor si el usuario no tiene una clave configurada para él; nunca incluyas la clave en SSE, chat, logs o excepciones.
- La resolución de proveedor/modelo y sus fallbacks usan `app/core/provider_catalog.py`
  (`default_model_for`, `LLM_PROVIDERS`); no escribas literales de modelos en routers/servicios.
- DeepSeek: `deepseek-v4-pro` se invoca con `thinking` habilitado; `deepseek-v4-flash` con thinking deshabilitado (rama deepseek de `_resolve_model`).
- Los callbacks de trabajo bloqueante se puentean al event loop de forma segura. Conserva el formato SSE ya consumido por la UI.
- Un chat no es fuente de verdad de estado aplicado: la persistencia de documentos y propuestas lo es.
- Distingue rutas/artefactos activos de compatibilidades o referencias históricas mediante evidencia de alcance.
- **Integridad durante codegen**: antes de arrancar cada fase, el router pasa por
  `app/modules/codegen/lock.py` (`_assert_phase_writable`): con un run de codegen activo en el
  proyecto se rechaza con 409 (fases globales + specs implementadas/en curso/upstream; fases de
  specs no generadas siguen permitidas). Además, `assert_phase_order`
  (CODEGEN_STRICT_SPEC_ORDER, default true) bloquea generar fases de una spec hasta que TODAS
  las specs anteriores están terminadas (orden spec-por-spec). La fase `code` está vetada aquí
  (usa el endpoint de codegen).

## Validación

Ejecuta las pruebas de propagación pertinentes y prueba de forma manual una generación solo con credenciales autorizadas. No conviertas prompts o rúbricas en secretos.
