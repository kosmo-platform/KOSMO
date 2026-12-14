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
    class RemoteSandboxEngine {
        <<firma futura>>
    }

    class CodegenStrategy {
        <<ABC — DÓNDE corre>>
        +provision(task) RuntimeHandle
        +execute(handle, engine, task, prompt_override) AsyncIterator
        +collect(handle) CodegenArtifacts
        +cleanup(handle, retain_files=True)
    }
    class LocalStrategy {
        +subprocess en el servidor
        +kill con psutil (multiplataforma)
        +rmtree si retain_files=False
    }
    class ContainerStrategy {
        +contenedor persistente por run (sleep + exec_create)
        +bind mount /workspace + red PostgresSandbox
        +streaming logs NDJSON + --session en remediación
        +DooD support
    }
    class DockerStrategy {
        <<alias de ContainerStrategy>>
    }
    class CloudSandboxStrategy {
        <<firma futura: sandbox remoto>>
    }

    class CodegenService {
        +prepare_generation_task(current_user, project_id, payload)
        +register_generation_task(task)
        +start_generation(task)  lanza _run_generation_pipeline en background
        +subscribe_generation_events(user_id, run_id, after) AsyncIterator~CodegenEvent~
        +get_generation_status(user_id, run_id)
        +list_active_generations(user_id, project_id=None)
        +cancel_generation(run_id)
        +cleanup_orphaned_generation_processes()
        +find_persisted_spec_id_for_generation()
        +reset_project_code()
    }
    class PostgresSandbox {
        +kosmo_verify (Alembic + E2E)
        +kosmo_dev (pruebas OpenCode)
        +reset_verify_database()
    }
    class SandboxVerifier {
        +contenedor aislado persistente (exec_run)
        +alembic + pytest + tsc + eslint + build + E2E
    }
    class static_gates {
        <<CLI .kosmo/check.py>>
        +run_stage(schemas|backend|frontend|smoke|all)
    }

    CodegenEngine <|.. OpenCodeEngine
    CodegenEngine <|.. RemoteSandboxEngine
    CodegenStrategy <|-- LocalStrategy
    CodegenStrategy <|-- ContainerStrategy
    CodegenStrategy <|-- DockerStrategy
    CodegenStrategy <|-- CloudSandboxStrategy
    CodegenService --> CodegenStrategy : delega
    CodegenStrategy --> CodegenEngine : compone
    CodegenService --> PostgresSandbox : comparte kosmo_dev / kosmo_verify
    CodegenService --> SandboxVerifier : verificación final
    CodegenService --> static_gates : verificaciones estáticas + scripts smoke
    CodegenService --> GitHubService : commit_and_push_workspace / prepare_workspace_repo
```

- **`CodegenStrategy`** = ciclo de vida del entorno (crear → ejecutar → recolectar → limpiar).
  `execute(handle, engine, task)` es el único punto que toca al motor: para pasar a Docker/cloud
  solo se implementa la estrategia; el engine viaja dentro del entorno (mismo `OpenCodeEngine`
  dentro del contenedor).
- **`CodegenEngine`** = semántica de generación. opencode es un Adapter; `RemoteSandboxEngine` sería
  otra implementación del mismo Protocol.

## Flujo de un run (CodegenService.start_generation → _run_generation_pipeline en background)

```mermaid
sequenceDiagram
    autonumber
    participant R as Router (SSE)
    participant S as CodegenService
    participant E as OpenCodeEngine (subprocess)
    participant G as GitHubService
    participant DB as PostgreSQL (SQLAlchemy ORM)

    R->>S: prepare_generation_task (keys + slot code + artefactos + specs implementadas)
    Note over S: Planificación técnica JIT: technical_planning.ensure_technical_requirements + technical_planning.ensure_headless_tasks + project_context
    R->>S: start_generation() → register_generation_task en _active_generation_tasks + _check_concurrency_and_lock_guards → create_task(_run_generation_pipeline)
    Note over S: el pipeline NUNCA se cancela por desconexión del cliente
    S->>S: _validate_generation_prerequisites: binary → llm_key_missing → agent_code → github_*
    S->>E: provision (workspace)
    alt repo vinculado y requires_github
        S->>G: prepare_workspace_repo (git clone --depth 1 o init+remote)
    end
    opt ContainerStrategy y level=="full"
        S->>DB: PostgresSandbox.start() (kosmo_verify + kosmo_dev) → adjunta red y KOSMO_POSTGRES_DEV_URL
    end
    S->>E: execute (1 contenedor persistente) → OpenCode + .kosmo/check.py (schemas|backend|frontend|smoke|all)
    S->>S: write_deploy_files + write_base_scaffold
    loop Hasta CODEGEN_MAX_REMEDIATION_ATTEMPTS=2 (+1 pasada final)
        S->>S: verification_orchestrator.run_verification_and_collect_issues (reset kosmo_verify + SandboxVerifier + E2E)
        opt Fallo y attempt < max_remediation_attempts
            S->>E: execute(..., prompt_override) en MISMO contenedor (--session) + resellar deploy/scaffold
        end
    end
    Note over S: Política no-bloqueante: fallos restantes tras última pasada → delivery_warnings
    S->>S: write_manifest(implemented | spec_id) + collect()
    opt requires_github
        S->>G: commit_and_push_workspace (git add -A + commit + push)
    end
    S->>DB: upsert Document doc_key="code" (JSON status + duration_minutes + warnings)
    S->>E: cleanup(retain_files) y luego cierra PostgresSandbox compartido
    Note over R,S: el streaming (POST inicial y reconexiones) lee de subscribe_generation_events():
    Note over R,S: replay del event_log + vivo por colas de suscriptores
