# `modules/quality_gates` — clarificación, checklists y análisis

## Responsabilidad

Endpoints de control de calidad asistidos por LLM: sesiones de clarificación, checklists por
fase y análisis cruzado de artefactos, con sus "apply" que reescriben documentos.

## Arquitectura y Archivos (`models.py`, `repository.py`, servicios y router)

- **Archivos del módulo:** `models.py`, `repository.py`, `schemas.py`, `router.py`, `utils.py`, `prompts.py` (system prompts JSON canónicos de Clarify, Analyze y Checklist), `context_builder.py` (resuelve UUIDs de dependencias contra `specs_catalog` a nombres legibles y omite el `Steering` técnico en `clarify` sobre `brief`/`discovery`), `clarify_service.py`, `checklist_service.py`, `analyze_service.py`.
- **`models.py`**:
  - `Checklist`: entidad ORM (`checklists`) para resultados de listas de comprobación y remediaciones sugeridas.
  - `AnalysisReport`: entidad ORM (`analysis_reports`) para informes de consistencia entre artefactos upstream y downstream.
  - `ClarifySession`: entidad ORM (`clarify_sessions`) para sesiones conversacionales de clarificación. Cuenta con dos índices únicos parciales en base de datos (`idx_clarify_sessions_single_active_root` para `spec_id IS NULL` e `idx_clarify_sessions_single_active_spec` para `spec_id IS NOT NULL`) que garantizan como máximo 1 sesión activa por combinación de proyecto, documento y módulo.
- **`repository.py`**:
  - `QualityGateRepository`: encapsula todas las operaciones de consulta, creación, actualización de estado y guardado atómico de checklists, reportes y clarificaciones vía SQLAlchemy ORM.

## Reglas

- Los applies (`/checklist/remediate`, `/clarify/apply`, `/analyze/apply`) reescriben documentos:
  **siempre pasan por el guard de integridad** `app/modules/codegen/lock.py`
  (`_assert_apply_writable`, que rechaza con `409` en `quality_gates/router.py` si hay un run de codegen activo sobre globales o specs implementadas/en curso/upstream, aun cuando `CODEGEN_LOCK_MODE=blocking` en `projects` devuelve `423`). Además, `assert_phase_order` (`CODEGEN_STRICT_SPEC_ORDER`, default true) bloquea applies sobre specs cuyas predecesoras no estén terminadas. No agregues applies nuevos sin el guard.
- Los applies cargan checklist/report/clarify por `id + project_id + doc_key (+ spec_id)`; un ID ajeno responde 404. No basta con validar el `project_id` de la URL.
- Antes de reescribir un documento, el apply compara el contenido con el leído antes del LLM; si cambió, responde `409 document_changed` para evitar lost updates.
- Los endpoints de Quality Gates son síncronos (`def`) para que FastAPI los ejecute en threadpool y no bloqueen el event loop con el LLM.
- La normalización de doc_keys (`discovery→brief`, etc.) vive en los services; el guard recibe el
  doc_key del request tal cual (spec_id None → tratado como global).
- En `Clarify` sobre `brief`/`discovery`, `context_builder.py` omite la sección `Constitution / Steering` para enfocar las preguntas en negocio, usuarios y alcance sin sesgo tecnológico.

---

## Directrices de Seguridad y Prevención de Vulnerabilidades

1. **Aislamiento Multi-Inquilino y Anti-IDOR en Control de Calidad:**
   - *Amenaza:* Un usuario podría solicitar la generación o remediación de checklists, análisis de arquitectura o sesiones de clarificación sobre un proyecto ajeno suministrando un `project_id` arbitrario.
   - *Prevención:* Todos los endpoints que reciben `project_id` en `router.py` inyectan la dependencia `_project=Depends(get_authorized_project)`. Si el proyecto no pertenece a `current_user.id`, FastAPI aborta con `404 Not Found`.
2. **Autorización en Modificación de Checklists, Hallazgos y Applies:**
   - *Amenaza:* Mutación de ítems en checklists ajenos o aplicación de remediaciones con IDs de otro proyecto.
   - *Prevención:* `update_checklist_items` y `update_finding_status` filtran por propietario. `apply_checklist_remediations`, `apply_analyze_remediations` y `apply_clarify_batch_proposals` cargan la entidad por `id`, `project_id`, `doc_key` y `spec_id`; si no coincide, 404.
3. **Control de Frecuencia y Mitigación de DoS:**
   - *Amenaza:* Consumo masivo e involuntario de créditos de API o sobrecarga computacional en análisis cruzados de artefactos.
   - *Prevención:*
     - Generación de checklists, clarificaciones y análisis cruzados (`generate`, `clarify`, `apply`, `analyze`): tasa restringida a **10 peticiones por minuto**.
     - Actualizaciones manuales y resets: limitados a **30 peticiones por minuto**.
     - Consultas de checklists y reportes existentes: limitadas a **60 peticiones por minuto**.
4. **Resiliencia de Concurrencia e Indexación (`clarify_service.py` & `checklist_service.py`):**
   - *Manejo de Condiciones de Carrera en Sesiones:* Al crear una `ClarifySession` activa bajo peticiones concurrentes, cualquier `IntegrityError` provocado por los índices únicos parciales (`idx_clarify_sessions_single_active_root` / `idx_clarify_sessions_single_active_spec`) realiza rollback y recupera la sesión ya persistida por la petición simultánea.
   - *Alineación con Índices Compuestos:* Las consultas en `get_latest_checklist` ordenan por `desc(Checklist.updated_at)` para aprovechar directamente el índice compuesto `idx_checklists_lookup (project_id, doc_key, spec_id, updated_at)`.
