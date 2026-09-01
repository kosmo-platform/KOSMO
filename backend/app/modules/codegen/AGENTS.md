# `modules/codegen` — generación de código (Fase 8 KOSMO)

Este módulo orquesta **opencode** (motor de agente) dentro de **workspaces locales por proyecto**
y ejecuta el pipeline completo de generación de código a partir de los artefactos SDD (fases 1-7).

## Arquitectura (dos ejes ortogonales)

```mermaid
classDiagram
    direction TB

    class CodegenEngine {
        <<Protocol — QUIÉN genera>>
        +prepare(workspace, task)
        +run(task) AsyncIterator~CodegenEvent~
        +collect(workspace) CodegenArtifacts
        +terminate(process)
    }
    class OpenCodeEngine {
        +opencode run --format json --dir ws --auto
        +parsea NDJSON → CodegenEvent
    }
    class DeepAgentsEngine {
        <<firma futura>>
    }

    class CodegenStrategy {
        <<ABC — DÓNDE corre>>
        +provision(task) RuntimeHandle
        +execute(handle, engine, task) AsyncIterator
        +collect(handle) CodegenArtifacts
        +cleanup(handle, retain_files=True)
    }
    class LocalStrategy {
        +subprocess en el servidor
        +kill con psutil (multiplataforma)
        +rmtree si retain_files=False
    }
    class DockerStrategy {
        <<firma futura: contenedor efímero>>
    }
    class CloudSandboxStrategy {
        <<firma futura: sandbox remoto>>
    }

    class CodegenService {
        +build_task(current_user, project_id, payload)
        +preflight(task)
        +register(task)
        +start(task)  lanza _pipeline en background
        +_pipeline(task)  flujo completo inmune a desconexiones
        +_auto_deploy(task)  best-effort tras push (Render)
        +attach(user_id, run_id, after) AsyncIterator~CodegenEvent~
        +get_run_status(user_id, run_id)
        +list_runs(user_id, project_id=None)
        +cancel(run_id)
        +reap_orphans()
        +_persist_code_doc()
    }
    class TemplateWriter {
        +level_config(level)  Simple Factory
        +write_workspace(ws, task, docs)
        +build_prompt(task)
    }

    CodegenEngine <|.. OpenCodeEngine
    CodegenEngine <|.. DeepAgentsEngine
    CodegenStrategy <|-- LocalStrategy
    CodegenStrategy <|-- DockerStrategy
    CodegenStrategy <|-- CloudSandboxStrategy
    CodegenService --> CodegenStrategy : delega
    CodegenStrategy --> CodegenEngine : compone
    CodegenService --> TemplateWriter
    CodegenService --> GitHubService : push_generated_code / clone_workspace
```

- **`CodegenStrategy`** = ciclo de vida del entorno (crear → ejecutar → recolectar → limpiar).
  `execute(handle, engine, task)` es el único punto que toca al motor: para pasar a Docker/cloud
  solo se implementa la estrategia; el engine viaja dentro del entorno (mismo `OpenCodeEngine`
  dentro del contenedor).
- **`CodegenEngine`** = semántica de generación. opencode es un Adapter; `DeepAgentsEngine` sería
  otra implementación del mismo Protocol.

## Flujo de un run (CodegenService.start → _pipeline en background)

```mermaid
sequenceDiagram
    autonumber
    participant R as Router (SSE)
    participant S as CodegenService
    participant E as OpenCodeEngine (subprocess)
    participant G as GitHubService
    participant DB as Supabase

    R->>S: build_task (keys + slot code + artefactos + specs implementadas)
    R->>S: start() → register en _runs + create_task(_pipeline)
    Note over S: el pipeline NUNCA se cancela por desconexión del cliente
    S->>S: preflight: lock → opencode_not_found → llm_key_missing
    S->>S: → agent_code_not_configured → github_* (si delete/sync)
    S->>E: provision + prepare (AGENTS.md, opencode.json, specs/, README)
    alt repo vinculado y workspace sin .git
        S->>G: prepare_workspace_repo (git clone --depth 1 o init+remote)
    end
    S->>E: execute → NDJSON → CodegenEvent (publicados vía _publish)
    S->>S: collect → commit_and_push_workspace (git add -A + commit + push)
    S->>DB: upsert doc_key="code" (JSON status + duration_minutes)
    S->>E: cleanup(retain_files = NOT (delete y push OK))
    Note over R,S: el streaming (POST inicial y reconexiones) lee de attach():
    Note over R,S: replay del event_log + vivo por colas de suscriptores
```

## Decisiones de diseño (respetarlas)

