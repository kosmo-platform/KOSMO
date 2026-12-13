# `app/core` — configuración y utilidades transversales

## Responsabilidades

- `config.py`: configuración tipada cargada de variables de entorno (incl. `codegen_db_engine="sqlite"`, `codegen_max_remediation_attempts=2`, `codegen_postgres_image`, `codegen_postgres_cpus=1.0`, `codegen_postgres_memory="768m"`, `codegen_pkg_cache_volume=""`, `codegen_strict_spec_order`, `codegen_lock_mode`, `codegen_max_concurrent=5`, `codegen_max_concurrent_per_user=2`, `codegen_stack="fastapi-react"`, `pricing_sync_enabled`, `pricing_models_dev_url`, `pricing_cache_ttl_seconds`, `pricing_request_timeout_seconds`).
- `crypto.py`: cifrado, descifrado y enmascarado de claves de proveedores.
- `errors.py`: construcción uniforme de errores HTTP (`http_error()`).
- `git_security.py`: allowlist de variables de entorno (`GIT_ENV_ALLOWLIST`, `build_sanitized_git_environment`) y saneamiento de repositorios Git no confiables (`sanitize_git_workspace`).
- `json_parsing.py`: limpieza de bloques Markdown y parseo/reparación JSON compartida (`strip_markdown_fences`, `parse_repaired_json`, `parse_repaired_json_object`).
- `limiter.py`: limitación de tasa en memoria por ventana deslizante (`SlidingWindowLimiter`).
- `model_metadata.py`: tabla base embebida de precios USD de referencia usada como respaldo offline por `pricing/`.
- `workspace.py`: resolución segura de rutas locales por proyecto (`project_workspace`) evitando path traversal.
- `catalog/`: subpaquete que implementa el **Patrón Adapter / Strategy** para el catálogo dinámico de modelos (`base_adapter.py`, `schemas.py`, `adapters/`, `registry.py`, `models.py`, `service.py`).
- `pricing/`: subpaquete que implementa el **Patrón Strategy + caché L1 RAM / L2 PostgreSQL** para sincronizar tarifas USD desde `models.dev` sin nuevas dependencias (`schemas.py`, `models.py`, `base_source.py`, `sources/`, `service.py`, [pricing/AGENTS.md](pricing/AGENTS.md)).
- `provider_catalog.py`: fachada liviana que delega dinámicamente en `ProviderCatalogService` (`LLM_PROVIDERS = ("openai", "google", "anthropic", "deepseek")`, `default_model_for`, `small_model_for`, `models_for`, `opencode_models_for`, `opencode_default_model_for`, `is_opencode_model_supported`, `catalog_public`).

## Reglas críticas

- No leas ni expongas valores secretos fuera del punto que los necesita; nunca agregues valores a este archivo ni a pruebas.
- Declara una nueva variable de entorno en la configuración tipada y en `.env.example`, nunca como literal disperso.
- Usa `http_error()` para respuestas de dominio previsibles. Mantén los mensajes aptos para clientes, sin detalles internos ni secretos.
- Cualquier cambio criptográfico debe preservar la posibilidad de leer datos ya almacenados o incluir una migración/rotación planificada.
- **Modelos/proveedores**: no dupliques listas ni fallbacks de modelos en routers/servicios; usa el catálogo.
  El catálogo se expone públicamente en [`modules/providers/router.py`](../modules/providers/router.py) (`GET /api/v1/providers/catalog`) enriquecido con `model_details` de precios vía `PricingCatalogService` (`app/core/pricing/`) y el frontend lo consume directamente vía
  `useProviderCatalog` / `useProviderCatalogState` como fuente única de verdad (sin lista de proveedores quemada en `constants.ts`). `model_metadata.py` actúa solo como respaldo offline de `pricing/`.
  Las categorías de capacidad son orientación por tarea, no rankings universales.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Derivación Criptográfica Aislada por Inquilino (`crypto.py`):**
   - *Amenaza:* El compromiso de la clave simétrica de cifrado o de la base de datos permite descifrar todas las credenciales de los usuarios indiscriminadamente.
   - *Prevención:* `_user_fernet(user_id)` deriva una subclave única para cada usuario mediante `PBKDF2HMAC` (SHA-256, 100.000 iteraciones) usando `user_id` como sal única. El descifrado intenta primero la clave del inquilino y solo recurre a la clave maestra para textos cifrados heredados (backward-compatible).
2. **Limitador de Tasa Centralizado y No Bloqueante (`limiter.py`):**
   - *Amenaza:* Saturación por fuerza bruta en endpoints críticos o denegación de servicio (DoS) por peticiones concurrentes masivas.
   - *Prevención:* `SlidingWindowLimiter` usa ventanas deslizantes en memoria. Para usuarios autenticados la clave es el SHA-256 completo del bearer; para login/registro se combinan IP y cuenta; `X-Forwarded-For` solo se acepta desde `TRUSTED_PROXY_IPS`. Rechaza con HTTP 429 y `Retry-After`. Es estado por proceso: no escala a múltiples workers sin un backend compartido.
3. **Validación Preventiva de Entorno (`config.py`):**
   - *Amenaza:* Despliegue de la aplicación en producción con secretos de desarrollo (`change-in-production`) o sin `ENCRYPTION_KEY`.
   - *Prevención:* `validate_production_secrets()` se invoca al construir la app (`main.create_app`) y lanza `ValueError` si `APP_ENV=production` y el JWT o `ENCRYPTION_KEY` son inseguros.
4. **Dimensionamiento de Recursos de Contenedor de Ejecución (`config.py`):**
   - *Configuración:* `codegen_container_cpus`/`codegen_container_memory` configuran los runners de OpenCode; el runner además usa `cap_drop=ALL`, `no-new-privileges`, `pids_limit`, `read_only` y una sola clave LLM.
