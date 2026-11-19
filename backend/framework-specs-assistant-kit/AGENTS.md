# Kit de asistente de specs

Contiene `prompts/specs-chat-system.md`, `prompts/specs-propagation-system.md` y `schemas/specs-proposal.schema.json`, consumidos por `agents/chat/chat_helpers.py` y `agents/propagation/downstream_analyzer.py`.

## Reglas

- La spec delimita una rebanada vertical y sus dependencias; no introduzcas acoplamientos circulares.
- Mantén el prompt, el esquema y consumidores de propagación en sincronía.
- Revisa documentos upstream antes de cambiar terminología, IDs o semántica de propuestas.
