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

Los clientes usan `/auth/me/api-keys`; si cambias payloads o nombres de proveedor, actualiza `frontend/src/hooks/use-api-keys.ts`, constantes y componentes de Settings.

- La lista de proveedores y el modelo "pequeño" de auto-asignación provienen de
  `app/core/provider_catalog.py` (`small_model_for`); no dupliques listas de modelos aquí.
- Mantén en sincronía las configuraciones de agente que dependen de una clave eliminada, pero no sobrescribas prompts personalizados involuntariamente.
