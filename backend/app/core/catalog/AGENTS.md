# Catálogo Dinámico de Modelos y Proveedores (`app/core/catalog/`)

Este paquete implementa el **Patrón Adapter / Strategy** para mantener los modelos de IA de KOSMO actualizados dinámicamente mediante consultas a las APIs oficiales de cada proveedor, **sin modelos quemados (zero burned-in) ni mocks**.

## Arquitectura y Componentes

```mermaid
flowchart LR
    AK["api_keys._validate_provider_api_key / sync-models"] --> REG["registry.get_model_adapter(provider)"]
    REG --> ADP["adapters/{openai,google,anthropic,deepseek}.py"]
    ADP -->|"DiscoveredModel[]"| SVC["ProviderCatalogService (service.py)"]
    SVC --> DB["provider_models (models.py)"]
    SVC --> API["GET /api/v1/providers/catalog"]
```

1. **`schemas.py` (`RequestConfig`, `DiscoveredModel`)**:
   DTOs comunes independientes de proveedor para construir peticiones y normalizar modelos descubiertos.
2. **`base_adapter.py` (`BaseModelAdapter`)**:
   Interfaz abstracta que define `build_request(api_key) -> RequestConfig`, `parse_models(payload) -> list[DiscoveredModel]` y el hook opcional `next_page_params(payload)` para paginación (`GoogleModelAdapter` sigue `nextPageToken`).
3. **`adapters/`**:
   Implementaciones concretas que consumen los endpoints oficiales:
   - `openai.py`: Consulta `https://api.openai.com/v1/models` y filtra familias de inferencia activa (`gpt-4*`, `gpt-5*`, `gpt-6*`, `o1*`, `o3*`, `o4*`, `chatgpt-*`), descartando embeddings, audio (`transcribe`, `diarize`), imagen (`image`), búsquedas en vista previa (`preview-search`) y snapshots cerrados (`0314`); marca `o1`/`o3`/`o4` y `gpt-5`/`gpt-6` (salvo `chat-latest`) como razonadores.
   - `google.py`: Consulta `v1beta/models`, valida el método `generateContent`, limpia el prefijo `models/` y excluye modelos discontinuados (`gemini-1.0*`, `imagen-*`) y snapshots fijos (`*-001`).
   - `anthropic.py`: Consulta `v1/models` de Anthropic y extrae los modelos conversacionales `claude-*`.
   - `deepseek.py`: Consulta `/models` de DeepSeek, acepta prefijos `deepseek-*` y marca `is_reasoning=True` cuando el ID contiene `reasoner`, `r1` o `pro`.

4. **`registry.py`**:
   Registro central que asocia cada identificador de proveedor (`openai`, `google`, `anthropic`, `deepseek`) con su adaptador correspondiente mediante `get_model_adapter()`.

5. **`models.py` (`ProviderModel`)**:
   Modelo SQLAlchemy que persiste en PostgreSQL los modelos descubiertos en la tabla `provider_models` (`model_id: String(120)`, asegurada vía Alembic `20261120_0001`) con unicidad `(provider, model_id)`.

6. **`service.py` (`ProviderCatalogService`)**:
   Servicio unificado que actúa como **Sola Fuente de Verdad (Single Source of Truth)**:
   - `default_catalog.json`: Contiene la estructura base de proveedores (`openai`, `google`, `anthropic`, `deepseek`, más `github`) con `models: []` (cero modelos quemados).
   - Carga y sirve exclusivamente los modelos persistidos en PostgreSQL (`provider_models`) descubiertos de llamadas reales (`get_catalog`, `default_model_for`, `small_model_for`, `models_for`, `opencode_models_for`, `opencode_default_model_for`, `is_opencode_model_supported`), disparando `PricingCatalogService.refresh_if_needed(force=False)` si L1 dinámica está vacía en arranque en frío y enriqueciendo `model_details` desde memoria con las tarifas, soporte OpenCode (`opencode_supported`) y estado `code_limited` de `PricingCatalogService` (`app/core/pricing/`). Además calcula la intersección dinámica `opencode_models` y `opencode_default_model` (`tool_call: true`, salida `"text"`, sin nichos no-codegen en `models.dev`, y priorizando candidatos sin `code_limited` como default manteniendo la selección manual) para el slot `code` sin restringir el catálogo completo de LangChain.
   - Sincroniza modelos obtenidos de las respuestas HTTP de validación de claves en `sync_provider_models(..., deactivate_missing=...)` (truncando `model_id[:120]` / `display_name[:150]`). En uso multi-tenant desde `_validate_provider_api_key`, `deactivate_missing=False` evita que la clave restringida de un usuario desactive modelos de otro usuario; las pruebas de claves no guardadas (`test_key`) usan `sync_catalog=False` para no mutar la BD global. Cuando finaliza un barrido multi-key (`ApiKeysService.sync_provider_catalog_from_saved_keys`), `deactivate_stale_models(provider, seen_since)` apaga los modelos que ninguna clave activa volvió a recibir, y `deactivate_model(provider, model_id)` permite desactivar en caliente un modelo confirmado como retirado/deprecado globalmente.
   - Provee resolución resiliente (`resolve_model`) y selección de defecto sin IDs retirados en `insignia_map`.

## Invariante de Seguridad y Gating de API Keys

- **Cero Modelos Quemados**: Si un proveedor no ha sido sincronizado con una clave válida, su lista de modelos es estrictamente `[]`.
- **Autenticación Externa Obligatoria**: Las APIs de OpenAI, Google, Anthropic y DeepSeek exigen tokens válidos (retornan `HTTP 401 Unauthorized` ante peticiones sin autenticación). El backend nunca realiza consultas a proveedores si la API key no está registrada en el sistema.
- **Sincronización Transparente**: El descubrimiento de modelos en vivo ocurre durante la validación de la clave (`_validate_provider_api_key`), al consultar claves existentes si la BD está limpia (o en segundo plano cuando `last_synced_at` supera el TTL), o a través del endpoint autenticado `POST /api/v1/auth/me/api-keys/{provider}/sync-models`.
