# `modules/quality_gates` — clarificación, checklists y análisis

## Responsabilidad

Endpoints de control de calidad asistidos por LLM: sesiones de clarificación, checklists por
fase y análisis cruzado de artefactos, con sus "apply" que reescriben documentos.

## Arquitectura de Datos (`models.py` y `repository.py`)

- **`models.py`**:
  - `Checklist`: entidad ORM (`checklists`) para resultados de listas de comprobación y remediaciones sugeridas.
  - `AnalysisReport`: entidad ORM (`analysis_reports`) para informes de consistencia entre artefactos upstream y downstream.
  - `ClarifySession`: entidad ORM (`clarify_sessions`) para sesiones conversacionales de clarificación. Cuenta con un índice único parcial en base de datos (`idx_active_clarify_session`) que garantiza como máximo 1 sesión activa por combinación de proyecto, documento y módulo.
- **`repository.py`**:
  - `QualityGateRepository`: encapsula todas las operaciones de consulta, creación, actualización de estado y guardado atómico de checklists, reportes y clarificaciones vía SQLAlchemy ORM.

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
