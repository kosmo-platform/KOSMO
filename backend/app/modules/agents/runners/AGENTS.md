# `app/modules/agents/runners/` — Ejecutores por Fase SDD

Centraliza la ejecución de cada fase SDD invocada a través de `AgentsService` (`agents/service.py`).

## Modos de Ejecución
- **LangGraph Creador ↔ Extensor ↔ Revisor (`common/phase_graph.py`, máx. 3 iteraciones):**
  `discovery_runner.py`, `roadmap_runner.py`, `overview_runner.py`, `requirements_runner.py`, `tasks_runner.py`.
- **1-Turno + Resumen Post-Persistencia (`fast_path_evaluators.py`):**
  `specs_runner.py` (aborta ante truncamiento previo al parseo) y `design_runner.py` (`design` + `design_files`).

## Reglas
- Persiste siempre en PostgreSQL vía `common/persistence_helpers.py` antes de emitir `complete`.
- Comprueba `cancelled`/`deadline` de `PhaseExecutionContext` antes y después de invocar LLMs.