- **Defaults del sistema (settings/.env, NO del front)**: `CODEGEN_RETENTION="keep"`,
  `CODEGEN_SYNC_GITHUB=true` (commit+push obligatorio: el preflight exige PAT y repo y bloquea
  sin ellos), `CODEGEN_LEVEL="full"`, `CODEGEN_COMMIT_MESSAGE_TEMPLATE` (placeholders
  `{spec_name}`, `{spec_id}`). `CodegenRequest` trae esos campos opcionales: si el cliente no
  los envía, valen los settings. El endpoint público `GET /codegen/settings` expone la política
  (retention/sync_github/level) para que el front decida UX (banner de GitHub); la autoridad
  real SIEMPRE es el preflight.
- **Push fallido**: si clone/commit/push falla (`HTTPException`), el run termina con evento
  `github_push_failed` y doc durable `status="push_failed", generated=true` — el código generado
  SIEMPRE se conserva (nunca se borra el workspace sin push exitoso).
- **Commit**: mensaje desde `CODEGEN_COMMIT_MESSAGE_TEMPLATE` (backend, git nativo, identidad KOSMO).
- **Stack objetivo** (`CODEGEN_STACK`, default `fastapi-react`): clave del `STACK_REGISTRY` de
  `templates.py`. Cada entrada aporta la plantilla de `render.yaml` + `Dockerfile` + reglas de
  deploy-readiness del prompt (DATABASE_URL, CORS por env, VITE_API_URL, /health, dist/). Añadir
  un stack = añadir una entrada al registro; el módulo `deployments` es agnóstico al stack.
- **Deploy-ready por diseño**: `write_workspace` escribe `render.yaml` (servicios deterministas
  `{slug}-api`/`{slug}-web` + disco `/data` para SQLite) y `Dockerfile` (raíz, python slim +
  `pip install ./backend` + uvicorn en `$PORT`). El agente tiene regla explícita de NO
  modificarlos. La regla de `DATABASE_URL` (sqlite local por defecto, postgres si la env existe)
  deja preparada la migración futura a Postgres.
- **Auto-deploy (Render)**: con `CODEGEN_AUTO_DEPLOY=true` y API key de Render del usuario, tras
  el push el pipeline ejecuta `_auto_deploy` (best-effort, en executor). Emite eventos `deploy`
  (NUNCA `error`): el resultado de la generación no cambia por un deploy fallido. El primer
  despliegue lo dispara el usuario con el botón (crea recursos en su cuenta Render); los pushes
  siguientes auto-despliegan por `autoDeploy` de Render.
- Niveles: `static-pure` (bash off), `static-lint` (allowlist de linters), `full` (default).
- **Workspace POR PROYECTO** (`{GENERATED_CODE_ROOT}/{user_id}/{project_id}/`): un único `src/`
  compartido; `specs/` se regenera desde la BD en cada run. `opencode.json` NO se pushea.
- **Un commit por spec** (`feat({spec_name}): ... — spec {spec_id}`) hecho por el **backend** con **git nativo**
  (`commit_and_push_workspace`: `git add -A` — detecta borrados/renombres automáticamente — + commit con
  identidad KOSMO + push). El agente jamás toca git ni el PAT. `push_files` (Git Data API) queda SOLO para el
  push manual de specs del `GitPanelModal` (fuente navegador).
- **Retención**: `delete` solo borra el workspace tras push exitoso (nunca perder código); el siguiente run
  restaura el workspace completo con `prepare_workspace_repo` (`git clone --depth 1`, o `init`+`remote` si hay
  archivos sin repo). El token viaja por env `GIT_CONFIG_COUNT/KEY_0/VALUE_0` — **nunca en argv ni URL**.
- **Concurrencia**: cola + `asyncio.Semaphore(settings.codegen_max_concurrent)` + **lock por
  proyecto** (in-memory → PoC con 1 worker uvicorn; a Redis al escalar).
- **Spawn multiplataforma (sin dependencia del loop)**: `OpenCodeEngine.run` es **síncrono**
  (`subprocess.Popen` + `readline`, con drenado de stderr en hilo aparte); `LocalStrategy.execute`
  lo corre en un hilo del executor y cruza los eventos con `asyncio.Queue` +
  `call_soon_threadsafe` (mismo patrón que `agents/router.py`). Funciona con y sin `--reload`,
  en Windows/Linux/mac. El event loop de FastAPI nunca se bloquea.
- **Aislamiento por usuario**: 1 subprocess por run con `cwd` = workspace del usuario y `env` con
  SOLO sus keys LLM (`task.env_extra`); kill con psutil apunta al árbol exacto de ese proceso.
