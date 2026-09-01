# `modules/projects` — proyectos, specs y documentos

## Responsabilidad

Este módulo es el dueño de la organización persistida del trabajo: proyectos, especificaciones, sus dependencias y documentos de fase. `monitoring_router.py` expone el monitoreo asociado a proyectos.

Además posee los endpoints del vínculo GitHub (`GET/PUT /projects/{project_id}/github-config`):
leen/escriben `projects.github_repo_name/branch` y validan contra la API de GitHub usando
`GitHubService.validate_repo` (errores tipados `pat_invalid`, `pat_scopes_missing`,
`repo_not_found`, `repo_forbidden`).

## Reglas

- Valida pertenencia del proyecto mediante la identidad autenticada, no solo por `project_id` en la URL.
- Conserva el orden y las dependencias de specs; verifica que los cambios no creen ciclos ni rompan fases posteriores.
- Los documentos de agentes se identifican por claves de fase. Diferencia las claves activas de compatibilidades históricas antes de eliminarlas o renombrarlas.
- Cambios de métricas o consumo deben partir de datos persistidos; no introduzcas valores simulados en endpoints destinados a monitoreo.
- Acompaña cambios de esquema con migración, RLS y actualización de tipos/hooks/UI.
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
