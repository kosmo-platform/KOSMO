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
- **Comparación Semántica**: Compara el contenido modificado (antiguo vs. nuevo) de la fase afectada contra los documentos de las especificaciones downstream.
- **Clasificación de Severidad**: Clasifica el impacto en tres niveles:
  - `NO_IMPACT`: La modificación no altera contratos ni dependencias del módulo downstream.
  - `MINOR_UPDATE`: Ajustes menores de nomenclatura o parámetros que pueden conciliarse sin alterar la arquitectura.
  - `BREAKING_CHANGE`: Ruptura de interfaces, eliminación de entidades o cambios de flujo que requieren regeneración o revisión manual.
- **Generación de Propuestas Estructuradas**: Retorna objetos Pydantic validados con justificación, fragmentos afectados y propuesta. El callback de uso registra `feature="propagation"` y el `ContextVar` de uso se copia a los hilos para no perder telemetría.
- **Aislamiento**: `read_spec_info` y `read_upstream_*` filtran por `project_id`; un `spec_id` ajeno no debe leerse desde agentes.

### 3. `parallel_propagation.py` (Coordinación y Aplicación)
- **Orquestación de la Cascada**: Recibe las decisiones del usuario o del sistema sobre las propuestas de impacto y coordina la actualización en los documentos downstream (`overview`, `requirements`, etc.).
- **Control de Concurrencia**: Limita el número de llamadas simultáneas a los proveedores LLM para evitar bloqueos por límites de tasa (*rate limits*) o consumo excesivo de tokens.
- **Smart Cutoff**: Si un análisis downstream concluye que no hay impacto en un módulo intermedio, detiene la propagación por esa rama del DAG para ahorrar cómputo innecesario.

### 4. `schemas.py` (Contratos de Datos)
- Define los modelos Pydantic del flujo de propagación:
  - `DownstreamImpactRequest`: Parámetros de inicio de análisis.
  - `ImpactAnalysisReport`: Reporte consolidado de impacto con severidad, lista de propuestas y resumen ejecutivo.
  - `ProposedChange`: Detalle atómico de cambio propuesto (documento, sección, texto propuesto, justificación).

---

## Reglas de Implementación

1. **Persistencia Basada en SQLAlchemy ORM**: Toda lectura de dependencias y documentos se realiza a través de sesiones de SQLAlchemy (`get_sync_session()`).
2. **Dirección Estricta del DAG**: La propagación fluye exclusivamente de padres a hijos (upstream ➔ downstream). Nunca modifiques especificaciones upstream o no relacionadas.
3. **No Declarar Estados Aplicados sin Persistencia**: Una propuesta solo se considera aplicada cuando ha sido escrita en la base de datos `documents`; no infieras estado aplicado únicamente a partir del contexto del chat.
4. **Respeto a los Tests Existentes**: Los algoritmos y esquemas de este paquete están cubiertos por `tests/test_cascade_propagation.py` y `tests/test_discovery_propagation.py`. Todo cambio debe pasar el 100% de esta suite.
