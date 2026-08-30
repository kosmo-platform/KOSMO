# `lib/api` — transporte hacia FastAPI

`client.ts` concentra las solicitudes autenticadas y `api.ts`/archivos auxiliares tipan operaciones de más alto nivel.

## Reglas

- Toda llamada a FastAPI debe pasar por este cliente o una abstracción tipada equivalente; no disperses `fetch` en componentes.
- Adjunta el bearer token de la sesión cuando la ruta sea privada, conserva manejo uniforme de errores y no serialices secretos en mensajes.
- Al añadir/cambiar un endpoint, define tipos request/response, actualiza el hook consumidor y conserva compatibilidad/versionado cuando haya clientes existentes.
- Las conexiones SSE requieren manejo explícito de cierre, error y eventos; no las trates como JSON de una sola respuesta.
- Excepción pública: `GET /providers/catalog` no requiere token (catálogo estático de proveedores/modelos).
- Codegen: `streamCodeGen`/`cancelCodeGen` consumen el SSE de `/codegen/projects/{id}/...`
  (eventos `status/text/tool_call/file_written/done/error`) con el mismo patrón de frames y retry 401 que `streamDiscovery`.