- **Desconexión del cliente**: el pipeline corre en un `asyncio.create_task` (`start()`); el POST
  inicial y las reconexiones solo leen de `attach()` (replay + colas de suscriptores). Cerrar el
  SSE NUNCA cancela la generación. Si el pipeline mismo se cancela (shutdown del backend),
  `LocalStrategy.execute` drena la cola y mata el proceso (`engine.terminate`) — sin huérfanos.
- **Reaper de huérfanos**: `CodegenService.reap_orphans()` corre al arrancar la app (`main.py`)
  y mata procesos vivos listados en `{GENERATED_CODE_ROOT}/{user}/{project}/.run.pid` (psutil).
- **Re-conexión estándar (re-attach)**: el broadcaster `CodegenService._publish` alimenta un
  `event_log` con `seq` monótono por run; `attach(user_id, run_id, after)` hace replay de
  `seq > after` y luego en vivo (subscriber queue). Tras `_finish`, el run queda consultable
  `FINISH_GRACE_SECONDS=600` (`GET /runs/{run_id}`, `GET /runs`) y con **resultado durable** en
  `doc_key="code"` (`status` incluye running/completed/cancelled/timeout/error/internal y
  `duration_minutes`). El frontend persiste `lastSeq` en localStorage y re-conecta con
  `GET /runs/{run_id}/stream?after=`; si el run expiró (404 HTTP), cae al documento durable.
- **Errores con contexto**: el `except` genérico de `CodegenService.start_run` captura
  `traceback.format_exc()` → log completo en consola del backend + campo `detail` en el evento
  `error` (nunca más un "NotImplementedError:" sin pista).
- **Anti-cuelgues**: `question: deny`, `doom_loop: deny` (único hang real en headless), watchdog
  `settings.codegen_timeout_minutes` vía `asyncio.timeout`, kill de árbol con **psutil**
  (multiplataforma: Windows/Linux/mac).
- **Sin telemetría de tokens** para codegen (opencode corre en subprocess con keys BYOK del
  usuario: invisibles para LangChain). La etapa Code es externa al dashboard.
- **Sin porcentaje de progreso** (opencode no lo reporta): el frontend usa barra indeterminada.
- **Modelos/proveedores**: el slot `code` se resuelve con el catálogo único
  (`app/core/provider_catalog.py`: `default_model_for`, `models_for`, `LLM_PROVIDERS`). Modelo
  inválido para opencode → se omite `--model` (default del proveedor).
- **Verificación del código generado sin servidores** (`templates.py::verification_rules`): el prompt
  instruye al agente a validar con `compileall` + `python -c "from app.main import app"` + `ruff` + `pytest`
  (backend) y `tsc --noEmit` + `eslint` + `bun run build` (frontend). PROHIBIDO levantar uvicorn/vite dev.
  El workspace incluye `README.md` autogenerado con esos comandos.
- **Incrementalidad**: `build_task` calcula `implemented_spec_ids` (documentos `doc_key="code"` generados);
  `manifest.json` incluye el flag `implemented` y el prompt lista los módulos ya implementados (no modificarlos).
- **Estrategia seleccionable**: `settings.codegen_strategy` (`local` | `docker` | `cloud`) → `strategy_for()`.
- **Multiplataforma**: psutil (kill), `pathlib` (rutas), subprocess con decode `utf-8/errors=replace`.
- Binario: `settings.opencode_binary` (PATH o ruta absoluta; `resolve_binary()`); ausente →
  error `opencode_not_found` en preflight.

## Contrato de eventos (`events.py`)

Todos los eventos llevan `seq` (monótono por run), excepto el frame inicial `event: run {run_id}`
(sin seq: el frontend solo captura el run_id). El stream inicial es `event: run` seguido de `status{phase: queued|preparing|cloning|running|verifying|pushing|cleaning}` ·
`text` · `tool_call{tool,args,output}` · `file_written{path}` (derivado de write/edit/apply_patch) ·
`done{status, files_count, commit_sha?, repo_url?, duration_minutes, deployment?}` · `error{code, message}` con códigos:
`timeout|agent_error|internal|opencode_not_found|llm_key_missing|agent_code_not_configured|github_not_linked|github_repo_missing|github_push_failed|cancelled|run_not_found`.

Evento informativo adicional (NO terminal): `deploy{status: deploying|live|failed, url?, error?, error_code?}`
— emitido por `_auto_deploy`. El frontend lo muestra como chip de estado sin cambiar el resultado del run.

`duration_minutes` (minutos con 2 decimales) lo calcula el backend con `time.monotonic()` entre el
inicio y el fin del pipeline (incluye opencode, collect, push y persistencia); viaja en `done`,
en `GET /runs/{id}` y en el JSON durable de `doc_key="code"`.

