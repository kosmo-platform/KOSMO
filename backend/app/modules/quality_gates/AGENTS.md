# `modules/quality_gates` — clarificación, checklists y análisis

## Responsabilidad

Endpoints de control de calidad asistidos por LLM: sesiones de clarificación, checklists por
fase y análisis cruzado de artefactos, con sus "apply" que reescriben documentos.

## Reglas

- Los applies (`/checklist/remediate`, `/clarify/apply`, `/analyze/apply`) reescriben documentos:
  **siempre pasan por el guard de integridad** `app/modules/codegen/lock.py`
  (`_assert_apply_writable`): con un run de codegen activo en el proyecto se rechazan con 409
  (globales + specs implementadas/en curso/upstream). Además, `assert_phase_order`
  (CODEGEN_STRICT_SPEC_ORDER, default true) bloquea applies sobre docs de specs cuyas
  predecesoras no están terminadas (orden spec-por-spec). No agregues applies nuevos sin el guard.
- Las sesiones/reportes/checklists (tablas propias) no congelan documentos: no necesitan guard.
- La normalización de doc_keys (`discovery→brief`, etc.) vive en los services; el guard recibe el
  doc_key del request tal cual (spec_id None → tratado como global).
