# `modules/api_keys` — credenciales de proveedores

Este módulo almacena por usuario un conjunto cifrado de API keys, permite probar proveedores y mantiene la configuración de agentes compatible con las claves activas.

## Arquitectura de Datos (`models.py` y `service.py`)

- **`models.py`**: `ApiKey` modela la tabla `api_keys` con clave primaria `user_id` (UUID) y columna `encrypted_keys` (JSON serializado con cifrado Fernet).
- **`service.py`**: `ApiKeysService` implementa las operaciones de lectura y guardado atómico (`_lock_or_create_api_key_row` + `_save_or_update_api_key_row`) mediante SQLAlchemy ORM (`get_sync_session`).

## Seguridad obligatoria

- Nunca loguees, devuelvas sin máscara, fijes en pruebas ni escribas una API key en documentación.
- Cifra antes de persistir y enmascara las respuestas de listado; revelar una clave requiere la confirmación definida por el contrato.
- Valida `provider` contra la lista permitida antes de invocar al proveedor.
- Mantén en sincronía las configuraciones de agente que dependen de una clave eliminada, sin reescribir elecciones de proveedor/modelo válidas de otros slots.

## Integración

Los clientes usan `/auth/me/api-keys` (`GET`, `PUT`, `DELETE`, `POST /test`, `POST /{provider}/test`, `POST /{provider}/reveal`, `POST /{provider}/sync-models`); si cambias payloads o nombres de proveedor, actualiza `frontend/src/hooks/use-api-keys.ts`, constantes y componentes de Settings.

- La lista de proveedores y el modelo de auto-asignación provienen de
  `app/core/provider_catalog.py` (`default_model_for`); no dupliques listas de modelos aquí.
- `ApiKeysService` ya no manipula directamente el modelo ORM `AgentConfig`; delega la inicialización y reasignación de slots en `AgentConfigService.initialize_unassigned_agent_slots(...)` y `AgentConfigService.reassign_agent_slots_after_key_removal(...)`, exponiendo `read_user_keys_in_session` y `has_storage_table` para lectura encapsulada de credenciales. Preserva elecciones existentes;
  los proyectos nuevos copian un snapshot de la configuración global al crearse, sin mutar proyectos existentes.
- `sync_provider_catalog_from_saved_keys(target_provider=None)` recorre al arrancar (y al vencerse el TTL o detectarse desfase de fechas en `get_keys()`) **todas** las cuentas activas en `api_keys` para un proveedor, construye la unión multi-tenant en `provider_models` y poda mediante `ProviderCatalogService.deactivate_stale_models()` los modelos no vistos durante el barrido (si al menos una cuenta devolvió catálogo válido).
- `test_key()` valida claves no guardadas con `sync_catalog=False` para evitar mutaciones globales en `provider_models`, mientras `_validate_provider_api_key` sigue `nextPageToken` (hasta 10 páginas) y usa `deactivate_missing=False` para aislar modelos entre tenants individuales.
- Serializa las escrituras de claves por usuario para evitar pérdidas en guardados concurrentes.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Criptográfico de Bóveda por Usuario:**
   - *Amenaza:* Fuga global de todas las claves de terceros ante una filtración de la base de datos o de la clave maestra del servidor.
   - *Prevención:* `service.py` delega el cifrado a `encrypt_keys(data, user_id=user_id)` y `decrypt_keys(ciphertext, user_id=user_id)`. La clave criptográfica se deriva dinámicamente con `PBKDF2HMAC` ligada exclusivamente al UUID del usuario. Una clave cifrada para un usuario es indecifrable con la sal de otro usuario.
2. **Control Estricto de Acceso y Revelación (`/reveal`):**
   - *Amenaza:* Exfiltración no autorizada de credenciales privadas de LLM o acceso no autorizado a través de sesiones hijackeadas.
   - *Prevención:* El endpoint `/reveal` exige autenticación JWT válida mediante `get_current_user`, requiere obligatoriamente el parámetro `confirm=true` para prevenir revelaciones accidentales, filtra estrictamente por el `current_user.id` del token (impidiendo consultar claves ajenas) y está protegido con una cuota estricta de rate limiting de **10 peticiones por minuto**.
3. **Prevención de SSRF en Pruebas de Conectividad (`_validate_provider_api_key`):**
   - *Amenaza:* Ataques de Server-Side Request Forgery (SSRF) engañando al servidor para que envíe peticiones HTTP a direcciones IP internas (127.0.0.1, 169.254.169.254, AWS metadata).
   - *Prevención:* `_validate_provider_api_key` solo conecta con URLs hardcodeadas en `PROVIDER_VALIDATION_ENDPOINTS` para OpenAI, Anthropic, DeepSeek, Google y GitHub (usando además `get_model_adapter(provider)` para sincronizar modelos). Se rechaza cualquier proveedor que no figure en `VALID_PROVIDERS`.
4. **Protección contra Fuerza Bruta en Pruebas de Claves (`/test`):**
   - *Amenaza:* Agotamiento de cuotas y ataques de denegación de servicio contra proveedores externos.
   - *Prevención:* El endpoint de prueba de claves cuenta con rate limiting de **10 peticiones por minuto** por usuario. Las mutaciones (`PUT`, `DELETE`) están limitadas a **15 peticiones por minuto**.
