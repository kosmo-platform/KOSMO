# Kit de Fase de Roadmap de Arquitectura

Este paquete define y estandariza la fase `roadmap` del framework SDD (Spec-Driven Design). Su objetivo principal es analizar el documento de descubrimiento del producto (`brief`), evaluar la complejidad del sistema y diseñar un **Plan Maestro (Roadmap)** de arquitectura mediante descomposición modular por dominio (*Domain-Driven Design* / *Vertical Slices*).

---

## Propósito

El agente de Roadmap actúa como un **Arquitecto de Software Principal** que:
1. Analiza el *Brief* de descubrimiento del producto sin suponer plantillas fijas.
2. Identifica los dominios funcionales clave del sistema y los divide en **Módulos (Specs)** autónomos e incrementales.
3. Establece una jerarquía de dependencias acíclica (DAG) donde los módulos avanzados solo dependen de módulos previos autoritativos.
4. Define interacciones de usuario de alto nivel específicas del dominio para cada módulo.
5. Produce tanto una representación humana en Markdown (`roadmap.md`) como una representación semántica consumible por máquinas (`roadmap.json`).

---

## Artefactos Producidos por el Kit

| Artefacto | Consumidor | Propósito |
|---|---|---|
| `roadmap.md` | Revisor Humano, Agente de Specs | Plan Maestro con arquitectura, descomposición modular, árbol de dependencias, interacciones y riesgos. |
| `roadmap.json` | Validador de Esquema, Extractor de Specs | Estructura JSON semántica y tipada de los módulos y dependencias. |
| `roadmap-review.json` | UI SSE y Auditoría | Resultado de la rúbrica de evaluación de arquitectura y brechas detectadas. |

---

## Flujo de Secuencia

```mermaid
sequenceDiagram
    participant UI as Frontend Workspace
    participant API as Backend Service
    participant RA as Roadmap Agent (Software Architect)
    participant DB as Supabase / DB
    participant RM as Rubric Middleware

    UI->>API: POST run_roadmap_agent
    API->>RA: Execute Roadmap Agent
    RA->>DB: read_full_brief()
    RA->>RA: Analyze domain, design vertical slices & DAG dependencies
    RA->>DB: save_roadmap(markdown)
    RA->>RM: Evaluate Roadmap Rubric
    alt Passed
        RM-->>API: Roadmap APPROVED
        API-->>UI: Complete Roadmap Event
    else Needs Revision (Max 3 attempts)
        RM->>RA: Repair reported gaps in modules or DAG
    end
```

---

## Contenido del Kit

- `schemas/`:
  - `roadmap.schema.json`: Esquema estricto JSON Schema Draft 2020-12 para validación del mapa de arquitectura.
  - `roadmap-review-event.schema.json`: Eventos SSE para transmisión del ciclo de evaluación.
- `templates/`:
  - `roadmap.md`: Plantilla en Markdown enriquecida con arquitectura del sistema y matriz de módulos.
- `prompts/`:
  - `roadmap-system.md`: Prompt de sistema para el agente de roadmap.
- `rubrics/`:
  - `roadmap-rubric.md`: Criterios deterministas de rúbrica (cobertura de capacidades, ausencia de dependencias circulares, especificidad de dominio).
- `implementation/`:
  - `agent-tools.md`, `orchestration.md`, `persistence.md`: Guías técnicas de integración.
