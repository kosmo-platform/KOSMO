# `app/core` — configuración y utilidades transversales

## Responsabilidades

- `config.py`: configuración tipada cargada de variables de entorno.
- `crypto.py`: cifrado, descifrado y enmascarado de claves de proveedores.
- `errors.py`: construcción uniforme de errores HTTP.
- `provider_catalog.py`: **única fuente de verdad** de proveedores/modelos (label, lista de modelos,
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
  `token_tracking_service.py` (solo modelos vigentes).
