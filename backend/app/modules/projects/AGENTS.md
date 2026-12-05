# `modules/projects` — proyectos, specs y documentos

## Responsabilidad

Este módulo es el dueño de la organización y persistencia del trabajo en KOSMO: proyectos, especificaciones de módulos, dependencias relacionales y documentos de fase. `monitoring_router.py` expone analítica y telemetría calculada directamente sobre las tablas de base de datos (incluido mapeo visual de `Código` y `ContratoTecnico`).

Además posee los endpoints del vínculo GitHub (`GET/PUT /projects/{project_id}/github-config`): leen/escriben `projects.github_repo_name/branch` y validan contra la API de GitHub usando `GitHubService.validate_repo` (errores tipados `pat_invalid`, `pat_scopes_missing`, `repo_not_found`, `repo_forbidden`).

## Arquitectura de Datos y Archivos

```mermaid
erDiagram
    PROJECT ||--o{ SPEC : "has (ordered by position)"
    PROJECT ||--o{ DOCUMENT : "project-level docs (spec_id IS NULL)"
    SPEC ||--o{ DOCUMENT : "spec docs (spec_id)"
    SPEC }o--o{ SPEC : "SPEC_DEPENDENCY (DAG)"
```

- **Archivos:** `models.py`, `repository.py`, `schemas.py`, `service.py`, `router.py`, `monitoring_router.py`, `guards.py`, `language.py` (`get_project_language`), `spec_sync.py` (`parse_specs_document`, `reconcile_specs`), `translation_router.py` (`GET /translation/preview`, `POST /translation/stream`), `translation_service.py`, `translation_lock.py`.
- **`models.py`**:
  - `Project`: modelo ORM principal (`projects`), asociado a un `owner_id` (UUID), con `content_language` (`'es'|'en'`), `tags` normalizadas (minúsculas, sin repetidos), configuración GitHub y cascadas a specs y documentos.
  - `Spec`: especificación de módulo (`specs`) ordenada por `position`, con `localized_names`, `display_name()` y `remember_name()`. Modela la relación N:M `dependencies` hacia `Spec` mediante `spec_dependencies`.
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
- Los documentos se identifican por claves canónicas (`brief`, `roadmap`, `specs`, `overview`, `requirements`, `design`, `design_files`, `design_doc`, `design_research`, `design_review`, `design_routes`, `design_api`, `design_json`, `tasks`, `technical_requirements`, `code`).
- `steering` es la Constitución Técnica **por proyecto** (solo lectura en Project Settings → Constitution). No hay constitución global en la UI. Al guardar documentos con `spec_id`, valida que la spec pertenezca al proyecto.
- **Bloqueo de metadatos (`metadata_locked`)**: `ProjectResponse` expone `metadata_locked` (`true` cuando existen documentos generados); `ProjectService.update_project` rechaza cambios a `name` o `description` con `409 project_metadata_locked` mientras permite actualizar `tags`.
- Las etiquetas se editan en Project Settings → General y se persisten en `projects.tags`. El filtro de etiquetas del listado está oculto por producto; no lo reactives sin revisar UX.
- Cambios de métricas o consumo deben partir de datos persistidos mediante SQLAlchemy; no introduzcas valores simulados en endpoints de monitoreo.
- **Documentos internos**: `HIDDEN_DOCUMENT_KEYS = {"technical_requirements"}` se excluye de `GET /documents` y `GET/PUT /documents/{doc_key}`; `INTERNAL_DOCUMENT_KEYS = {"technical_requirements", "code"}` protege ambos contra `PUT` y traducción (`translation_service.py`), aunque `doc_key="code"` sí es legible en `GET /documents` y `GET /documents/{doc_key}`.
- **Integridad durante codegen**: `_assert_project_accessible` (`router.py`) responde **423 Locked** (`project_blocked_generating`) cuando `CODEGEN_LOCK_MODE=blocking` y hay generación activa; además `PUT /documents/{doc_key}` y `POST /specs/sync` pasan por `app/modules/codegen/lock.py` (409 si la spec está en curso/implementada/upstream). Además, `assert_phase_order`
  (`CODEGEN_STRICT_SPEC_ORDER`, default true) bloquea escribir docs de una spec hasta que TODAS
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
   - *Amenaza:* Extracción masiva o abuso en mutaciones, sync y traducción LLM.
   - *Prevención:* `router.py` y `monitoring_router.py` aplican **60 req/min** para lecturas y monitoreo, **30 req/min** en `update_document`, **10 req/min** en `sync_project_specs`, y `translation_router.py` **5 req/min** en `POST /translation/stream`.
