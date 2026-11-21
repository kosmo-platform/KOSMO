# `modules/api_keys` — credenciales de proveedores

Este módulo almacena por usuario un conjunto cifrado de API keys, permite probar proveedores y mantiene la configuración de agentes compatible con las claves activas.

## Arquitectura de Datos (`models.py` y `repository.py`)

- **`models.py`**: `ApiKey` modela la tabla `api_keys` con clave primaria `user_id` (UUID) y columna `encrypted_keys` (JSON serializado con cifrado Fernet).
- **`repository.py`**: `ApiKeyRepository` implementa las operaciones de lectura y guardado atómico (upsert) de credenciales mediante SQLAlchemy ORM.

## Seguridad obligatoria

- Nunca loguees, devuelvas sin máscara, fijes en pruebas ni escribas una API key en documentación.
- Cifra antes de persistir y enmascara las respuestas de listado; revelar una clave requiere la confirmación definida por el contrato.
- Valida `provider` contra la lista permitida antes de invocar al proveedor.
- Mantén en sincronía las configuraciones de agente que dependen de una clave eliminada, pero no sobrescribas prompts personalizados involuntariamente.

## Integración

Los clientes usan `/auth/me/api-keys` (`GET`, `PUT`, `DELETE`, `POST /test`, `POST /{provider}/test`, `POST /{provider}/reveal`, `POST /{provider}/sync-models`); si cambias payloads o nombres de proveedor, actualiza `frontend/src/hooks/use-api-keys.ts`, constantes y componentes de Settings.

- La lista de proveedores y el modelo de auto-asignación provienen de
  `app/core/provider_catalog.py` (`default_model_for`); no dupliques listas de modelos aquí.
- Una clave LLM validada completa los slots globales ausentes de `DEFAULT_CONFIGS`,
  incluyendo código. GitHub no es proveedor LLM. Preserva elecciones y prompts existentes;
  los proyectos heredan la configuración global salvo sobrescritura propia.
- `warm_provider_catalog_from_saved_keys()` recorre al arrancar las cuentas existentes en `api_keys` (descifrando por `user_id`) para poblar/actualizar `provider_models` tras migraciones o TTL vencido.
- `test_key()` valida claves no guardadas con `sync_catalog=False` para evitar mutaciones globales en `provider_models`, mientras `_test_provider_key` usa `deactivate_missing=False` para aislar modelos entre tenants.
- Serializa las escrituras de claves por usuario para evitar pérdidas en guardados concurrentes.
- Mantén en sincronía las configuraciones de agente que dependen de una clave eliminada, pero no sobrescribas prompts personalizados involuntariamente.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Criptográfico de Bóveda por Usuario:**
   - *Amenaza:* Fuga global de todas las claves de terceros ante una filtración de la base de datos o de la clave maestra del servidor.
   - *Prevención:* `service.py` delega el cifrado a `encrypt_keys(data, user_id=user_id)` y `decrypt_keys(ciphertext, user_id=user_id)`. La clave criptográfica se deriva dinámicamente con `PBKDF2HMAC` ligada exclusivamente al UUID del usuario. Una clave cifrada para un usuario es indecifrable con la sal de otro usuario.
2. **Control Estricto de Acceso y Revelación (`/reveal`):**
   - *Amenaza:* Exfiltración no autorizada de credenciales privadas de LLM o acceso no autorizado a través de sesiones hijackeadas.
   - *Prevención:* El endpoint `/reveal` exige autenticación JWT válida mediante `get_current_user`, requiere obligatoriamente el parámetro `confirm=true` para prevenir revelaciones accidentales, filtra estrictamente por el `current_user.id` del token (impidiendo consultar claves ajenas) y está protegido con una cuota estricta de rate limiting de **10 peticiones por minuto**.
3. **Prevención de SSRF en Pruebas de Conectividad (`_test_provider_key`):**
   - *Amenaza:* Ataques de Server-Side Request Forgery (SSRF) engañando al servidor para que envíe peticiones HTTP a direcciones IP internas (127.0.0.1, 169.254.169.254, AWS metadata).
   - *Prevención:* `_test_provider_key` solo conecta con URLs hardcodeadas en `PROVIDER_TEST_CONFIG` para OpenAI, Anthropic, DeepSeek, Google y GitHub (usando además `get_model_adapter(provider)` para sincronizar modelos). Se rechaza cualquier proveedor que no figure en `VALID_PROVIDERS`.
4. **Protección contra Fuerza Bruta en Pruebas de Claves (`/test`):**
   - *Amenaza:* Agotamiento de cuotas y ataques de denegación de servicio contra proveedores externos.
   - *Prevención:* El endpoint de prueba de claves cuenta con rate limiting de **10 peticiones por minuto** por usuario. Las mutaciones (`PUT`, `DELETE`) están limitadas a **15 peticiones por minuto**.
