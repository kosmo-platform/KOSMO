# `kosmo/settings` — preferencias y proveedores

Esta área reúne los ajustes del workspace/proyecto, estándares y administración visual de claves de proveedores.

## Reglas

- El cliente nunca es autoridad sobre valores de claves: usa `useApiKeys` y las rutas enmascaradas del backend.
- Conserva el modelo de configuración global más override por proyecto.
- Valida antes de guardar, muestra errores recuperables y no almacenes la clave en localStorage ni en URLs.
- Si cambias proveedores/slots, coordina `lib/constants`, `lib/types`, hooks y los contratos backend.
  Los metadatos de proveedor (label, keyUrl, keyPrefix) se leen de `useProviderCatalog`.
- El vínculo GitHub por proyecto vive en la BD (`useProjectGithub`); no uses localStorage para repo/branch.
- `ApiKeysTab` separa "Proveedores de modelos" (`MODEL_PROVIDER_KEYS`, con inputs de API key mediante `ProviderKeyCard`) de "Integraciones"
  (GitHub gestionado mediante `GitHubOAuthCard` con flujo 1-Click OAuth 2.0, sin campos de entrada manual de token; el despliegue a Render usa el flujo Blueprint
  sin API key, no hay slot render).
- En GitHub OAuth, el frontend abre una ventana emergente (`window.open`), escucha `postMessage` (`KOSMO_GITHUB_OAUTH_SUCCESS`/`KOSMO_GITHUB_OAUTH_ERROR`), e invalida las queries de React Query (`["github_status"]`, `["api_keys"]`).
