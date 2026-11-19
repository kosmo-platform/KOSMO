# Kit de asistente de overview

Contiene `prompts/overview-chat-system.md`, `prompts/overview-propagation-system.md` y `schemas/overview-proposal.schema.json`, consumidos por `agents/chat/chat_helpers.py` y `agents/propagation/downstream_analyzer.py`.

## Reglas

- Preserva las propuestas tipadas y trazables hacia specs downstream.
- Mantén los prompts alineados a los documentos y contratos realmente persistidos por la fase.
- Coordina cambios con `app/modules/agents/` y sus pruebas de propagación.
