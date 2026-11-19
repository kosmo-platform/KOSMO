# `app/modules/agents/chat/` — Asistente Conversacional SDD

Subpaquete que encapsula la ejecución, persistencia y progreso SSE del chat interactivo por fase.

## Archivos
- `chat_runners.py`: ejecución de turnos conversacionales con contexto de fase y emisión de propuestas.
- `chat_helpers.py`: carga prompts `*-chat-system.md` y esquemas `*-proposal.schema.json` desde `framework-*-kit/`.
- `chat_persistence.py`: guardado de historial en `chat_messages` y actualización de estado de propuestas.
- `progress.py`: `progress_message()` para eventos de progreso en streaming de chat y propagación.

## Reglas
- Las respuestas de chat pueden sugerir propuestas sin mutar `documents` hasta confirmación explícita del usuario.
- Toda consulta o mutación de mensajes valida pertenencia de proyecto (`owner_id`).
