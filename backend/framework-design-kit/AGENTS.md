# Kit de diseño full-stack

Este kit define el contrato de la fase `design`: convierte decisiones de producto previas en diseño vertical de UI, API, dominio, persistencia, seguridad, observabilidad y pruebas.

## Activos

- `templates/`: forma humana de `design.md` y evidencia `research.md`.
- `schemas/`: contratos JSON de diseño y eventos de revisión.
- `rubrics/`: criterios de aceptación y revisión.
- `prompts/`: instrucciones de sistema.
- `implementation/`: integración, herramientas y persistencia esperadas.

## Reglas

- El diseño legible y el diseño JSON deben compartir identificadores, componentes, contratos y trazabilidad.
- Toda spec que tenga interacción debe describir frontend y backend; evita diseños de una sola capa.
- Las ambigüedades de requisitos bloquean y se aclaran; las brechas de diseño pueden repararse de forma acotada.
- Este kit es una fuente de contrato. Antes de cambiarlo, identifica consumidores de runtime, validadores y UI SSE; no asumas que toda ruta descrita está registrada en el checkout actual.
