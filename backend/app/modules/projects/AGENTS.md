# `modules/projects` — proyectos, specs y documentos

## Responsabilidad

Este módulo es el dueño de la organización y persistencia del trabajo en KOSMO: proyectos, especificaciones de módulos, dependencias relacionales y documentos de fase. `monitoring_router.py` expone analítica y telemetría calculada directamente sobre las tablas de base de datos.

Además posee los endpoints del vínculo GitHub (`GET/PUT /projects/{project_id}/github-config`): leen/escriben `projects.github_repo_name/branch` y validan contra la API de GitHub usando `GitHubService.validate_repo` (errores tipados `pat_invalid`, `pat_scopes_missing`, `repo_not_found`, `repo_forbidden`).

## Arquitectura de Datos (`models.py` y `repository.py`)

- **`models.py`**:
  - `Project`: modelo ORM principal (`projects`), asociado a un `owner_id` (UUID), con campos de configuración de repositorio GitHub y cascadas completas a specs y documentos.
  - `Spec`: especificación de módulo (`specs`) ordenada por `position`. Modela la relación N:M `dependencies` hacia `Spec` mediante la tabla `spec_dependencies`.
  - `SpecDependency`: tabla intermedia normalizada (`spec_dependencies`) con clave compuesta `(spec_id, depends_on_spec_id)` y constraint que previene auto-dependencias (`spec_id <> depends_on_spec_id`).
  - `Document`: artefactos y documentos de fase (`documents`). Los documentos de nivel proyecto (`spec_id IS NULL`) cuentan con un índice único parcial en base de datos para garantizar integridad y prevenir duplicados.
- **`repository.py`**:
  - `ProjectRepository`: gestiona operaciones CRUD, listado filtrado por `owner_id` del usuario autenticado, duplicación y soft-delete (`deleted_at`).
  - `SpecRepository`: listado ordenado de módulos, persistencia atómica de dependencias y reordenamiento.
  - `DocumentRepository`: lectura por `doc_key` y módulo, y upsert atómico de documentos (`INSERT ... ON CONFLICT DO UPDATE`).

## Reglas

- Valida pertenencia del proyecto mediante la identidad autenticada (`owner_id`), no solo por `project_id` en la URL.
- Al iterar `spec.dependencies`, la relación secundaria resuelve directamente a instancias de `Spec` (usa `d.id`, no campos de la tabla intermedia).
- Conserva el orden y las dependencias de specs; verifica que los cambios no creen ciclos ni rompan fases posteriores.
- Los documentos de agentes se identifican por claves de fase canónicas (`brief`, `roadmap`, `specs`, `overview`, `requirements`, `design`, `tasks`, `code`).
- Cambios de métricas o consumo deben partir de datos persistidos mediante SQLAlchemy; no introduzcas valores simulados en endpoints de monitoreo.
- **Integridad durante codegen**: `PUT /documents/{doc_key}` y `POST /specs/sync` pasan por
  `app/modules/codegen/lock.py` (guard `_assert_doc_writable`/`_assert_specs_writable`): con un
  run de codegen activo en el proyecto se rechazan con 409 (globales + specs implementadas/en
  curso/upstream; specs no generadas siguen editables). Además, `assert_phase_order`
  (CODEGEN_STRICT_SPEC_ORDER, default true) bloquea escribir docs de una spec hasta que TODAS
  las specs anteriores están terminadas (orden spec-por-spec). No agregues escrituras nuevas de
  documentos/specs sin pasar por ese guard.
- **Limpieza al borrar proyecto** (`ProjectService.delete_project` → `_cleanup_after_delete`):
  cancela el run de codegen activo del proyecto (mata el proceso opencode), borra el workspace
  local `{GENERATED_CODE_ROOT}/{user_id}/{project_id}` y elimina best-effort los documentos y
  specs huérfanos en BD. El repositorio de GitHub NO se borra (activo del usuario).
