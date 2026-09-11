# `agents/propagation` — impacto entre especificaciones

## Responsabilidad

Estos módulos encuentran specs downstream, analizan propuestas con LLM y coordinan propagación paralela. Sus esquemas establecen el contrato de propuestas que llega a las fases afectadas.

## Reglas

- La recuperación de contexto downstream y dependencias entre módulos se realiza mediante **SQLAlchemy ORM** (`get_sync_session()` y entidades `Project`, `Document`, `Spec`).
- La dirección de propagación sigue las dependencias de specs; evita ciclos y no alteres specs no relacionadas.
- Preserva propuesta, justificación, trazabilidad y estado de aplicación. No declares aplicado algo deducido únicamente de chat.
- Limita concurrencia, reintentos y contexto que envías al LLM; una modificación amplia no debe multiplicar llamadas sin control.
- Mantén tests de cascada y descubrimiento actualizados cuando cambies el algoritmo, esquema o semántica de impacto.
- Emplea logging estructurado mediante `logger` para registrar errores de conexión o propagación.
