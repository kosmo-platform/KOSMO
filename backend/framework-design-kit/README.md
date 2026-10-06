# Kit de Fase de Diseño Full-Stack

Este paquete adapta la fase `design` del framework Kiro a una plataforma que genera **aplicaciones web completas**: frontend, API/backend, dominio, persistencia, seguridad, observabilidad y pruebas. No sustituye los artefactos previos (`brief`, `roadmap`, `spec`, `overview` y `requirements`); convierte sus decisiones funcionales en un contrato técnico ejecutable.

## Artefactos que debe producir el agente

| Artefacto | Consumidor | Propósito |
|---|---|---|
| `design.md` | persona revisora, agente de tareas | Decisiones, límites, diagramas Mermaid y trazabilidad legible. |
| `design.json` | validadores, generador de tareas e implementación | Arquitectura semántica estricta y consumible por máquinas. |
| `research.md` | futuras iteraciones | Evidencia, alternativas, riesgos y decisiones de adopción. |
| `design-review.json` | UI SSE y auditoría | Resultado de la rúbrica, iteraciones y brechas detectadas. |

`design.md` y `design.json` representan el mismo diseño. El primero no es una fuente informal alternativa: ambos deben compartir IDs, nombres de componentes, contratos y trazabilidad.

## Flujo recomendado

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as Agent API
    participant DA as Design Agent
    participant DB as PostgreSQL
    participant RM as Rubric Middleware

    UI->>API: POST generate stream design
    API->>DA: run design agent
    DA->>DB: read spec overview requirements upstream architecture
    DA->>DA: create design markdown and semantic JSON
    DA->>DB: save draft artifacts
    DA->>RM: evaluate rubric
    RM-->>API: SSE iteration result
    alt Needs repair and attempts remain
        RM->>DA: repair only reported gaps
    else Passed
        DA->>DB: save approved generation
        API-->>UI: SSE completed
    end
```

## Diseño mínimo obligatorio para cualquier aplicación web

1. Límites: qué pertenece al módulo y qué queda fuera.
2. Mapa full-stack: pantallas y componentes de UI, rutas API, casos de uso, modelos de dominio y almacenamiento.
3. Contratos: cada endpoint con autenticación, request, response y errores; cada pantalla con sus estados de carga, vacío, éxito y error.
4. Datos: entidades, invariantes, relaciones, índices y migraciones cuando aplique.
5. Seguridad: autenticación, autorización y datos sensibles, siempre explícitos incluso si la respuesta es “no aplica”.
6. Trazabilidad: todo criterio EARS numérico llega a al menos un elemento técnico y una prueba.

## Orden de integración

1. Persistir los cuatro artefactos y sus versiones por `spec_id`.
2. Validar `design.json` con `schemas/design.schema.json` antes de guardarlo como borrador.
3. Ejecutar la rúbrica de `rubrics/design-rubric.md`; devolver sus eventos por SSE.
4. Aprobar únicamente cuando no haya fallos bloqueantes y la puntuación alcance el umbral.
5. Entregar `design.json` al agente de tareas; no pedirle que vuelva a inferir frontend, backend o contratos desde prosa.

## Contenido del paquete

- `templates/`: formatos de salida persistidos.
- `prompts/`: instrucción de sistema del agente de diseño.
- `schemas/`: contrato JSON y modelo de eventos de revisión.
- `rubrics/`: evaluación determinista y criterios LLM.
- `implementation/`: herramientas, orquestación y estrategia de almacenamiento.

## Decisiones adoptadas

- Una **spec es una rebanada vertical**: si el módulo expone interacción de usuario, el diseño debe definir su UI y su backend, no una capa aislada.
- La descripción Markdown es para revisión; el JSON tipado es para automatización posterior.
- El agente usa herramientas de solo lectura salvo `save_design_draft` y `finalize_design`; no puede modificar requisitos.
- La rúbrica distingue errores reparables del documento de ambigüedades reales de requisitos. Solo las primeras se iteran automáticamente.
