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
