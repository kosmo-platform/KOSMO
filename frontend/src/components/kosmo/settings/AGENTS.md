# `kosmo/settings` — preferencias y proveedores

Esta área reúne los ajustes del workspace/proyecto, estándares y administración visual de claves de proveedores.

## Reglas

- El cliente nunca es autoridad sobre valores de claves: usa `useApiKeys` y las rutas enmascaradas del backend.
- Conserva el modelo de configuración global más override por proyecto.
- Valida antes de guardar, muestra errores recuperables y no almacenes la clave en localStorage ni en URLs.
- Si cambias proveedores/slots, coordina `lib/constants`, `lib/types`, hooks y los contratos backend.
  Los metadatos de proveedor (label, keyUrl, keyPrefix) se leen de `useProviderCatalog`.
- El vínculo GitHub por proyecto vive en la BD (`useProjectGithub`); no uses localStorage para repo/branch.
- `ApiKeysTab` separa "Proveedores de modelos" (`MODEL_PROVIDER_KEYS`) de "Integraciones"
  (`INTEGRATION_PROVIDER_KEYS`: github + render). La clave de Render valida contra
  `GET /v1/owners` en el backend (slot `render` de `PROVIDER_TEST_CONFIG`).
