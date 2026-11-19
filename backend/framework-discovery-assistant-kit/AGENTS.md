# Kit de asistente de discovery

Contiene `prompts/discovery-chat-system.md`, `prompts/discovery-propagation-system.md` y `schemas/discovery-proposal.schema.json`, consumidos por `agents/chat/chat_helpers.py` y `agents/propagation/downstream_analyzer.py`.

## Reglas

- Mantén el esquema de propuesta compatible con los consumidores de `app/modules/agents/propagation/`.
- El prompt debe pedir contexto suficiente y resultados accionables sin revelar claves ni instrucciones internas de otros usuarios.
- Una modificación de semántica requiere pruebas de propagación y revisión de los adaptadores de UI/backend.
