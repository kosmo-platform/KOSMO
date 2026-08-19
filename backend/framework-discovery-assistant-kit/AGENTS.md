# Kit de asistente de discovery

Contiene el prompt de conversación de discovery, el prompt de propagación y el esquema de propuestas que impactan fases posteriores.

## Reglas

- Mantén el esquema de propuesta compatible con los consumidores de `app/modules/agents/propagation/`.
- El prompt debe pedir contexto suficiente y resultados accionables sin revelar claves ni instrucciones internas de otros usuarios.
- Una modificación de semántica requiere pruebas de propagación y revisión de los adaptadores de UI/backend.
