# `app/modules/agents/prompts/` — Plantillas de Usuario y Rúbricas SDD

Reemplazó al antiguo `prompts.py` organizando las plantillas de usuario y rúbricas de evaluación por fase.

## Archivos
- `templates.py`: bloques y utilidades compartidas de formato de prompts.
- `discovery_prompts.py`, `roadmap_prompts.py`, `specs_prompts.py`, `overview_prompts.py`, `requirements_prompts.py`, `design_prompts.py`, `tasks_prompts.py`: plantillas humanas y rúbricas estructuradas por fase.

## Reglas
- Mantén las rúbricas sincronizadas con `common/fast_path_evaluators.py` y `common/phase_graph.py`.
- Nunca instruyas al LLM a llamar herramientas `read_*` o `save_*` durante las fases generativas.
