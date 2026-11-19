# Kit de asistente de roadmap (`framework-roadmap-assistant-kit/`)

Contiene `prompts/roadmap-chat-system.md`, `prompts/roadmap-propagation-system.md` y `schemas/roadmap-proposal.schema.json`, consumidos por `agents/chat/chat_helpers.py` y `agents/propagation/downstream_analyzer.py`.

## Reglas
- Mantén el esquema de propuesta compatible con `app/modules/agents/propagation/` y la sincronización de specs/dependencias.
- Toda propuesta de roadmap debe preservar el orden (`position`) y aciclicidad del DAG.