```

## Decisiones de diseño (respetarlas)

- **Integridad durante el run** (`lock.py`): ver estructura de archivos. El pipeline rechaza con
  eventos SSE tipados antes de adquirir locks: `project_busy` (otro run activo en el proyecto) y
  `spec_out_of_order` (generar specs en orden por `position`). Los módulos `projects`, `agents` y
  `quality_gates` congelan las escrituras correspondientes mientras `get_active_generation(project_id)` no
  sea None — y además aplican `assert_phase_order` (orden spec-por-spec, flag
  `CODEGEN_STRICT_SPEC_ORDER`). Las escrituras de `doc_key=code` del propio pipeline NO pasan por
  esos guards (persiste directo vía SQLAlchemy ORM) — un run nunca se bloquea a sí mismo.

- **Política de tests**: cobertura por cada `acceptance_criteria` y error o rama crítica declarada en `technical_requirements.py` (`tasks_prompts.py`), más al menos un test frontend Vitest (`test_ui_req_XX_...`) cuando existen `ui_obligations`. Se evita duplicar happy paths equivalentes, verbos CRUD triviales, `405`/framework o autenticación repetida por endpoint.
- **Tests técnicos ejecutables**: los `required_tests` del contrato técnico deben existir como funciones
  `test_...` en el workspace generado y contener assertions reales; el verificador falla si falta alguno
  o si el test es vacío/tautológico. Si el contrato no produce nombres de test válidos, se regenera o se
  usa el fallback; no se inventan resultados.
- **Trazabilidad cerrada**: `traceability.py` construye la matriz requisito → tarea → test → archivos y
  se persiste en el contrato oculto (`.kosmo/specs/<id>/traceability.json`). En verificación es fatal
  que un requisito no tenga tarea/test, que una tarea apunte a archivos inexistentes o que un test
  requerido no exista. La matriz se recalcula tras generar código.
- **Tests frontend**: si hay archivos `.test.*`/`.spec.*`, el pipeline ejecuta `bun run test` (o
  `bun test`) y un fallo es fatal. Los tests backend de pytest y los linters/typecheck también son
  gates fatales.
- **Hashes incrementales**: el contrato técnico oculto guarda `requirements_hash`, `tasks_hash` y
  `technical_hash` (este último excluye el estado mutable). Si los requisitos cambian aunque conserven
  los mismos IDs, se invalida el contrato y el plan de tareas.
- **E2E adaptativo**: cada workspace recibe `.kosmo/e2e/runner.mjs` y, si el contrato incluye `ui`,
  `.kosmo/e2e/manifest.json`. Si el contrato de calidad exige E2E real, `write_workspace` genera
  `.kosmo/e2e/run-real.sh` (migraciones + backend + Playwright) y el runner consume la API real;
  no se usan mocks de la API propia. Cada flujo mutador debe producir un POST/PATCH/PUT/DELETE
  real; los de solo consulta declaran `read_only: true`. El paso `api` es únicamente para
  precondiciones/seed y no cuenta como la operación probada. Sin esa marca, se conserva el smoke
  E2E con mocks para proyectos existentes.
- **Contrato de calidad**: el contrato técnico incluye `quality` (UI, API, BD, auth, auditoría,
  TypeScript estricto, tests de componentes, integración y E2E). Los gates de verificación lo leen
  para exigir únicamente las capacidades aplicables a cada spec.
- **Contrato técnico oculto**: `technical_requirements.py` genera un JSON interno por spec con
  contratos API, criterios de aceptación, `ui_obligations`, invariantes, seguridad, errores y tests
  obligatorios (`technical_planning.py`). Cuando la spec supera 4 requisitos (`split_requirement_sections`),
  `generate_chunked_technical_contract` sintetiza primero la cabecera global (`module`, `quality`, `ui`,
  `cross_cutting`) y luego lotes paralelos de 4 `REQ-XX` (`max_workers` hasta 4, `validate_requirements_batch` + recuperación
  individual por requisito, ensamblados en Python mediante `merge_technical_contract_parts`), evitando
  truncamientos JSON en cualquier proveedor/modelo; para `<= 4` requisitos o `tasks.md`,
  `invoke_with_continuation` reanuda automáticamente si el modelo corta por `max_tokens`. Se persiste en
  el doc `technical_requirements`, nunca se expone en los endpoints de documentos ni en la UI, y se
  inyecta en el planificador de tareas y en el prompt de codegen (`prepare_generation_task(..., defer_planning=True)`
  difiere la síntesis y pre-clonado a `_run_generation_pipeline()` tras abrir el stream SSE para evitar timeouts de proxy).
  Además, cada workspace genera una copia legible en `specs/<spec_id>/technical_requirements.md` para
  revisión y respaldo en GitHub; la fuente de verdad sigue siendo el documento en PostgreSQL. Errores fatales de proveedor (`401` `invalid_api_key` / `402` `insufficient_balance`) en síntesis de `ContratoTecnico` o `Tareas` abortan de inmediato vía `raise_if_fatal_provider_error` (identificando el proveedor activo) sin persistir contratos degradados; ante fallos transitorios de formato JSON o validación del modelo primario, `candidate_planning_models` reintenta en cadena únicamente sobre modelos alternativos del **mismo proveedor configurado** (slots SDD `requirements`/`roadmap`/`overview`/`discovery`), sin usar API keys de otros proveedores detrás de escena, y `sanitize_e2e_ui_flows(..., autofix_emails=True)` sanea flujos E2E (reparando únicamente la cabecera global `ui`/`quality.e2e` en specs chunked `>4` requisitos). Si aun así se recurre al contrato de recuperación determinista (`build_recovery_contract`), este marca `fallback=True` (también en `merge_technical_contract_parts(..., is_recovery=True)`) y `is_recovery_contract` impide reutilizarlo como contrato válido en corridas posteriores.
- **Contexto incremental de proyecto**: `project_context.py` resume los contratos de specs ya
  implementadas (APIs, datos, seguridad solo si `has_auth` y UI, omitiendo líneas `- Tests:` upstream para mantener el prompt compacto) y prioriza `_code_summary(workspace, priority_slugs=...)` sobre los archivos reales del repositorio (resolviendo prefijos reales desde `src/backend/backend/main.py`, ordenando primero dependencias directas y módulos de auth/compartidos con hasta 28 rutas por módulo). Asimismo, `workspace_file_summary` (`contracts.py`) lista hasta 260 archivos priorizando núcleo backend/frontend (`main.py`, `models.py`, `routes.py`, `security.py`, `App.tsx`, `client.ts`) sobre tests. Ese resumen se inyecta en el prompt de
  codegen y en la planificación de tareas. No reemplaza el contrato completo de la spec actual y
  evita que OpenCode lea indiscriminadamente todos los contratos y archivos anteriores.
- **Contrato de arquitectura y tareas validadas**: `contracts.py` define una única ruta canónica
  (`src/backend/backend/{slug}/`, `src/frontend/src/views/{slug}/`, prefijo `/api/{slug}`).
  `tasks_contract.py` parsea el plan, exige cobertura de todos los `REQ-XX`, rechaza rutas de
  compatibilidad y verifica que los archivos declarados existan antes del push. El planificador recibe
  diseño, dependencias, árbol actual y este contrato; el código no debe crear wrappers paralelos.
- **Tareas Técnicas Ocultas (Headless Tasks JIT con Trazabilidad EARS)**:
  Para reconciliar el paradigma *Citizen Developer* (cero exposición de jerga técnica o UML en la interfaz)
  con el rigor formal de la ingeniería de software guiada por especificaciones (SDD), `prepare_generation_task()` / `_run_pending_planning_if_needed()` ejecuta
  `technical_planning.ensure_headless_tasks()`. Si `specs/{spec_id}/tasks.md` no existe en la BD, se sintetiza de forma automatizada
  utilizando el mismo proveedor, modelo (`temperature=0.0`) y credenciales configurados para codegen.
  El modelo (`get_tasks_creator_system()`) actúa como *Principal Software Architect*, traduciendo los requisitos EARS
  a 4 fases prescriptivas (Modelos, Endpoints/Routers, UI React y Tests) con mapeo estricto `[Satisface REQ-XX]`.
  En tiempo de codegen, `build_prompt()` inyecta `tasks.md` como Regla 0 (`PLAN DE TAREAS PRESCRIPTIVO Y SECUENCIAL`),
  y `tasks.json` como contrato estructurado, colapsando los grados de libertad de OpenCode y garantizando
  determinismo sin sobrecargar al usuario.

- **Defaults del sistema (settings/.env, NO del front)**: `CODEGEN_RETENTION="delete"`,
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
  `{slug}-api`/`{slug}-web`, PostgreSQL Free con `fromDatabase` para `DATABASE_URL`,
  `VITE_API_URL` con el prefijo `/api`, rewrite SPA `/* → /index.html` y `SECRET_KEY` con
  `generateValue: true`) y `Dockerfile` (python slim + `pip install ./backend`, migraciones
  Alembic al arrancar y uvicorn en `$PORT`, import `backend.main`). El agente tiene regla
  explícita de NO modificarlos. SQLite queda solo para pruebas locales aisladas; la verificación usa PostgreSQL efímero.
- **Verificación determinista, remediación y entrega no-bloqueante**: tras `collect()`, el
  pipeline reescribe `render.yaml`/`Dockerfile` (`write_deploy_files`) y `write_base_scaffold`, y
  ejecuta `verification_orchestrator.run_verification_and_collect_issues` dentro de **1 único `PostgresSandbox` dual**
  (`kosmo_verify` para Alembic/E2E — reseteada en cada pasada con `reset_verify_database()` — y
  `kosmo_dev` compartida con OpenCode vía `KOSMO_POSTGRES_DEV_URL`/`TEST_DATABASE_URL`) más
  **1 `SandboxVerifier` persistente** (`exec_run` por etapas con `fail_fast`, `cap_drop=ALL`,
  `no-new-privileges`, `pids_limit`, `read_only`):
  - Si tras la pasada inicial quedan tareas declaradas en `tasks.md` sin archivos en disco (`verification_orchestrator.missing_spec_tasks`), `_continue_incomplete_tasks_if_needed` reanuda automáticamente con micro-lotes acotados (`batch_size` inicial `3`, límite dinámico `max(6, min(len(pending_tasks) + 2, 20))` calculado al salir de Pasada 0 en `build_task_continuation_prompt(..., batch_size=...)`). Si el turno previo emitió un rechazo explícito por volumen (`_turn_had_model_refusal`: `"I'm sorry, but"`, `"too extensive"`, `"can't complete that"`), reinicia `task.session_id = None` (conservando el código ya escrito en disco para no contaminar el historial con rechazos previos), reduce el lote (`3 -> 2 -> 1`) y marca `(provider, model)` vía `PricingCatalogService.mark_code_limited(...)`; corta tras `stalled_turns >= 2` (o `3` al reducir tras rechazo). Si el modelo ya creó todas las tareas en Pasada 0 (`missing_spec_tasks == []`), retorna de inmediato sin consumir turnos.
  - Si hay fallos y `attempt < CODEGEN_MAX_REMEDIATION_ATTEMPTS` (default **`2`**), re-ejecuta
    OpenCode dentro del **mismo contenedor persistente** (`--session` — reiniciada si el intento previo superó 10M tokens, emitió rechazo vía `_turn_had_model_refusal` o terminó sin aplicar cambios en disco según huella SHA — + caches `/tmp` y `/kosmo-cache` intactos, conservando siempre el esfuerzo completo de razonamiento sin `--variant low`; `build_remediation_prompt` compacta listas >15 fallos priorizando hasta 12 errores estructurales/paridad + 3 tareas + 6 tests de trazabilidad)
    y vuelve a sellar `write_deploy_files` + `write_base_scaffold`. Antes del primer intento de remediación (`attempt == 0`), `workspace_git.create_git_checkpoint` guarda un snapshot git de `src/` en `refs/kosmo/wip-{spec_id}` (sin mover `HEAD`) para restaurar el código base con `workspace_git.restore_git_checkpoint` si una remediación es interrumpida por timeout o saldo insuficiente (`402`). Además, `workspace_backend_fingerprint` y `workspace_non_e2e_fingerprint` activan reverificación selectiva: si el backend ya pasó limpio y no cambió `src/backend`, la siguiente pasada corre con `skip_backend=True` (conservando la migración borrador verificada); si solo falló E2E y únicamente cambió `.kosmo/e2e/manifest.json`, corre con `only_e2e=True`. Los fallos puros de entorno
    (Docker/Playwright/DooD) reintentan la verificación 1 vez sin consumir intento de IA.
  - **Entrega controlada en `_run_generation_pipeline`:** al llegar a la pasada final (`is_final_pass`), `verification_orchestrator.hard_verification_blockers` bloquea la entrega (`status="verification_failed"` sin `git push`) y marca `PricingCatalogService.mark_code_limited` si persisten tareas incumplidas (`Tarea incumplida:`), o si restan fallos críticos de compilación/lint/arranque (`ruff backend`, `import app`, migraciones, `smoke backend`, `tsc frontend`, `eslint frontend`, `vite build`, contrato técnico inválido). Si el módulo compila y solo restan observaciones menores o tests no bloqueantes, se registran en `delivery_warnings` (`▲ Advertencia ...`) y se completa con `write_manifest` + `commit_and_push_workspace` + `status="completed"`.
    `verification_orchestrator.verify_artifact_contract` (usado por `publish_only=true`) mantiene el bloqueo con
    `CodegenError("deploy_check_failed")` si el contrato no pasa.
  - Toolchain: `ruff`, `import app`, `smoke backend` (`static_gates.backend_startup_health_and_cors_script`),
    migraciones PostgreSQL (`alembic upgrade head` en `kosmo_verify` y en `TEST_DATABASE_URL` si difiere, `revision --autogenerate`, `alembic check`, pasando `KOSMO_E2E_RESET_DB="0"` a E2E cuando el esquema ya migró en la misma pasada),
    `ruff backend (final)` (acotado a `migrations/versions`), `pytest` (`--junitxml=../../.kosmo/pytest-report.xml`, ejecutado contra `TEST_DATABASE_URL=kosmo_dev` en PostgreSQL real tras `reset_dev_database()`), `bun install --offline`
    (`prepare frontend`, omitido y auto-sellado en `.kosmo/.fe-deps.sha256` si ya existen `node_modules/.bin/tsc`, `vite` y `bun.lock`),
    `bunx tsc` (`tsc frontend`), `eslint`, `vitest`/`test frontend` (`--maxWorkers=2 --outputFile=../../.kosmo/vitest-report.json`), `bun run build`, `smoke frontend (playwright)` (omitido en `stage1_checks` cuando correrá `e2e frontend (real)`),
    `e2e frontend (real)` (`.kosmo/e2e/run-real.sh` con `ALLOW_DEV_SESSION=1`, `playwright-core` + `chromium-headless-shell`, soporte de `expect_text` sin selector sobre `body`, `expect_url`/`expect_path`, `expect_not_text` y `.first()` en `pickLocator`), verificación de ejecución real de `required_tests`
    (`verify_executed_tests`) y 1 pasada de auditoría independiente de cobertura de requisitos EARS
    (`requirements_audit.audit_requirements_coverage`, stage `AuditoriaRequisitos`) ejecutada **en paralelo** con las ramas backend/frontend de `SandboxVerifier` inmediatamente después de `prefix_checks` (usando `ThreadPoolExecutor` de hasta 4 workers; si fallan los checks base de backend/infra la tarea se cancela con `audit_task.cancel()` y sus hallazgos se descartan), con lotes dinámicos por `context_window` real
    (`PricingCatalogService`/`ProviderModel`), índice global de símbolos, partición AST sin corte `[:9000]`
    y halving automático ante `context_length`/`413`/`TPM`, reiniciando `--session` si `input_tokens + cached_input_tokens + cache_creation_tokens > 10M`. Timeout por check de 10 min; pasos Playwright acotados a `5s`/`8s` con polling reactivo en `expect_text` y drenado de red en vuelo al cerrar.
    Además, `static_gates.py` valida selectores `data-testid` y `[name=...]` del manifiesto también en
    `--stage frontend`, consistencia de navegación transversal (`_frontend_navigation_issues`: enlaces estáticos en `Layout`/`Sidebar`/`Navbar`/`App.tsx` contra `<Route path=...>`), rutas hermanas sin `Depends(...)` de auth/rol, compuertas de entorno en `/auth/dev-session` y `_frontend_dev_session_issues` (bloquea el fallback automático del frontend a `/auth/dev-session` ante `401`/`403` si existe login real),
    CORS sin regex wildcard `*.onrender.com` (y `backend_startup_health_and_cors_script` validando `BACKEND_CORS_ORIGINS` / `localhost:5173`),
    coherencia genérica de longitudes `String(N)` vs Pydantic (incluyendo prefijos regex y `Field(pattern=CONST)`), índices únicos con
    columnas nullable (`postgresql_nulls_not_distinct=True`), transiciones de estado (`is_active`), protección de registros
    del sistema en procesos batch/sync, `get_or_create` bajo `GET` con `IntegrityError`, `delete_cookie` con `samesite`/`secure`,
    `conftest.py` leyendo `TEST_DATABASE_URL`, UUIDs tipados en `db.get` cuando hay `as_uuid=True`, higiene frontend genérica y en carpetas compartidas (`_frontend_shared_hygiene_issues` en `api/`, `auth/`, `context/`, `hooks/`, `lib/`, `utils/`, `components/`, `layouts/`: sin datos dummy, `.catch(() => ...)`, skip de cookies
    `HttpOnly` ni fuga de token en `catch`) y tests negativos;
    y `alembic_templates.py`/`templates.py`/`github/service.py` limpian migraciones con `ruff check --fix` (`per-file-ignores` en `pyproject.toml`, sin `# ruff: noqa: F401`), añaden proxy `/api` en `vite.config.ts` y regla rewrite `/api/*` antes de `/* -> /index.html` en `render.yaml`, `ENVIRONMENT=production` en `render.yaml`,
    `BACKEND_CORS_ORIGIN_REGEX` opcional sin wildcard en `main.py`, `tsconfig.json` sin `baseUrl`, `TEST_DATABASE_URL`
    en `ci.yml`, reintentos solo en `GET`/`HEAD` (`credentials: 'include'`) en `client.ts` y limpieza de `*.egg-info/` en git.
- **Reutilización**: el prompt instruye reutilizar `src/` si ya contiene una implementación previa
  de la misma spec; corrige lo que falte/falle, no reescribe desde cero.
- **Despliegue Blueprint (sin API de Render)**: tras el push, el usuario despliega con el
  enlace 1-Click de Render (wizard una vez por repo); el estado lo gestiona
  `app/modules/deployments` (ver su AGENTS.md). El pipeline de codegen NO hace llamadas a
  Render (la API exige tarjeta: 402) y no emite eventos de despliegue.
- Niveles: `static-pure` (bash off), `static-lint` (allowlist de linters), `full` (default).
- **Skills integradas y vendored** (`skills/`, ver `skills/NOTICE.md`): `frontend-design`
  (anthropics/skills), `test-driven-development`, `verification-before-completion` y
  `systematic-debugging` (obra/superpowers), más las skills propias **`backend-security`** y
  **`kosmo-self-review`** (protocolo por micro-ciclos `schemas -> backend -> frontend -> all`
  usando `.kosmo/check.py`, sin `--stage smoke` ni lectura de `.kosmo/`). `write_workspace` las copia a `{workspace}/.opencode/skills/` en
  cada run; `level_config` permite el tool `skill` sin prompt (`{"*": "allow"}`).
- **Workspace POR PROYECTO** (`{GENERATED_CODE_ROOT}/{user_id}/{project_id}/`): un único `src/`
  compartido; `specs/` se regenera desde la BD en cada run. `opencode.json` NO se pushea.
- **Un commit por spec** (`feat({spec_name}): ... — spec {spec_id}`) hecho por el **backend** con **git nativo**
  (`commit_and_push_workspace`: `git add -A` — detecta borrados/renombres automáticamente — + commit con
  identidad KOSMO + push). El agente jamás toca git ni el PAT. `push_files` (Git Data API) queda SOLO para el
  push manual de specs del `GitPanelModal` (fuente navegador).
- **Gates por etapas**: contrato/estructura y checks rápidos primero; si fallan, no se
  ejecutan migraciones, pytest, build ni E2E. El E2E real se ejecuta aparte, solo
  cuando el resto del candidato está limpio. Los fallos de entorno (Docker, Bun,
  Playwright o rutas DooD) no consumen intentos de corrección del agente.
- **Portabilidad**: el código generado y sus tests deben funcionar en Linux, Windows
  y macOS. Los scripts de `package.json` no deben usar prefijos POSIX como
  `NODE_ENV=...`; los tests no deben usar `/tmp` fijo. El backend DooD recibe
  `CODEGEN_HOST_WORKSPACE_ROOT` desde Compose y acepta rutas Windows normalizadas.
- **Retención**: `delete` solo borra el workspace tras push exitoso (nunca perder código); el siguiente run
  restaura el workspace completo con `prepare_workspace_repo` (`git clone --depth 1`, o `init`+`remote` si hay
  archivos sin repo). Además, tras el run se eliminan `.venv`, `node_modules`, `dist` y caches de
  herramientas aunque se conserve el código fuente: son efímeros y se recrean desde GitHub. El token viaja por env `GIT_CONFIG_COUNT/KEY_0/VALUE_0` — **nunca en argv ni URL**.
- **Entorno Python del workspace**: la verificación usa siempre el `.venv` del proyecto. Si `uv`
  omitió el enlace `.venv/bin/python`, el verificador lo repara con `uv venv --allow-existing`
  antes del primer comando; si no existe intérprete, falla como entorno. No se usa el Python global
  del runner para ocultar dependencias del proyecto. El `.venv` se elimina al finalizar el run.
- **Verificación PostgreSQL**: `CODEGEN_POSTGRES_IMAGE` (default `postgres:16-alpine`) levanta un
  sidecar efímero para `alembic upgrade`, autogenerate, `alembic check` y tests; se destruye al
  terminar. No usa la base de KOSMO ni datos persistentes.
- **Concurrencia**: `CODEGEN_MAX_CONCURRENT` (default **5**; instalación: **2**) limita runs simultáneos en el proceso y `CODEGEN_MAX_CONCURRENT_PER_USER` (default **2**) limita runs por usuario; cada proyecto sigue limitado a uno con lock en memoria. Para réplicas o múltiples workers, mover runs/locks a almacenamiento compartido y usar advisory locks de PostgreSQL.
- **Spawn multiplataforma (sin dependencia del loop)**: `OpenCodeEngine.run` es **síncrono**
  (`subprocess.Popen` + `readline`, con drenado de stderr en hilo aparte); `LocalStrategy.execute`
  lo corre en un hilo del executor y cruza los eventos con `asyncio.Queue` +
  `call_soon_threadsafe` (mismo patrón que `agents/router.py`). Funciona con y sin `--reload`,
  en Windows/Linux/mac. El event loop de FastAPI nunca se bloquea.
- **Aislamiento por usuario**: 1 subprocess por run con `cwd` = workspace del usuario y `env` con
  SOLO sus keys LLM (`task.env_extra`); kill con psutil apunta al árbol exacto de ese proceso.
- **Desconexión del cliente**: el pipeline corre en un `asyncio.create_task` (`start_generation()`); el POST
  inicial y las reconexiones solo leen de `subscribe_generation_events()` (replay + colas de suscriptores). Cerrar el
  SSE NUNCA cancela la generación. Si el pipeline mismo se cancela (shutdown del backend),
  `LocalStrategy.execute` drena la cola y mata el proceso (`engine.terminate`) — sin huérfanos.
- **Limpieza de procesos huérfanos**: `CodegenService.cleanup_orphaned_generation_processes()` corre al arrancar la app (`main.py`) y
  mata: (1) procesos vivos listados en `{GENERATED_CODE_ROOT}/{user}/{project}/.run.pid`, y
  (2) **smoke servers huérfanos** — procesos python/uvicorn cuyo CommandLine contiene
  `GENERATED_CODE_ROOT` (p.ej. un `uvicorn backend.main:app` en background que sobrevivió a un
  tool call del agente). Todo con psutil (multiplataforma).
- **Re-conexión estándar (re-attach)**: el broadcaster `CodegenService._emit_and_record_event` alimenta un
  `event_log` con `seq` monótono por run; `subscribe_generation_events(user_id, run_id, after)` hace replay de
  `seq > after` y luego en vivo (subscriber queue). Tras `_finalize_generation_stream`, el run queda consultable
  `FINISH_GRACE_SECONDS=600` (`GET /runs/{run_id}`, `GET /runs`) y con **resultado durable** en
  `doc_key="code"` (`status` incluye running/completed/cancelled/timeout/error/internal y
  `duration_minutes`). El frontend persiste `lastSeq` en localStorage y re-conecta con
  `GET /runs/{run_id}/stream?after=`; si el run expiró (404 HTTP), cae al documento durable.
- **Errores con contexto**: el `except` genérico de `CodegenService._run_generation_pipeline` registra el
  traceback completo en logs internos; al cliente solo se envía un mensaje estable con `run_id`,
  sin rutas, SQL ni trazas.
- **Anti-cuelgues**: `question: deny`, `doom_loop: deny` (único hang real en headless), watchdog
  `settings.codegen_timeout_minutes` vía `asyncio.timeout`, kill de árbol con **psutil**
  (multiplataforma: Windows/Linux/mac). Además:
  - **Bash timeout**: `OpenCodeEngine.run` y `ContainerStrategy` inyectan
    `OPENCODE_EXPERIMENTAL_BASH_DEFAULT_TIMEOUT_MS=600000` (`OPENCODE_BASH_TIMEOUT_MS`, 10 min) en el env del subprocess/contenedor — alineado con `SandboxVerifier` y el tope de OpenCode.
  - **Incidente documentado (smoke test)**: un `uvicorn` lanzado en background por el agente
    heredó los pipes del tool en Windows → opencode esperó EOF para siempre (proceso vivo =
    "command still running" para opencode; sin el timeout por defecto, nunca retornaba). Por eso
    `verification_rules` ahora PROHIBE levantar servidores incluso como smoke test: se valida con
    el TestClient de FastAPI/httpx dentro de pytest (sin puertos).
- **Telemetría de codegen** (`telemetry_and_persistence.py`): cada evento `step_finish` emitido por OpenCode se acumula y se tarifica **paso a paso** en `resolve_step_usage_cost` / `accumulate_usage` sumando `input + cache_read + cache_write` (evitando recorte de caché), evaluando `context_tiers` sobre ese único turno (sin falsos positivos de contexto largo al sumar sesiones completas) y usando `step_finish.cost` (`reported_cost`) como respaldo prorrateado si un modelo experimental no existe en el catálogo dinámico (`allow_miss_refresh=False` para no introducir latencia en streaming). Se persiste una sola vez en `token_usage_logs` con `feature="code_generation"`; las llamadas LLM previas de `Tareas` y `ContratoTecnico` se registran vía `TokenUsageLoggerCallback`.
- **Sin porcentaje de progreso** (opencode no lo reporta): el frontend usa barra indeterminada.
- **Modelos/proveedores**: el slot `code` se resuelve con el catálogo único
  (`app/core/provider_catalog.py`: `opencode_models_for`, `opencode_default_model_for`, `is_opencode_model_supported`, `LLM_PROVIDERS`), filtrando dinámicamente los modelos compatibles con OpenCode según el feed vivo de `models.dev` (`PricingCatalogService`) y sembrando `{workspace}/.kosmo/opencode-home/.cache/opencode/models.json`. Modelo
  inválido para opencode → cae a `opencode_default_model_for(provider)` o se omite `--model`.
- **Verificación dentro de OpenCode (`.kosmo/check.py`) y sin servidores sueltos** (`templates.py::verification_rules`): el prompt instruye al agente a validar por capas con `uv run python -c "import ..."`, `compileall`, `ruff`, `pytest` (usando `KOSMO_POSTGRES_DEV_URL`/`TEST_DATABASE_URL` si existe), `tsc --noEmit`, `eslint`, `bun run build`, y **`python3 .kosmo/check.py --stage schemas|backend|frontend|all`**. Se prohíbe explícitamente leer `.kosmo/check.py`/`.kosmo/e2e/runner.mjs`, ejecutar `--stage smoke` o levantar servidores manuales en segundo plano (`uvicorn &`, `vite dev`): `--stage smoke` (`uvicorn /health + CORS` y `Bun.serve() + Chromium`) y el E2E real los ejecuta únicamente `SandboxVerifier` al finalizar el turno. El workspace incluye `README.md` y `AGENTS.md` autogenerados con esos comandos.
- **Incrementalidad, prompts y limpieza**: `prepare_generation_task` calcula `implemented_spec_ids` (`doc_key="code"` generados) e invalida contratos/tareas vía `spec_inputs_hash` (`requirements + overview + design`); bajo `retention="delete"`, pre-clona el repositorio antes de planificar contrato/tareas para leer el código existente (y `_run_generation_pipeline` reutiliza ese clon `planning_repo_synced` sin clonar dos veces). `project_context.py` prioriza `_code_summary(workspace)` antes de contratos previos, `write_large_prompt_to_file` escribe prompts >4000 caracteres en `.kosmo/prompt.txt` para evitar límites `ARG_MAX`/`cmd.exe`, y `write_kosmo_verification_assets(..., overwrite_manifest=False)` preserva ajustes a `.kosmo/e2e/manifest.json` durante remediaciones. En Spec 2+ con `retention="keep"`, errores o cancelaciones restauran el commit base limpio (`workspace_git.restore_git_baseline`, limpiando también `__pycache__` y directorios fantasma vacíos en `src/`).
- **Cancelación y concurrencia**: cancelar ejecuta el kill de `task.process` / contenedor (fuera del event loop cuando aplica), cierra `SandboxVerifier` y `PostgresSandbox` activos (`_active_db_sandboxes`) y termina subprocesos Git (`_active_git_subprocesses`). La cancelación de un `run_id` expirado en RAM se acota únicamente al `spec_id` asociado (`find_persisted_spec_id_for_generation`) sin borrar otras specs ni el workspace completo. Si ya existe otro run activo o limpieza pendiente (`_cleanup_pending`), bloquea inicios concurrentes sobre el proyecto.
- **Estrategia seleccionable**: `settings.codegen_strategy` (`local` | `container` | `docker` | `cloud`) → `strategy_for()`. En modo contenedor (`CODEGEN_STRATEGY=container` o `docker`), OpenCode corre dentro de la imagen `kosmo-codegen-runner:latest`, aislando el sistema de archivos del host y garantizando compatibilidad multiplataforma (Linux, Windows, macOS y entornos Docker-out-of-Docker).
- **Multiplataforma**: psutil (kill), `pathlib` (rutas), subprocess con decode `utf-8/errors=replace`.
- Binario: `settings.opencode_binary` (PATH o ruta absoluta; `resolve_binary()`); ausente →
  error `opencode_not_found` en preflight.

## Contrato de eventos (`events.py`)

Todos los eventos llevan `seq` (monótono por run), excepto el frame inicial `event: run {run_id}`
(sin seq: el frontend solo captura el run_id). El stream inicial es `event: run` seguido de `status{phase: queued|preparing|cloning|running|verifying|pushing|cleaning}` ·
`text` · `tool_call{tool,args,output}` · `file_written{path}` (derivado de write/edit/apply_patch) ·
`session{session_id}` · `usage{...}` (tokens/costo, consumido en `_run_generation_pipeline`) · `ping` ·
`done{status, files_count, commit_sha?, repo_url?, duration_minutes, warnings?}` · `error{code, message}` con códigos como:
`timeout|agent_error|internal|opencode_not_found|llm_key_missing|agent_code_not_configured|github_not_linked|github_repo_missing|github_push_failed|cancelled|run_not_found|docker_unavailable|docker_config|container_start_failed|container_oom|insufficient_balance|invalid_api_key|provider_error|codegen_strategy_invalid|workspace_missing|code_not_generated|user_busy|project_busy|spec_out_of_order`.

`duration_minutes` (minutos con 2 decimales) lo calcula el backend con `time.monotonic()` entre el
inicio y el fin del pipeline (incluye opencode, collect, push y persistencia); viaja en `done`,
en `GET /runs/{id}` y en el JSON durable de `doc_key="code"`.

No existe evento `diagnostic` en opencode v1: los linters llegan como `tool_call` bash.
Formato NDJSON capturado en runner (`OPENCODE_VERSION=1.18.34`, `run --format json`): `step_start`,
`tool_use` (part.type="tool" con state.input/output; write usa `input.filePath` camelCase),
`text` (part.type="text"), `step_finish`. El parser conserva mapeos defensivos
(`message.part.*`, `session.*`) por si cambia la superficie.

## Endpoints SSE

- `GET /codegen/settings` — política pública del sistema (retention/sync_github/level/stack), sin token.
- `POST /codegen/projects/{id}/generate/stream` — registra el run (`start_generation()`, pipeline en
  background) y emite `event: run` primero; el resto del feed es un `subscribe_generation_events(after=0)`.
- `GET /codegen/runs/{run_id}/stream?after=<seq>` — re-attach: replay `seq > after` + vivo.
  Si el run no existe → **404 HTTP** (JSON), no frame SSE: el frontend así distingue
  "run expirado" y cae al documento durable.
- `GET /codegen/runs/{run_id}` / `GET /codegen/runs?project_id=` — estado (gracia 10 min post-fin).
- `POST /codegen/projects/{id}/cancel` — cancelación por `run_id` (ownership check; nunca borra `doc_key="code"` si ya estaba `generated=True`).
- `GET /codegen/projects/{id}/eligibility` — fuente única de verdad (SSOT) de elegibilidad por spec: `active_frontier_spec_id` (última spec con `code` generado), `pending_changed_specs`, bloqueos (`spec_superseded_by_frontier`, `no_spec_changes`, `pending_frontier_regeneration`, `spec_out_of_order`).

## Estructura de archivos

- `models.py` — `CodegenSpecSnapshot` (`codegen_spec_snapshots`): baseline inmutable por spec de la última compilación exitosa (`overview_hash/text`, `requirements_hash/text`, `technical_requirements_json`, `tasks_markdown`, `commit_sha`) para análisis de cambios y SSOT sin sobrescritura en regeneraciones fallidas.
- `regeneration_changes.py` — normalización estable de Markdown (`normalize_spec_document_text`, `spec_document_hash`), análisis estructural por secciones (`analyze_spec_changes_for_regeneration`) y formateo del contexto de cambios para planning y OpenCode.
- `regeneration_plan.py` — brief en disco (`.kosmo/regeneration_changes.md`), parser/validador determinista de `.kosmo/regeneration_plan.md` (`REGEN-TASK-XX`), captura de huellas SHA-256 previas a Fase 1 (`capture_workspace_file_hashes`) y detección de tareas pendientes en regeneración (`pending_regeneration_tasks`).
- `regeneration_prompts.py` — prompts especializados para regeneración agéntica en 2 fases dentro de la misma sesión `--session` (`build_regeneration_analysis_prompt`, `build_regeneration_execution_prompt`, `build_regeneration_continuation_prompt`).
- `router.py` — SSE `POST /codegen/projects/{id}/generate/stream` (con `mode: auto|generate|regenerate`), `GET /projects/{id}/eligibility`, `GET /runs/{id}/stream` (re-attach con 404 HTTP), `GET /runs/{id}`, `GET /runs`, `POST .../cancel`, `GET /settings` (política pública; sin lógica de negocio).
- `schemas.py` — `CodegenRequest` (con `mode`), `ProjectCodegenEligibilityResponse`, `CodegenTask` (con `implemented_spec_ids`, `is_regeneration`, `regeneration_spec_changes`), `CodegenError`, `RuntimeHandle`, `CodegenArtifacts`.
- `service.py` — `CodegenService` (Façade + registro RAM/SSE): `_validate_generation_prerequisites`, `start_generation()`/`_run_generation_pipeline()` (coordinación macro en sub-fases: `_run_pending_planning_if_needed`, `_prepare_workspace_and_sandbox`, flujo inicial vs `_run_two_phase_regeneration`, `_run_remediation_loop`, `_push_verified_workspace`, `_cleanup_after_pipeline`), broadcast/replay (`_emit_and_record_event`/`subscribe_generation_events`), y delegación Façade a colaboradores cohesivos (`workspace_git`, `requirements_audit`, `telemetry_and_persistence`, `technical_planning`, `verification_orchestrator`, `regeneration_plan`, `regeneration_prompts`).
- `workspace_git.py` — Huellas selectivas (`workspace_backend_fingerprint`, `workspace_non_e2e_fingerprint`), baseline/eliminación de migraciones borrador (`remove_draft_migrations`), saneamiento y entorno Git sanitizado vía `app/core/git_security.py`, checkpoints/restore Git en `refs/kosmo/wip-*` (`kosmo@kosmo.local`), limpieza de efímeros y plantilla de commit.
- `requirements_audit.py` — Auditoría multi-lote de cobertura de requisitos EARS (`audit_requirements_coverage`) dimensionada por `context_window`, con índice global de símbolos y halving automático.
- `telemetry_and_persistence.py` — Tarificación paso a paso (`accumulate_usage`, `record_codegen_usage`), persistencia de `doc_key="code"`/trazabilidad, búsqueda de `spec_id` expirado, `reset_project_code` y limpieza de huérfanos.
- `technical_planning.py` — Resolución del slot `code` (`resolve_code_agent_provider_and_model` sin saltar a claves de otros proveedores), continuación automática (`invoke_with_continuation`), generación de `technical_requirements` (monolítica o chunked) y planificación de `tasks` (`ensure_headless_tasks`) con respaldo estricto dentro del mismo proveedor (`candidate_planning_models`).
- `verification_orchestrator.py` — Orquestación determinista de verificación post-agente (`run_verification_and_collect_issues`, `verify_artifact_contract`), verificaciones estáticas y de contrato (`collect_static_and_contract_issues`), catálogo `verification_checks`, ejecución en `DatabaseSandbox` + `SandboxVerifier` y `build_remediation_prompt`.
- `engine.py` — `CodegenEngine` (Protocol síncrono: prepare/run/collect/terminate) + `OpenCodeEngine`
  (`Popen`+`readline`, drenado de stderr y `classify_provider_error` apoyado en `agents/llm_errors.py`; parser inyectable) + `RemoteSandboxEngine` (firma) + `kill_process_tree`/`resolve_binary`.
- `parsers.py` — `EngineEventParser` (Protocol) + `OpenCodeEventParser`: adaptador NDJSON→CodegenEvent.
  **Regla: los engines hablan CodegenEvent; el formato de transporte de cada motor se traduce en su
  parser propio. Un motor futuro solo implementa su parser — service/router/frontend no se tocan.**
- `lock.py` — `CodegenLock` + `LockedError` + `locked_error_to_http_exception`: guard central de integridad durante runs activos.
  Lo consumen `projects` (GET/PUT documents), `agents` (fases de generación),
  `quality_gates` (applies) y `github` (`pull_project_specs`), unificando HTTP `423` (`project_blocked_generating`) y `409` en conflictos.
  **Modos de bloqueo (`CODEGEN_LOCK_MODE`, default: `blocking`):**
  - `blocking`: cuando un proyecto tiene un run de codegen activo, se bloquea el acceso completo
    a sus documentos (`GET /projects/{id}/documents`, `GET /projects/{id}/documents/{doc_key}`,
    `PUT /projects/{id}/documents/{doc_key}`) respondiendo **HTTP 423 Locked**. En el frontend,
    el usuario es redirigido a "Mis Proyectos", donde la tarjeta del proyecto y el sidebar quedan
    bloqueados visualmente (badge con spinner, clics deshabilitados con toast explicativo).
  - `read-only`: permite consultar los documentos del proyecto en modo lectura mientras se genera
    el código, pero bloquea las mutaciones (HTTP 409).
  - `free`: permite edición concurrente sin restricciones; no recomendado.
  Además: **orden spec-por-spec** (`CODEGEN_STRICT_SPEC_ORDER=true`, default) —
  `assert_phase_order` bloquea las fases de una spec hasta que TODAS las specs anteriores
  `assert_codegen_allowed(spec_id, active_other_run, mode="auto")` unifica generación inicial y regeneración incremental bajo SSOT: solo la **última spec con `code` generado (`active_frontier`)** puede regenerar si hay cambios en `overview`/`requirements` (propios o acumulados en specs previas), y bloquea avanzar a `next_pending` (`pending_frontier_regeneration`) mientras la frontera tenga cambios sin aplicar. Con `CODEGEN_STRICT_SPEC_ORDER=false`, el orden entre pendientes se relaja. Exclusión mutua siempre: `project_busy` (rechazo
  inmediato, no cola silenciosa). NO importa CodegenService (el estado del run activo lo
  pasa el caller vía `CodegenService.get_active_generation(project_id)`).
- `verification.py` — `create_db_sandbox()` (`SqliteSandbox` por defecto con `CODEGEN_DB_ENGINE=sqlite`, o `PostgresSandbox` dual `kosmo_verify` + `kosmo_dev`, `reset_verify_database`, `attach_container` si `postgres`) y `SandboxVerifier` persistente (`exec_run` por etapas en contenedor aislado sin secretos LLM).
- `db_profiles.py` — Patrón Strategy (`DatabaseTarget`, `DB_TARGETS`, `resolve_db_engine`, `get_db_target`) que selecciona las plantillas, `render.yaml`, `Dockerfile`, `database.py`, `conftest.py`, CI y gates según `CODEGEN_DB_ENGINE` (`sqlite` default | `postgres` opt-in).
- `static_gates.py` — Fuente única autocontenida (stdlib) de reglas estáticas (AST password, seguridad, auth, paridad, calidad, `collect_generated_test_sources` y trazabilidad standalone) y `--stage smoke` cerrado (`backend_startup_health_and_cors_script`, `frontend_dist_browser_check_script`); se copia a `.kosmo/check.py` en cada workspace.
- `project_context.py` — Resumen incremental de contratos e interfaces ya implementadas en specs previas (`build_project_context_from_docs`).
- `technical_requirements.py` — Generador/validador del contrato técnico oculto por spec (`technical_requirements`).
- `traceability.py` — Matriz requisito ↔ tarea ↔ test ↔ archivos (`.kosmo/specs/<id>/traceability.json`) con parser JUnit XML sin DTD/entidades (`_SafeJUnitXMLParser`, previene XXE) y recolección compartida vía `static_gates.collect_generated_test_sources`.
- `alembic_templates.py` — Plantillas `alembic.ini`, `env.py`, `script.py.mako` inyectadas por `write_base_scaffold`.
- `e2e_runner.mjs` — Runner Playwright E2E copiado a `.kosmo/e2e/runner.mjs`; `normalizeSelector` cita `[data-testid=...]` con espacios/`@`, `pickLocator` normaliza prefijos `label=`/`testid=` y objetos `selector`, `runApiStep` acepta `expectedStatus`/`expected_status`/`expect_status`, y `expect_text` normaliza espacios/mayúsculas frente a CSS `uppercase` (`sanitize_e2e_ui_flows` además aplana `selector` objeto y corrige `capture` invertidos).
- `skills/` — Skills copiadas a `.opencode/skills/` en cada workspace (incluye `kosmo-self-review`, `backend-security`, `frontend-design`, `test-driven-development`, `verification-before-completion`, `systematic-debugging`). Ver [skills/NOTICE.md](skills/NOTICE.md).
- `strategies/` — Subsistema de estrategias de ejecución (patrón Strategy: `provision` → `execute` → `collect` → `cleanup`). Ver [strategies/AGENTS.md](strategies/AGENTS.md).
  - `__init__.py` — Re-exporta `CodegenStrategy`, `LocalStrategy`, `ContainerStrategy`, alias `DockerStrategy` y la factoría `strategy_for(kind)`.
  - `base.py` — `CodegenStrategy` (ABC; `execute` recibe `prompt_override`).
  - `_stream_execution.py` — `stream_worker_events_with_timeout`, `await_remaining_events_and_worker`, `collect_opencode_artifacts` y `remove_workspace_if_not_retained` compartidos por `LocalStrategy` y `ContainerStrategy`.
  - `local.py` — `LocalStrategy` (subproceso en host con executor + queue asíncrona).
  - `container.py` — `ContainerStrategy` (1 contenedor persistente por run con `sleep` + `exec_create`/`exec_start`, red del sandbox adjunta cuando aplica, streaming NDJSON y montaje bind del workspace).
  - `_container_runtime.py` — Detección de SO, resolución de volúmenes host/DooD (host root obligatorio), `build_persistent_container_config`, `build_opencode_command`, cliente Docker y sanitización de env.
  - `cloud.py` — `CloudSandboxStrategy` (firma para proveedores sandbox remotos).
- `runner/` — Activos de empaquetado del contenedor runner de ejecución (`OPENCODE_VERSION=1.18.34`). Ver [runner/AGENTS.md](runner/AGENTS.md).
  - `Dockerfile` — `python:3.12-slim-bookworm` (sin `build-essential`/`pkg-config`) con Node 22 LTS, Bun 1.4.2, uv, `ripgrep`, Ruff, pytest/httpx/FastAPI/email-validator/Alembic/psycopg, `playwright-core` + `chromium-headless-shell` (`/opt/playwright`) y OpenCode CLI; binarios en `/usr/local/bin` para ejecución no-root.
- `events.py` — `CodegenEvent` (contrato canónico), constructores, `to_sse`. NO conoce a opencode.
- `contracts.py` — contrato canónico de arquitectura y resumen del workspace para planificación incremental.
- `tasks_contract.py` — parser/validador determinista del plan de tareas y verificación de archivos declarados.
- `templates.py` — Funciones modulares (`level_config`, `STACK_REGISTRY`/`stack_config`, `write_workspace`, `write_base_scaffold`, `write_deploy_files`, `write_manifest`, `build_prompt`, `verification_rules`, `.gitignore` ampliado + copia de `.kosmo/check.py` y `skills/`) parametrizadas por `get_db_target()` con principios generales de invariantes simétricas, supervivencia de cuentas privilegiadas y fronteras `401 -> 403 -> 404`.
- `cli.py` — pruebas de consola (dev, admin client, sin uvicorn/React).

## Reglas

- El prompt de cada run acota el módulo: "solo archivos de `specs/{spec_id}/design_files.md`
  dentro de `src/`; consumir interfaces de specs upstream (`design.json`), no reimplementar".
- No expongas claves: solo la clave del proveedor activo va al env del runner (`CodegenTask.env_extra`) y el token de GitHub a `GIT_CONFIG_*` durante el push; nunca a logs/SSE/BD ni argv. El runner no recibe secretos del backend ni el socket Docker.
- El push usa `git add -A` sobre el workspace: el `.gitignore` (generado) excluye `node_modules/`, `.venv/`,
  `__pycache__/`, `*.pyc`, `.env`, `opencode.json`, `.run.pid`, caches (`pytest/ruff/mypy`), `dist/`,
  `build/` y `*.db`/`*.sqlite*`. No hay walk manual de archivos.
- Al añadir una estrategia nueva: implementar las 4 firmas del ABC (no tocar router/frontend) y
  registrarla en `strategy_for()`.
- Cambios de contrato de eventos → actualizar `frontend/src/lib/api/api.ts::streamCodegenEvents/attachCodegenStream` y `use-codegen.ts`.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Multi-Inquilino y Anti-IDOR en Invocación de Codegen:**
   - *Amenaza:* Un usuario malicioso podría desencadenar generación de código o adjuntarse al flujo SSE de un proyecto ajeno mediante su UUID, gastando cuotas de cómputo y observando código propietario en tiempo real.
   - *Prevención:* `service.py` (`prepare_generation_task`) valida explícitamente `project.owner_id == uuid.UUID(user_id)`. Los endpoints `subscribe_generation_events` y `get_generation_status` exigen `user_id` y aíslan los runs registrados en memoria. Intentos ajenos lanzan `HTTP 404 Not Found`.
2. **Mitigación de DoS y Agotamiento de Cómputo (Rate Limiting):**
   - *Amenaza:* Disparo concurrente o repetitivo de pipelines pesados de OpenCode que sature los núcleos de CPU y memoria del host.
   - *Prevención:* el endpoint SSE aplica **10 peticiones por minuto**. `CODEGEN_MAX_CONCURRENT` limita runs simultáneos (instalación: 2); el límite es por proceso y debe externalizarse para escalar.
3. **Aislamiento del Entorno de Ejecución (Anti-Breakout):**
   - *Amenaza:* Ejecución de comandos arbitrarios en el host o escalada de privilegios a través de Docker.
   - *Prevención:* dev/instalación usan un daemon DinD dedicado con socket Unix compartido solo por backend/init; el runner no recibe socket y corre con `cap_drop=ALL`, `no-new-privileges`, `pids_limit`, `read_only` y una única clave LLM. En DooD `CODEGEN_HOST_WORKSPACE_ROOT` es obligatorio y se monta solo el workspace del proyecto. El sandbox de verificación no tiene red.
4. **Protección de Credenciales en Invocaciones de Subprocesos:**
   - *Amenaza:* Filtración de API keys o tokens de GitHub en la tabla de procesos (`ps aux` / línea de comandos).
   - *Prevención:* Las credenciales jamás se pasan en argumentos de línea de comandos (argv). Se inyectan únicamente a través del entorno seguro del subproceso (`env_extra`) y mediante variables transitorias `GIT_CONFIG_KEY_*` para operaciones Git.
5. **Resiliencia de Streaming SSE, Desconexiones y Gestión de Memoria (`service.py` & `strategies/container.py`):**
   - *Prevención de Deadlock en Cola:* `container.py` utiliza colas `asyncio.Queue` no acotadas para garantizar que el centinela `None` nunca sea descartado por `QueueFull`, previniendo bloqueos de 45 minutos.
   - *Mapeo Explícito de OOM Killer:* El código de salida 137 del contenedor Docker se traduce a `container_oom` con mensaje explicativo para el usuario ("Límite de memoria RAM de 2.5GB superado").
   - *Limpieza Proactiva de Suscriptores Lentos:* `service.py` detecta colas de clientes saturadas (`SUBSCRIBER_QUEUE_MAX = 100` eventos en espera) y las desuscribe automáticamente liberando memoria RAM de inmediato.
   - *Desalojo de Bloqueos en Eliminación:* `release_project_concurrency_lock(project_id)` libera cualquier cerrojo en memoria cuando el proyecto es eliminado en BD.
   - *Anti-IDOR en Reset de Código:* `reset_project_code` verifica estrictamente la pertenencia del proyecto (`project.owner_id == user_id`) antes de purgar documentos y workspaces.

## Publicar código ya generado

`CodegenRequest.publish_only=true` reutiliza el SSE y los locks del proyecto, pero
no provisiona ni ejecuta el agente de IA. Exige un documento `code` generado con
`status=completed|push_failed` de la spec solicitada, un workspace local con archivos
y GitHub conectado. Revalida el contrato/toolchain, hace commit+push y guarda el
commit en el documento durable. Ignora retención delete y sync false del request;
un error o cancelación conserva el resultado anterior y los archivos.
