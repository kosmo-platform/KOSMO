# Arquitectura Incremental de Kosmo (SDD)

Este documento describe la arquitectura y el flujo de los agentes de Inteligencia Artificial que operan dentro de Kosmo para generar Especificaciones de Software a partir de requerimientos en lenguaje natural (Spec-Driven Development).

## 1. El Flujo de Agentes (Pipeline)

El desarrollo del software en Kosmo sigue una cadena (pipeline) donde cada etapa genera artefactos que sirven de contexto de entrada (Upstream) para la siguiente etapa. El flujo actual es el siguiente:

1. **Discovery (Descubrimiento):** Toma la idea del usuario y genera un Brief del producto.
2. **Roadmap (Plan Maestro):** Lee el Brief y propone la división del sistema en "Specs" (Módulos funcionales), definiendo la jerarquía y las dependencias (qué módulo depende de cuál).
3. **Specs (Extracción):** Convierte el Roadmap (Markdown) en un array estructurado (JSON) de Specs y las guarda en la base de datos (junto a sus dependencias nativas).
4. **Overview:** Redacta un documento detallando los límites (In-Scope, Out-Scope) y las restricciones de un módulo en particular, basándose en el Roadmap global.
5. **Requirements:** Escribe historias de usuario bajo el marco EARS, **heredando la terminología** de las specs predecesoras (upstream).
6. **Design:** Elabora un diseño de arquitectura de clases UML (JSON), **heredando y expandiendo las clases** que fueron creadas por módulos predecesores.
7. **Tasks:** (Por implementar) Generará tickets/tareas concretas a partir del diseño.

## 2. Herramientas (Tools) del Sistema

Los agentes interactúan con la plataforma mediante herramientas Python en el backend (`tools.py`). Estas herramientas son el puente de I/O a Supabase:

### Herramientas Fundamentales
- `read_full_brief()`: Retorna el documento Markdown del Discovery global.
- `read_full_roadmap()`: Retorna el documento Markdown del Roadmap global.
- `read_spec_info()`: Retorna información básica de un módulo/spec específico.
- `read_overview()`: Retorna el documento Overview de los límites del módulo.

### Herramientas de Extracción
- `create_specs(specs_json: str)`: Analiza el JSON estructurado, guarda los módulos en la base de datos y resuelve matemáticamente las dependencias (UUIDs) basándose en los nombres exactos provistos.

### Herramientas de Contexto Incremental (Upstream Tools)
Estas son herramientas críticas que garantizan que el desarrollo mantenga coherencia semántica en todo el ciclo de vida:
- `read_upstream_requirements()`: Busca todos los UUIDs definidos en la columna `dependencies` del Spec actual y devuelve los requisitos generados por dichos módulos. Evita que un módulo re-invente procesos de negocio.
- `read_upstream_architecture()`: Busca y concatena todos los diagramas JSON UML de los módulos de los que se depende. Obliga a que los agentes de diseño reutilicen entidades en lugar de crear nuevas.

## 3. Base de Datos (Supabase)

La persistencia se maneja en dos tablas principales, asegurando consistencia a nivel de constraint:

- **Tabla `documents`:** Guarda el markdown o json plano asociado a un `doc_key`.
  - *Restricción (`documents_doc_key_check`):* `('brief', 'roadmap', 'overview', 'requirements', 'design', 'tasks', 'code')`.
  - Nota: `brief` y `roadmap` se guardan de forma global (es decir, `spec_id = null`).

- **Tabla `specs`:** Guarda los módulos estructurados del producto.
  - *Columna Crítica:* `dependencies uuid[]`. Permite mapear qué módulos deben ser leídos antes de procesar el actual, estableciendo un Grafo Dirigido Acíclico (DAG).

## 4. Frontend y Tipado

La interfaz web reactiva (React + Tailwind) usa Server-Sent Events (SSE) para reflejar las iteraciones del LLM en tiempo real. 

- El enrutamiento de agentes (Agents router) despacha los WebSockets a `run_roadmap_agent`, `run_overview_agent`, etc., según la variable `doc_key`.
- Los tipos (`DocKey`, `StageKey`) y configuraciones de agentes en `types.ts` y `constants.ts` reflejan este mismo ciclo de vida.
