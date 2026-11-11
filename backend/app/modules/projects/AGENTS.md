# `modules/projects` — proyectos, specs y documentos

## Responsabilidad

Este módulo es el dueño de la organización y persistencia del trabajo en KOSMO: proyectos, especificaciones de módulos, dependencias relacionales y documentos de fase. `monitoring_router.py` expone analítica y telemetría calculada directamente sobre las tablas de base de datos.

Además posee los endpoints del vínculo GitHub (`GET/PUT /projects/{project_id}/github-config`): leen/escriben `projects.github_repo_name/branch` y validan contra la API de GitHub usando `GitHubService.validate_repo` (errores tipados `pat_invalid`, `pat_scopes_missing`, `repo_not_found`, `repo_forbidden`).

## Arquitectura de Datos (`models.py` y `repository.py`)

- **`models.py`**:
  - `Project`: modelo ORM principal (`projects`), asociado a un `owner_id` (UUID), con `tags` normalizadas (minúsculas, sin repetidos), configuración de repositorio GitHub y cascadas a specs y documentos.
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
- Los documentos de agentes se identifican por claves de fase canónicas (`brief`, `roadmap`, `specs`, `overview`, `requirements`, `design`, `design_files`, `tasks`, `code`).
- `steering` es la Constitución Técnica **por proyecto**; se edita en Project Settings → Constitution. No hay constitución global en la UI. Al guardar documentos con `spec_id`, valida que la spec pertenezca al proyecto.
- Las etiquetas se editan en Project Settings → General y se persisten en `projects.tags`. El filtro de etiquetas del listado está oculto por producto; no lo reactives sin revisar UX.
- Cambios de métricas o consumo deben partir de datos persistidos mediante SQLAlchemy; no introduzcas valores simulados en endpoints de monitoreo.
- **Documentos internos**: `technical_requirements` es un documento oculto de codegen. Se excluye
  de `GET /documents`, `GET/PUT /documents/{doc_key}` y de la traducción; no se muestra al citizen.
- **Integridad durante codegen**: `PUT /documents/{doc_key}` y `POST /specs/sync` pasan por
  `app/modules/codegen/lock.py` (guard `_assert_doc_writable`/`_assert_specs_writable`): con un
  run de codegen activo en el proyecto se rechazan con 409 (globales + specs implementadas/en
  curso/upstream; specs no generadas siguen editables). Además, `assert_phase_order`
  (CODEGEN_STRICT_SPEC_ORDER, default true) bloquea escribir docs de una spec hasta que TODAS
  las specs anteriores están terminadas (orden spec-por-spec). No agregues escrituras nuevas de
  documentos/specs sin pasar por ese guard.
- **Limpieza al borrar proyecto** (`ProjectService.delete_project` → `_cleanup_after_delete`):
  si hay un run activo lo cancela y deja que el pipeline limpie su workspace; sin run activo
  borra el workspace validado. El soft-delete y las cascadas de BD conservan la integridad.
  El repositorio de GitHub NO se borra (activo del usuario).

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Guards Centralizados contra IDOR (`guards.py`):**
   - *Amenaza:* Acceso indebido a especificaciones, arquitectura o documentos de otros usuarios modificando el UUID en rutas como `/projects/{project_id}/documents/{doc_key}` o `/projects/{project_id}/monitoring`.
   - *Prevención:* Se implementa `assert_project_owner(project_id, user_id)` y la dependencia FastAPI `get_authorized_project`. Toda operación sobre un proyecto o sus sub-recursos verifica que `Project.owner_id == uuid.UUID(user_id)`.
2. **Mitigación de Enumeración de Recursos:**
   - *Amenaza:* Un atacante que sondea UUIDs aleatorios de proyectos podría descubrir si existen mediante diferencias entre errores 403 (Prohibido) y 404 (No Encontrado).
   - *Prevención:* Si el proyecto no existe o no pertenece al usuario autenticado, el guard arroja invariablemente `HTTPException(status_code=404, detail="Project not found")`.
3. **Calibración de Rate Limiting:**
   - *Amenaza:* Extracción masiva de especificaciones y documentos mediante scraping automatizado.
   - *Prevención:* `router.py` y `monitoring_router.py` aplican una tasa máxima de **60 peticiones por minuto** para consultas de documentos, analítica y sincronización de especificaciones.
