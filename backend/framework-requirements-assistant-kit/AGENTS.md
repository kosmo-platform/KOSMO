# Kit de asistente de requirements

Contiene `prompts/requirements-chat-system.md`, `prompts/requirements-propagation-system.md` y `schemas/requirements-proposal.schema.json`, consumidos por `agents/chat/chat_helpers.py` y `agents/propagation/downstream_analyzer.py`.

## Reglas

- Los requisitos deben ser verificables y conservar su relación con la spec y documentos posteriores.
- No conviertas una conversación en cambio aplicado sin usar el flujo de propuesta/persistencia correspondiente.
- Conserva compatibilidad de esquema con propagación, API y la UI de revisión.
