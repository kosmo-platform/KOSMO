# `modules/deployments` — despliegue del código generado a Render

Orquesta el despliegue del código que el módulo `codegen` genera y sube a GitHub. El
usuario solo aporta su **API key de Render** (guardada encriptada en `api_keys`, slot
`render`, validada con `GET /v1/owners`) y su cuenta Render debe tener **GitHub
conectado** (Account Settings → Git Providers).

## Arquitectura

```mermaid
classDiagram
    direction TB

    class DeploymentService {
        +deploy(token, user_id, project_id) DeploymentStatus
        +refresh_status(token, user_id, project_id) DeploymentStatus
        +get_deployment(token, user_id, project_id) DeploymentStatus | None
        +render_configured(token, user_id) bool
    }
    class RenderClient {
        <<HTTP puro, sin negocio>>
        +owners() list
        +find_services(owner_id, name, type) list
        +create_service(payload) dict
        +get_service(id) dict
        +latest_deploy(id) dict | None
        +trigger_deploy(id)
    }
    class DeploymentError {
        <<typed>>
        +code: render_key_missing | render_auth_failed | ...
    }

    DeploymentService --> RenderClient : usa
    DeploymentService --> ApiKeysService : key render encriptada
    DeploymentService --> Supabase : projects.deployment (jsonb, RLS)
```

## Decisiones de diseño (respetarlas)

- **Sin tablas nuevas**: el estado vive en `projects.deployment` (jsonb) — mismo patrón
  que `github_repo_name`/`github_branch` (migración `20260831_add_project_deployment.sql`).
  RLS ya protege la fila del proyecto.
- **API de Render (verificada contra el OpenAPI oficial)**: NO permite crear Blueprints.
  Se crean los servicios directamente con `POST /v1/services` (requiere `type`, `name`,
  `ownerId`; opcionales `repo`, `branch`, `rootDir`, `autoDeploy`, `envVars`,
  `serviceDetails`):
  - `web_service` (runtime `docker`, `plan: free`, `healthCheckPath /health`, `disk` en
    `/data` para SQLite, `envSpecificDetails.dockerfilePath ./Dockerfile`).
  - `static_site` (rootDir `src/frontend`, `buildCommand bun install && bun run build`,
    `publishPath dist`, env `VITE_API_URL`).
  El `render.yaml` del repo (escrito por `codegen/templates.py`) queda como camino manual
  equivalente desde el dashboard (New → Blueprint auto-detecta el archivo).
- **Idempotencia**: `_find_or_create` reutiliza servicios existentes por nombre
  (`GET /v1/services?ownerId=&name=`): repetir `deploy` nunca duplica servicios.
- **Auto-despliegue posterior**: los servicios se crean con `autoDeploy: "yes"` → Render
  despliega solo en cada push. KOSMO solo hace poll (`GET /v1/services/{id}/deploys`).
- **Estados agregados** (`schemas.py::aggregate_status`): los estados de deploy de Render
  (`created/queued/build_in_progress/update_in_progress/pre_deploy_in_progress/live/
  build_failed/update_failed/pre_deploy_failed/canceled/deactivated`) se agregan a
  `created | deploying | live | failed | suspended`.
- **Errores tipados** (códigos estables para el frontend): `render_key_missing`,
  `render_auth_failed`, `render_github_not_connected`, `render_no_commits`,
  `render_name_conflict`, `render_rate_limited`, `render_workspace_missing`,
  `github_repo_missing`, `render_network_error`, `render_api_error`. El mapeo de
  mensajes de error de Render a códigos vive en `render_client._map_error`.
- **Nombres/URLs deterministas**: `{slug}-api` / `{slug}-web` → URLs predecibles
  `https://{slug}-api.onrender.com` / `https://{slug}-web.onrender.com` (el slug sale del
  repo con `slugify`). Así `BACKEND_CORS_ORIGINS` y `VITE_API_URL` se calculan, no se
  adivinan.
- **Agnóstico al stack**: este módulo no conoce el stack del código generado; el
  `render.yaml`/`Dockerfile`/reglas los aporta `codegen/templates.py` (STACK_REGISTRY).
- **Best-effort en el pipeline de codegen**: `CodegenService._auto_deploy` corre tras el
  push si `CODEGEN_AUTO_DEPLOY=true` y hay key Render. Emite eventos `deploy` (NO
  terminales): el resultado de la generación nunca cambia por un deploy fallido.
- **Poll del frontend**: `useDeployment` (react-query) consulta
  `GET /projects/{id}/deployment` cada 10 s mientras `deploying/created` y se detiene en
  estados terminales. `POST /projects/{id}/deploy` dispara el despliegue (botón).

## Endpoints

- `POST /projects/{project_id}/deploy` — crea/reutiliza servicios en Render; devuelve
  el estado. Errores tipados como JSON `{detail: {code, message}}`.
- `GET  /projects/{project_id}/deployment` — estado persistido + poll fresco de los
  deploys en Render (actualiza `projects.deployment`).

## Reglas

- La API key de Render jamás sale del backend: viaja solo en el header `Authorization`
  del `RenderClient` y se guarda encriptada (Fernet) en `api_keys`.
- **Dependencia de esquema**: `projects.deployment` lo crea la migración
  `20260831_add_project_deployment.sql` (aplicar con `python scripts/apply_migrations.py`).
  Si el endpoint responde `deployment_storage_error` (500) es que la migración está
  pendiente — el error tipado lo deja claro en vez de un 500 opaco.
- No agregues polling infinito en el backend: el estado lo refresca el frontend (o el
  pipeline una sola vez tras el push). Las llamadas de Render son por demanda.
- `refresh_status` NO escribe en BD cuando nada cambió (el poll del front es cada 10 s).
- Antes de tocar `render_client.py`, revisa el OpenAPI oficial
  (`https://api-docs.render.com/openapi/render-public-api-1.json`); los payloads fueron
  verificados contra esa especificación (nov 2026).
- Los servicios de Render son propiedad del usuario (ownerId de su API key): nunca
  crees recursos sin acción explícita del usuario salvo que `CODEGEN_AUTO_DEPLOY=true`.
