# Kit de Fase de Diseño Full-Stack

Este paquete adapta la fase `design` del framework Kiro a una plataforma que genera **aplicaciones web completas**: frontend, API/backend, dominio, persistencia, seguridad, observabilidad y pruebas. No sustituye los artefactos previos (`brief`, `roadmap`, `spec`, `overview` y `requirements`); convierte sus decisiones funcionales en un contrato técnico ejecutable.

## Artefactos en Runtime Actual vs Diseño Objetivo

> [!NOTE] En el runtime actual de KOSMO (`agents/runners/design_runner.py` y `agents/design_generation.py`), `run_design_agent` se ejecuta en **1 turno** (sin `RubricMiddleware`, sin tool-calling ni `save_design_draft`/`finalize_design`) y persiste `design` (`design.json`) y `design_files` tras evaluación mecánica (`fast_path_evaluators.py`). Del kit se consumen activamente `schemas/design.schema.json` (Apollon UML JSON) y `prompts/design-chat-system.md`.

| Artefacto del Kit | Estado en Runtime Actual | Propósito |
|---|---|---|
| `design` (`design.json`) | Activo (`design_runner.py`) | Modelo de clases UML tipado (validado con `schemas/design.schema.json`). |
| `design_files` | Activo (`design_runner.py`) | Árbol de archivos canónico y contratos por spec. |
| `research.md` / `design-review.json` | Diseño de referencia del kit | Referencia documental para futuras iteraciones con rúbrica externa. |

## Flujo en Runtime Actual vs Flujo Objetivo del Kit

```mermaid
sequenceDiagram
    participant UI as Frontend / Headless Codegen
    participant API as Agent Runner (design_runner.py)
    participant DA as LLM (1-Turn)
    participant FP as Fast-Path Evaluator
    participant DB as PostgreSQL

    UI->>API: run_design_agent (contexto pre-cargado)
    API->>DA: prompt estructurado + design.schema.json
    DA-->>API: design_files + design.json
    API->>FP: fast_path_evaluators (validación mecánica)
    API->>DB: save_phase_document (design, design_files)
    API-->>UI: completo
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

## Decisiones de arquitectura

- Una **spec es una rebanada vertical**: si el módulo expone interacción de usuario, el diseño define su UI y su backend, no una capa aislada.
- En el checkout actual no hay llamadas a herramientas `save_design_draft` ni `finalize_design` desde el LLM; Python persiste determinísticamente ambos artefactos tras validar `design.schema.json`.
