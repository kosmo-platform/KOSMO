# `modules/providers` — catálogo público y fuente única de verdad de proveedores

Este módulo expone la capa HTTP pública (`/api/v1/providers/*`) sobre el núcleo compartido `app/core/catalog/` y `app/core/pricing/`.

## Responsabilidad y límites

- **`router.py`**: expone `GET /api/v1/providers/catalog` tipado mediante `ProviderCatalogEntrySchema`, sirviendo al frontend la lista oficial de proveedores LLM, sus metadatos (`label`, `key_url`, `billing_url`, `key_prefix`, `is_llm`), modelos activos y tarifas USD.
- **`schemas.py`**: define `ModelDetailsSchema` y `ProviderCatalogEntrySchema` como contrato OpenAPI del catálogo público.
- **Sin `models.py` ni duplicación de estado**: la persistencia de modelos descubiertos (`provider_models`), los adaptadores oficiales y la tabla de precios (`model_pricing_rates`) permanecen en `app/core/catalog/` y `app/core/pricing/` porque son consumidos transversalmente por `agents`, `codegen`, `api_keys`, `projects` y `quality_gates`.
- **Diferencia frente a `modules/api_keys`**: `providers` publica capacidades globales del sistema (sin secretos ni autenticación); `api_keys` custodia credenciales cifradas por usuario (`/auth/me/api-keys`).
