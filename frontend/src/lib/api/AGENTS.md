# `lib/api` — transporte hacia FastAPI

`client.ts` concentra las solicitudes autenticadas y `api.ts`/archivos auxiliares tipan operaciones de más alto nivel.

## Reglas

- Toda llamada a FastAPI debe pasar por este cliente o una abstracción tipada equivalente; no disperses `fetch` en componentes.
- Adjunta el bearer token de la sesión cuando la ruta sea privada, conserva manejo uniforme de errores y no serialices secretos en mensajes.
- Al añadir/cambiar un endpoint, define tipos request/response, actualiza el hook consumidor y conserva compatibilidad/versionado cuando haya clientes existentes.
- Las conexiones SSE requieren manejo explícito de cierre, error y eventos; no las trates como JSON de una sola respuesta.
- Excepción pública: `GET /providers/catalog` no requiere token (catálogo estático de proveedores/modelos).
- Codegen: `streamCodegenEvents`/`attachCodegenStream`/`getCodegenRun`/`cancelCodeGen` consumen el SSE de
  `/codegen/projects/{id}/...` y `/codegen/runs/{run_id}/...` (primer frame `event: run`, eventos
  `status/text/tool_call/file_written/done/error` con `seq` monótono y `done.duration_minutes`)
  con el mismo patrón de frames y retry 401 que `streamDiscovery`. `consumeSseFrames` avisa con
  `onError({code:"stream_closed"})` si el stream cierra sin `done`/`error` (no lo trates como éxito).
  `fetchCodegenSettings` consume `GET /codegen/settings` (público) para la política del sistema.
- Deployments: `getProjectDeployment`/`confirmProjectDeployment` consumen
  `GET/PUT /projects/{id}/deployment` (estado Blueprint: created/awaiting_blueprint/live,
  `deploy_url` 1-Click y `expected_urls` deterministas; sin API de Render).
- `client.ts` traduce los mensajes de error retornados por FastAPI mapeándolos contra `backendErrors` o `apiErrors` y gestiona fallbacks localizados para códigos HTTP (401, 403, 404, 429, 500).
- **Liberación de Bloqueos en Streams HTTP:** Todos los lectores de flujos (`reader = response.body.getReader()`) en `api.ts` están envueltos en bloques `try ... finally { await reader.cancel(); reader.releaseLock(); }` para evitar fugas de sockets y memoria en el navegador ante desconexiones o abortos.
