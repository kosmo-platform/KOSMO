# `kosmo/settings` — preferencias y proveedores

Esta área reúne los 7 componentes de ajustes globales y por proyecto (`WorkspaceGeneralTab.tsx`, `ProjectGeneralTab.tsx`, `StandardsTab.tsx`, `ApiKeysTab.tsx`, `ProviderKeyCard.tsx`, `GitHubOAuthCard.tsx`, `GitHubDevicePrompt.tsx`).

## Reglas

- `WorkspaceGeneralTab` administra únicamente idioma de la UI (`es`/`en`) y tema claro/oscuro (`kosmo_lang`, `kosmo_theme`).
- `ProjectGeneralTab` integra `<ProjectLanguageField>` y `<ProjectDescriptionEditor>`, usa guardado explícito (`handleSave`, `isDirty`, sin autoguardado para evitar el bug de `tags` con coma), respeta `metadataLocked` (bloquea `name` y `description` cuando ya hay fases generadas manteniendo `tags` editables) y ofrece traducción manual mediante el botón que dispara `kosmo:translate-project` (sin disparo automático).

- El cliente nunca es autoridad sobre valores de claves: usa `useApiKeys` y las rutas enmascaradas del backend.
- Conserva el modelo de configuración global más override por proyecto.
- Valida antes de guardar, muestra errores recuperables y no almacenes la clave en localStorage ni en URLs.
- Si cambias proveedores/slots, coordina `lib/constants`, `lib/types`, hooks y los contratos backend.
  Los metadatos de proveedor (label, keyUrl, keyPrefix) se leen de `useProviderCatalog`.
- El vínculo GitHub por proyecto vive en la BD (`useProjectGithub`); no uses localStorage para repo/branch.
- Las etiquetas se editan en `ProjectGeneralTab` y se guardan en `projects.tags`; el filtro de etiquetas del listado está oculto por producto.
- La Constitución Técnica es `steering` por proyecto (`StandardsTab`, tab Constitution) en modo **solo lectura** (`Solo lectura (estándar oficial KOSMO)`), leyendo el documento del proyecto vía `getProjectDocumentContent` y, como respaldo, `default_steering_markdown` + `technology_stack` servidos por `GET /api/v1/codegen/settings` (`useCodegenSettings`), con vista previa/raw y copia al portapapeles. No hay editor global ni plantilla hardcoded en frontend.
- `ApiKeysTab` separa "Proveedores de modelos" (`MODEL_PROVIDER_KEYS`, con inputs de API key mediante `ProviderKeyCard`, que incluye el desplegable opcional `"Ver modelos y precios"` para abrir la tabla `ProviderPricingCatalog` solo cuando el usuario lo presiona) de "Integraciones"
  (GitHub gestionado mediante `GitHubOAuthCard` con OAuth Device Flow, sin campos de entrada manual de token; el despliegue a Render usa el flujo Blueprint
  sin API key, no hay slot render).
- `useGithubOAuth` coordina inicio, polling secuencial con intervalo, cancelación y limpieza al cerrar sesión/cambiar usuario o desmontar. Renovar el JWT del mismo usuario conserva el intento.
- `GitHubDevicePrompt` muestra el código y un botón que abre GitHub en una ventana emergente centrada, sin navegar la pestaña de KOSMO. La ventana se abre desde el clic, se elimina su `opener` antes de navegar y se cierra al terminar/cancelar/desmontar. Si el navegador la bloquea, muestra cómo permitirla y reintentar. No hay `postMessage`: la autorización sigue usando Device Flow y polling. Al aprobar se invalidan `github_status`, `api_keys` y todos los vínculos `project_github`.