No existe evento `diagnostic` en opencode v1: los linters llegan como `tool_call` bash.
Formato NDJSON REAL verificado con probe (v1.18.25, `run --format json`): `step_start`,
`tool_use` (part.type="tool" con state.input/output; write usa `input.filePath` camelCase),
`text` (part.type="text"), `step_finish`. El parser conserva mapeos defensivos
(`message.part.*`, `session.*`) por si cambia la superficie.

## Endpoints SSE

- `GET /codegen/settings` — política pública del sistema (retention/sync_github/level/stack/auto_deploy), sin token.
- `POST /codegen/projects/{id}/generate/stream` — registra el run (`start()`, pipeline en
  background) y emite `event: run` primero; el resto del feed es un `attach(after=0)`.
- `GET /codegen/runs/{run_id}/stream?after=<seq>` — re-attach: replay `seq > after` + vivo.
  Si el run no existe → **404 HTTP** (JSON), no frame SSE: el frontend así distingue
  "run expirado" y cae al documento durable.
- `GET /codegen/runs/{run_id}` / `GET /codegen/runs?project_id=` — estado (gracia 10 min post-fin).
- `POST /codegen/projects/{id}/cancel` — cancelación por `run_id` (ownership check).

## Estructura de archivos

- `router.py` — SSE `POST /codegen/projects/{id}/generate/stream` (frame `run` + feed vía attach), `GET /runs/{id}/stream` (re-attach con 404 HTTP), `GET /runs/{id}`, `GET /runs`, `POST .../cancel`, `GET /settings` (política pública; sin lógica de negocio).
- `schemas.py` — `CodegenRequest` (campos opcionales → se resuelven contra settings), `CodegenTask` (con `implemented_spec_ids`), `RuntimeHandle`, `CodegenArtifacts`.
- `service.py` — `CodegenService` (Façade): preflight, resolución de credenciales/slot, `start()`/
  `_pipeline()` en background, broadcast/replay (`_publish`/`attach`), `reap_orphans()`, pipeline GitHub git-native, `doc_key="code"`.
- `engine.py` — `CodegenEngine` (Protocol síncrono: prepare/run/collect/terminate) + `OpenCodeEngine`
  (`Popen`+`readline`, drenado de stderr; parser inyectable) + `DeepAgentsEngine` (firma) + `kill_process_tree`/`resolve_binary`.
- `parsers.py` — `EngineEventParser` (Protocol) + `OpenCodeEventParser`: adaptador NDJSON→CodegenEvent.
  **Regla: los engines hablan CodegenEvent; el formato de transporte de cada motor se traduce en su
  parser propio. Un motor futuro solo implementa su parser — service/router/frontend no se tocan.**
- `strategies.py` — `CodegenStrategy` + `LocalStrategy` (v1, executor+queue) + firmas Docker/Cloud + `strategy_for()`.
- `events.py` — `CodegenEvent` (contrato canónico), constructores, `to_sse`. NO conoce a opencode.
- `templates.py` — TemplateWriter + Simple Factories `level_config(level)` y `STACK_REGISTRY`/`stack_config(stack)`
  (render.yaml + Dockerfile + reglas de deploy-readiness por stack) + `verification_rules` + `project_readme` +
  `build_prompt` (acota la spec actual y lista las implementadas) + `.gitignore` ampliado.
- `cli.py` — pruebas de consola (dev, admin client, sin uvicorn/React).

## Reglas

- El prompt de cada run acota el módulo: "solo archivos de `specs/{spec_id}/design_files.md`
  dentro de `src/`; consumir interfaces de specs upstream (`design.json`), no reimplementar".
- No expongas claves: van solo al env del subprocess (`CodegenTask.env_extra`) y al `GIT_CONFIG_*` del push,
  nunca a logs/SSE/BD ni argv.
- El push usa `git add -A` sobre el workspace: el `.gitignore` (generado) excluye `node_modules/`, `.venv/`,
  `__pycache__/`, `*.pyc`, `.env`, `opencode.json`, `.run.pid`, caches (`pytest/ruff/mypy`), `dist/`,
  `build/` y `*.db`/`*.sqlite*`. No hay walk manual de archivos.
- Al añadir una estrategia nueva: implementar las 4 firmas del ABC (no tocar router/frontend) y
  registrarla en `strategy_for()`.
- Cambios de contrato de eventos → actualizar `frontend/src/lib/api/api.ts::streamCodegenEvents/attachCodegenStream` y `use-codegen.ts`.
