# `app/modules/agents/propagation` — Análisis y Propagación de Impacto Downstream

## Responsabilidad y Propósito

Este paquete analiza los efectos colaterales de modificaciones realizadas en fases tempranas o intermedias (como cambios en el Discovery Brief o en los requisitos/diseño de una especificación) y propaga de forma controlada y asistida por LLM los ajustes necesarios hacia las especificaciones dependientes (*downstream*).

---

## Estructura de Archivos y Componentes

```
app/modules/agents/propagation/
├── AGENTS.md                  # Este documento de arquitectura y reglas
├── downstream_fetcher.py      # Recolección del Grafo Dirigido Acíclico (DAG) y artefactos downstream
├── downstream_analyzer.py     # Evaluación estructurada de impacto asistida por LLM
├── parallel_propagation.py    # Orquestador de flujos de actualización y paralelización
└── schemas.py                 # Contratos de datos Pydantic para propuestas de cambio y trazabilidad
```

---

## Descripción Detallada por Archivo

### 1. `downstream_fetcher.py` (Recorrido del Grafo de Dependencias)
- **Extracción del DAG**: Consulta la tabla relacional `spec_dependencies` de PostgreSQL usando SQLAlchemy para construir el subgrafo de especificaciones afectadas a partir de un nodo raíz modificado (`spec_id`).
- **Orden Topológico**: Ordena los módulos dependientes según su posición y relaciones topológicas para asegurar que los módulos upstream se procesen antes que sus hijos dependientes.
- **Detección y Prevención de Ciclos**: Valida la aciclicidad del grafo para evitar bucles infinitos de propagación.

### 2. `downstream_analyzer.py` (Evaluación de Impacto con LLM)
- **Comparación Semántica**: Compara el contenido modificado (antiguo vs. nuevo) contra documentos downstream (cargando prompts de `framework-*-assistant-kit/prompts/*-propagation-system.md` y usando `document_language.py`, mientras `parallel_propagation.py` reporta progreso vía `chat/progress.py::progress_message`).
- **Clasificación de Severidad**: Clasifica `impact_level` en tres valores literales exactos (`schemas.py:15`):
  - `sin_cambio`: La modificación no altera contratos ni dependencias del módulo downstream.
  - `cambio_menor`: Ajustes menores de nomenclatura o parámetros conciliables sin rehacer la arquitectura.
  - `cambio_mayor`: Ruptura de interfaces, eliminación de entidades o cambios de flujo relevantes.
- **Generación de Propuestas Estructuradas**: Retorna instancias validadas de `DownstreamImpact` con justificación, fragmentos afectados y propuesta. Registra `feature="propagation"` copiando `ContextVar` entre hilos.
- **Aislamiento**: `read_spec_info` y `read_upstream_*` (definidos en `agents/common/persistence_helpers.py`) filtran por `project_id`; un `spec_id` ajeno no debe leerse desde agentes.

### 3. `parallel_propagation.py` (Coordinación y Aplicación)
```mermaid
flowchart TD
    SRC["Cambio en brief/roadmap/spec"] --> FET["downstream_fetcher (DAG topológico)"]
    FET --> ANA["downstream_analyzer (impact_level)"]
    ANA -->|"sin_cambio (Smart Cutoff)"| STOP["Poda rama downstream"]
    ANA -->|"cambio_menor / cambio_mayor"| WAVE["Oleadas DAG controladas (ThreadPool)"]
```
- **Orquestación de la Cascada**: Coordina actualizaciones en documentos downstream (`brief`, `roadmap`, `specs`, `overview`, `requirements`).
- **Control de Concurrencia**: Limita llamadas simultáneas a los LLM para evitar rate limits y exceso de tokens.
- **Smart Cutoff**: Si un nodo downstream resulta `sin_cambio`, detiene la propagación por esa rama del DAG.

### 4. `schemas.py` (Contratos de Datos)
- Define el modelo Pydantic `DownstreamImpact` (`impact_level: Literal["sin_cambio", "cambio_menor", "cambio_mayor"]`, resumen y detalle de propuesta). No existen `DownstreamImpactRequest`, `ImpactAnalysisReport` ni `ProposedChange`.

---

## Reglas de Implementación

1. **Persistencia Basada en SQLAlchemy ORM**: Toda lectura de dependencias y documentos se realiza a través de sesiones de SQLAlchemy (`get_sync_session()`).
2. **Dirección Estricta del DAG**: La propagación fluye exclusivamente de padres a hijos (upstream ➔ downstream). Nunca modifiques especificaciones upstream o no relacionadas.
3. **No Declarar Estados Aplicados sin Persistencia**: Una propuesta solo se considera aplicada cuando ha sido escrita en la base de datos `documents`; no infieras estado aplicado únicamente a partir del contexto del chat.
4. **Respeto a los Tests Existentes**: Los algoritmos y esquemas de este paquete están cubiertos por `tests/test_cascade_propagation.py` y `tests/test_discovery_propagation.py`. Todo cambio debe pasar el 100% de esta suite.
