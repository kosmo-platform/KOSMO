# Kit de Quality Gates (`framework-quality-gates-kit/`)

Centraliza los system prompts utilizados por `app/modules/quality_gates/`:
- `prompts/clarify-system.md`: entrevista de clarificación sobre reglas de negocio y flujo operativo (sin jerga técnica SQL/endpoints para Citizen Developer).
- `prompts/analyze-system.md`: análisis cruzado entre visión, requisitos y especificación del proyecto.
- `prompts/checklist-system.md`: generación de listas de comprobación y remediaciones accionables.

## Reglas
- Mantén los prompts alineados al enfoque Citizen Developer sin exponer detalles técnicos innecesarios en preguntas de negocio.
- Coordina cambios con `clarify_service.py`, `analyze_service.py` y `checklist_service.py`.
