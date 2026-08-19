# Kit de roadmap

Este kit define la fase `roadmap`: a partir del brief crea módulos/specs, dependencias acíclicas, interacciones de alto nivel y riesgos de arquitectura.

## Reglas

- Conserva la correspondencia entre `roadmap.md`, el JSON semántico y eventos de revisión.
- Los módulos deben ser rebanadas verticales incrementales y sus dependencias deben formar un DAG.
- Cambios a schemas, prompts, plantillas o rúbricas requieren actualizar consumidores y ejemplos relacionados; no alteres una parte aislada del contrato.
- El máximo de iteraciones/reparaciones y los criterios de aceptación descritos aquí son parte del comportamiento esperado del agente.
