# Contrato de Herramientas del Agente de Diseño

Cada herramienta debe validar autorización de proyecto y registrar `run_id`, `project_id`, `spec_id`, versión leída/escrita y tiempo de ejecución. Las lecturas devuelven una instantánea versionada para que el agente no diseñe sobre contexto mutable.

| Herramienta | Entrada | Salida | Permiso |
|---|---|---|---|
| `read_spec_info` | `spec_id` | idioma, estado, overview resumido | lectura |
| `read_full_requirements` | `spec_id` | requisitos EARS y sus IDs | lectura |
| `read_spec_overview` | `spec_id` | frontera funcional del módulo | lectura |
| `read_project_brief` | `project_id` | objetivos y restricciones globales | lectura |
| `read_roadmap` | `project_id` | specs y dependencias | lectura |
| `read_upstream_architecture` | `spec_id` | contratos de specs dependientes | lectura |
| `read_steering` | `project_id` | estándares frontend, backend, API, DB, seguridad, pruebas | lectura |
| `inspect_existing_code` | `spec_id` | patrones y puntos de extensión; solo extensiones | lectura |
| `search_official_docs` | `query` | evidencia de dependencia externa | lectura externa |
| `save_research` | `spec_id`, `content`, `base_version` | versión de investigación | escritura controlada |
| `save_design_draft` | `spec_id`, `markdown`, `semantic_json`, `base_version` | versión borrador | escritura controlada |
| `save_design_review` | `spec_id`, `review_event`, `draft_version` | auditoría de revisión | escritura controlada |
| `record_design_gap` | `spec_id`, `gap` | diseño bloqueado y petición de aclaración | escritura controlada |
| `finalize_design` | `spec_id`, `draft_version`, `review_version` | diseño generado | escritura controlada |

## Restricciones de escritura

- `save_design_draft` rechaza JSON que no valide contra el esquema antes de persistirlo.
- Todas las herramientas de escritura usan control optimista (`base_version`) y fallan con `VERSION_CONFLICT`; el orquestador reinicia con contexto fresco, nunca mezcla contenido automáticamente.
- `finalize_design` verifica que el último review tiene estado `passed`, que corresponde a la misma versión de borrador y que no hay requisitos o upstream architecture posteriores a la instantánea leída.
- `record_design_gap` solo acepta brechas con una pregunta concreta y los IDs/referencias que la originaron.

## Contratos de errores homogéneos

```json
{
  "error": {
    "code": "VERSION_CONFLICT",
    "message": "The design context changed while the run was active.",
    "request_id": "run_...",
    "retryable": true
  }
}
```

Errores mínimos: `NOT_FOUND`, `FORBIDDEN`, `INVALID_ARTIFACT`, `VERSION_CONFLICT`, `UPSTREAM_NOT_READY`, `REQUIREMENTS_NOT_APPROVED`, `RUBRIC_FAILED` y `INTERNAL_ERROR`.
