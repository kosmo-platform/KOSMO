# Catálogo Dinámico de Tarifas LLM (`app/core/pricing/`)

Este paquete implementa el **Patrón Strategy + L1/L2 Cache + Fallback Offline** para mantener actualizadas las tarifas USD por millón de tokens de los modelos de OpenAI, Google, Anthropic y DeepSeek sin instalar SDKs/proxies de terceros (`litellm`) ni bloquear el flujo de generación.

## Arquitectura y Flujo de Resolución

```mermaid
flowchart TB
    CALL["calculate_token_cost / get_catalog / Codegen.accumulate_usage"] --> SVC["PricingCatalogService (service.py)"]
    SVC --> L1["L1: Caché RAM en proceso (TTL configurable, 12h default)"]
    L1 -->|"Hit vigente"| RATE["ModelRate + context_tiers"]
    L1 -->|"Miss / Vencida"| L2["L2: PostgreSQL model_pricing_rates (models.py)"]
    L2 -->|"Vigente"| RATE
    L2 -->|"Expirada & pricing_sync_enabled=True"| STRAT["BasePricingSource (base_source.py)"]
    STRAT --> MD["ModelsDevPricingSource (https://models.dev/api.json + ETag 304)"]
    STRAT -->|"Fallo red / offline"| FB["StaticFallbackSource (model_metadata.py)"]
```

## Archivos y Componentes

- **`schemas.py` (`CostTier`, `ModelRate`, `PricingFetchResult`, `validated_price`)**:
  DTOs inmutables que validan precios finitos (`0 <= precio <= 10_000`), caché de lectura/escritura, tarifa diferenciada de razonamiento (`reasoning_price`) y tramos por contexto largo (`context_tiers`); `PricingFetchResult` transporta también `opencode_models`, `opencode_provider_blocks` y `temperature_unsupported`.
- **`models.py` (`ModelPricingRate`)**:
  Entidad SQLAlchemy persistida en `model_pricing_rates` (`uq_model_pricing_rate(provider, model_id)`), re-exportada en `app/db/models.py` y gestionada por Alembic (`20261119_2330`). Guarda la copia L2 duradera entre reinicios y entre workers.
- **`base_source.py` (`BasePricingSource`)**:
  Interfaz abstracta Strategy (`fetch(etag, timeout) -> PricingFetchResult`).
- **`sources/models_dev.py` (`ModelsDevPricingSource`)**:
  Consume `settings.pricing_models_dev_url` (`https://models.dev/api.json`) con compresión `gzip` y cabecera `If-None-Match` (`ETag` → `304 Not Modified`), filtra **estrictamente** los 4 proveedores soportados (`openai`, `google`, `anthropic`, `deepseek`), normaliza `tiers` / `context_over_200k`, extrae modelos compatibles con OpenCode (`parse_opencode_models`: `tool_call: true`, `"text"` en `modalities.output`, `limit.output >= 16384` cuando esté informado, y descarte dinámico de nichos no aptos para build completo como `-nano`, `image`, `live-preview`, `deep-research`, `healthcare` y `daybreak-*`), bloques de proveedor para sembrar `models.json` (`extract_opencode_provider_blocks` / `sanitize_opencode_provider_blocks`, limpiando `"status": "deprecated"` para que OpenCode CLI no oculte modelos vivos) y modelos sin soporte de `temperature` (`parse_temperature_unsupported`), y rechaza URLs no HTTPS salvo `localhost`/`127.0.0.1` en test.
- **`sources/static_fallback.py` (`StaticFallbackSource`)**:
  Envuelve `app/core/model_metadata.py` como último respaldo garantizado sin conectividad ni base de datos.
- **`service.py` (`PricingCatalogService`)**:
  Fuente única de verdad con bloqueo por hilo (`_lock` y `_refresh_lock` sin tormenta de peticiones), enfriamiento tras error (`300s`), rechazo de respuestas vacías (`total == 0`) y resolución jerárquica: exacto → alias canónico (`deepseek-chat` → `deepseek-flash`, propagando tarifas dinámicas sobre alias como `deepseek-v4-flash`) → snapshot/prefijo acotado → fallback estático. La lectura L2 (`_load_l2_once`) reintenta si la BD aún no estaba lista y ordena por `synced_at` ascendente para preservar el último `ETag`; `refresh_if_needed(force=True)` ignora el `ETag` anterior. Además persiste en caché L1 + disco (`kosmo_models_dev_opencode_cache.json`) la compatibilidad con OpenCode (`opencode_models_for`, `is_opencode_supported`, `get_opencode_models_cache_json`), el aprendizaje dinámico de `temperature` (`supports_temperature`, `mark_temperature_unsupported`) y el registro en vivo de modelos limitados para codegen tras rechazos o bloqueos de tareas (`is_code_limited`, `mark_code_limited`).

## Disparadores de Actualización (Cero Latencia en Runtime)

1. **Sincronización inicial al arrancar (`main.create_app`)**: `warm_cache_async(on_ready=ApiKeysService.sync_provider_catalog_from_saved_keys)` carga L1/L2 en un hilo daemon no bloqueante y sincroniza `provider_models` con las claves ya guardadas de cuentas existentes.
2. **Al sincronizar modelos (`ProviderCatalogService.sync_provider_models`) y en arranque en frío (`get_catalog`)**: cuando llega un `model_id` nuevo sin tarifa, L1 dinámica aún está vacía o vence el TTL (`PRICING_CACHE_TTL_SECONDS`, `43200s` default), sincroniza tarifas con `ETag` (`304 Not Modified`).
3. **Refresh-on-miss controlado (`allow_miss_refresh=True`)**: habilitado en llamadas LangChain/monitoreo con enfriamiento de `300s`; **deshabilitado** en `telemetry_and_persistence.accumulate_usage` de Codegen (`allow_miss_refresh=False`) para nunca frenar pasos de OpenCode, donde `calculate_token_cost(..., round_result=False)` conserva precisión sub-microdólar al sumar paso a paso.

## Reglas Críticas

- **Cero dependencias de proxy externas**: nunca instales `litellm` en KOSMO; usa `httpx` + validación estricta de esquema sobre datos JSON.
- **Sin llamadas HTTP reales en tests**: bajo `PYTEST_CURRENT_TEST`, `warm_cache_async`, el refresco en `sync_provider_models` y `allow_miss_refresh` omiten red real salvo que se inyecte o parchee explícitamente un origen de prueba.
- **Inmutabilidad histórica**: actualizar tarifas solo afecta cálculos futuros; nunca recalcules filas históricas de `token_usage_logs`.
