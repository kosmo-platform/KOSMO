# `lib/api` — transporte hacia FastAPI

`transport.ts` y `session.ts` gestionan sesión SPA (`kosmo_auth_session`), refresh en 401 y backoff `Retry-After`; `client.ts` expone `apiClient` autenticado; `generation-stream.ts` provee el parser SSE compartido; y `api.ts` tipa endpoints de proyectos, agentes y codegen (`streamTranslation` reside en `src/lib/translation.ts`).

```mermaid
sequenceDiagram
    participant CL as "client.ts (apiClient)"
    participant TR as "transport.ts + session.ts"
    participant BE as "Backend FastAPI"
    CL->>TR: "authenticatedFetch (Bearer + credentials: include)"
    TR->>BE: "Request HTTP / SSE"
    opt "401 Unauthorized"
        TR->>BE: "POST /auth/refresh (cookie HttpOnly)"
        TR->>BE: "Reintenta request con nuevo access token"
    end
    BE-->>TR: "JSON o frames SSE (generation-stream.ts)"
```

## Reglas

- Toda llamada a FastAPI debe pasar por este cliente o una abstracción tipada equivalente; no disperses `fetch` en componentes.
- Adjunta el bearer access token cuando la ruta sea privada; el refresh viaja en cookie HttpOnly y las peticiones usan `credentials: "include"`. No serialices secretos en mensajes ni URLs.
- Al añadir/cambiar un endpoint, define tipos request/response, actualiza el hook consumidor y conserva compatibilidad/versionado cuando haya clientes existentes.
- Las conexiones SSE requieren manejo explícito de cierre, error y eventos; no las trates como JSON de una sola respuesta.
- Rutas públicas sin token (`transport.ts`): `/auth/login`, `/auth/register`, `/auth/refresh`, `/providers/catalog` (catálogo dinámico del backend con `models`, `default_model`, `opencode_models`, `opencode_default_model` y `model_details` con `opencode_supported`) y `/codegen/settings`.
- Codegen: `streamCodegenEvents` (con `mode: "auto" | "generate" | "regenerate"`), `getProjectCodegenEligibility`, `attachCodegenStream`, `getCodegenRun`, `listCodegenRuns` y `cancelCodeGen` consumen `/codegen/projects/{id}/...` y `/codegen/runs/{run_id}/...` (primer frame `event: run`, eventos `status/text/tool_call/file_written/done/error` con `seq` monótono, `done.duration_minutes` y `done.warnings?`) con el mismo patrón de frames y retry 401 que `streamDiscovery`. `consumeSseFrames` avisa con
  `onError({code:"stream_closed"})` si el stream cierra sin `done`/`error` (no lo trates como éxito).
  El chat también emite error si el EOF llega sin `complete`/`error`; `useCodeGen` limita reconexiones.
  `fetchCodegenSettings` consume `GET /codegen/settings` (público) para la política del sistema.
- Deployments: `getProjectDeployment`/`confirmProjectDeployment` consumen
  `GET/PUT /projects/{id}/deployment` (estado Blueprint: `created`/`awaiting_blueprint`/`live`,
  `deploy_url` 1-Click y `expected_urls` deterministas; sin API de Render). El `PUT` envía `{ status, urls }` directamente y valida URLs en backend.
- `client.ts` traduce los mensajes de error retornados por FastAPI mapeándolos contra `backendErrors` o `apiErrors` y gestiona fallbacks localizados para códigos HTTP (401, 403, 404, 429, 500).
- **Liberación de Bloqueos en Streams HTTP:** Todos los lectores de flujos (`reader = response.body.getReader()`) en `api.ts` están envueltos en bloques `try ... finally { await reader.cancel(); reader.releaseLock(); }` para evitar fugas de sockets y memoria en el navegador ante desconexiones o abortos.
