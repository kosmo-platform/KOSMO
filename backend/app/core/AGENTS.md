# `app/core` — configuración y utilidades transversales

## Responsabilidades

- `config.py`: configuración tipada cargada de variables de entorno.
- `crypto.py`: cifrado, descifrado y enmascarado de claves de proveedores.
- `errors.py`: construcción uniforme de errores HTTP.
- `catalog/`: subpaquete que implementa el **Patrón Adapter / Strategy** para el catálogo dinámico de modelos (`base_adapter.py`, `adapters/`, `registry.py`, `models.py`, `service.py`).
- `provider_catalog.py`: fachada liviana que delega dinámicamente en `ProviderCatalogService` manteniendo retrocompatibilidad. (label, lista de modelos,
  `default_model`, `small_model`, `key_url`, `key_prefix`) y helpers
  (`default_model_for`, `small_model_for`, `models_for`, `catalog_public`, `LLM_PROVIDERS`).

## Reglas críticas

- No leas ni expongas valores secretos fuera del punto que los necesita; nunca agregues valores a este archivo ni a pruebas.
- Declara una nueva variable de entorno en la configuración tipada y en `.env.example`, nunca como literal disperso.
- Usa `http_error()` para respuestas de dominio previsibles. Mantén los mensajes aptos para clientes, sin detalles internos ni secretos.
- Cualquier cambio criptográfico debe preservar la posibilidad de leer datos ya almacenados o incluir una migración/rotación planificada.
- **Modelos/proveedores**: no dupliques listas ni fallbacks de modelos en routers/servicios; usa el catálogo.
  El catálogo se expone públicamente en `GET /api/v1/providers/catalog` y el frontend lo consume vía
  `useProviderCatalog` (`constants.ts` solo es fallback de carga). Los precios viven aparte en
  `model_metadata.py` (tarifas USD por millón, caché, contexto largo, fuente y fecha de verificación).
  Las categorías de capacidad son orientación por tarea, no rankings universales.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Derivación Criptográfica Aislada por Inquilino (`crypto.py`):**
   - *Amenaza:* El compromiso de la clave simétrica de cifrado o de la base de datos permite descifrar todas las credenciales de los usuarios indiscriminadamente.
   - *Prevención:* `_derive_user_key(master_key, user_id)` genera una subclave única para cada usuario mediante `PBKDF2HMAC` (SHA-256, 100.000 iteraciones) usando el `user_id` como sal única. El descifrado intenta primero la clave del inquilino y solo recurre a la clave maestra para textos cifrados heredados (backward-compatible).
2. **Limitador de Tasa Centralizado y No Bloqueante (`limiter.py`):**
   - *Amenaza:* Saturación por fuerza bruta en endpoints críticos o denegación de servicio (DoS) por peticiones concurrentes masivas.
   - *Prevención:* `SlidingWindowLimiter` computa marcas de tiempo en memoria en ventanas deslizantes por IP o identificador de usuario/token. Rechaza peticiones excesivas con HTTP 429 e inyecta la cabecera `Retry-After`.
3. **Validación Preventiva de Entorno (`config.py`):**
   - *Amenaza:* Despliegue de la aplicación en producción con secretos de desarrollo (`change-in-production`) o sin `ENCRYPTION_KEY`.
   - *Prevención:* El método `validate_production_secrets()` se ejecuta durante el ciclo de vida de arranque (lifespan) y lanza `ValueError` bloqueando la ejecución si se detectan credenciales inseguras en `APP_ENV=production`.
4. **Dimensionamiento de Recursos de Contenedor de Ejecución (`config.py`):**
   - *Configuración:* `codegen_container_cpus` fijado en 2.5 CPUs y `codegen_container_memory` fijado en 2.5g RAM para los contenedores autónomos de OpenCode, garantizando capacidad para compilaciones pesadas de Vite/TypeScript y Node.js sin agotar los recursos de la máquina host.
