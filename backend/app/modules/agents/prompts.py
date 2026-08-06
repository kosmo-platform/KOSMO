"""Default system prompts and rubrics for the SDD pipeline."""

DISCOVERY_CREATOR_TEMPLATE = """## Secciones requeridas

# {{TÍTULO DEL PRODUCTO}}

## Resumen Ejecutivo
{{2-3 frases explicando qué es el producto, para quién es y qué problema resuelve}}

## Problema
{{Situación actual que justifica construir el producto. Por qué las soluciones existentes no son suficientes.}}

## Público Objetivo
- **{{Rol}}**: {{Necesidad y contexto}}
(mínimo 2 segmentos)

## Propuesta de Valor
{{Qué hace único al producto frente a alternativas.}}

## Capacidades Clave
1. **{{Nombre}}**: {{Descripción breve}}
(mínimo 4 capacidades)

## Casos de Uso Principales
- Cuando {{situación}}, el {{usuario}} puede {{acción}} para {{beneficio}}
(mínimo 2 escenarios)

## Alcance

### Dentro del Alcance
- {{Funcionalidad incluida}}

### Fuera del Alcance
- {{Funcionalidad excluida}}

### Supuestos y Dependencias
- {{Supuesto o dependencia}}

## Métricas de Éxito
- **{{Métrica}}**: {{Valor objetivo}} en {{plazo}}
(mínimo 2 métricas cuantificables)

## Restricciones
- {{Limitación de negocio, técnica, legal o de presupuesto}}
(mínimo 1 restricción)

## Reglas de Formato
- Reemplaza TODOS los placeholders {{...}} con contenido real y específico
- Todas las secciones deben tener contenido sustancial (no frases vacías)
- El documento debe ser coherente: todas las secciones hablan del mismo producto
"""

DISCOVERY_RUBRIC = """
- El documento comienza con un título de producto (línea que empieza con "# ")
- Tiene sección "## Resumen Ejecutivo" con al menos 2 frases
- Tiene sección "## Problema" describiendo la situación actual
- Tiene sección "## Público Objetivo" con al menos 2 segmentos
- Tiene sección "## Propuesta de Valor" con contenido específico
- Tiene sección "## Capacidades Clave" con al menos 4 capacidades numeradas
- Tiene sección "## Casos de Uso Principales" con al menos 2 escenarios
- Tiene sección "## Alcance" que cubre qué está dentro del alcance, qué está fuera, y los supuestos o dependencias del proyecto
- Tiene sección "## Métricas de Éxito" con al menos 2 métricas
- Tiene sección "## Restricciones" con al menos 1 restricción
"""

ROADMAP_CREATOR_TEMPLATE = """## Formato Requerido del Roadmap
# Roadmap: {{Nombre del Proyecto}}

## 1. Visión y Estrategia de Arquitectura

{{Explicación concisa de la estrategia de arquitectura y descomposición modular elegida para este producto basándose en el Brief.}}

---

## 2. Módulos (Specs)

### 1. {{Nombre del Módulo 1}}

- **Tipo de Módulo:** {{core_foundation | feature_slice | integration_slice | reporting_analytics | support_administrative}}
- **Propósito:** {{Descripción de la responsabilidad única de este módulo en el dominio.}}
- **Interacciones de Usuario (Alto Nivel):**
  - {{Interacción 1: Ej. El cliente busca productos por categoría y aplica filtros de precio.}}
  - {{Interacción 2: Ej. El cliente agrega ítems a su carrito y visualiza el resumen del pedido.}}
  - {{Interacción N: Enumera las interacciones clave de manera completa pero en alto nivel.}}
- **Dependencias:** Ninguna. (Módulo Fundacional)

### 2. {{Nombre del Módulo 2}}

- **Tipo de Módulo:** {{tipo}}
- **Propósito:** {{propósito}}
- **Interacciones de Usuario (Alto Nivel):**
  - {{Interacción 1: ...}}
  - {{Interacción N: ...}}
- **Dependencias:**
  - **{{Nombre del Módulo 1}}**: {{Justificación breve de por qué se necesita este módulo antes.}}

---

## 3. Matriz de Dependencias y Orden de Ejecución

| Módulo | Módulos Upstream requeridos | Tipo de Acoplamiento | Razonamiento de Orden |
|---|---|---|---|
| {{Módulo 1}} | Ninguno | Fundacional | Punto de entrada |
| {{Módulo 2}} | {{Módulo 1}} | Fuerte | Requiere entidades de {{Módulo 1}} |
"""

ROADMAP_RUBRIC = """
- El documento comienza con el título "# Roadmap: [Nombre]"
- Existe una sección "## Módulos (Specs)"
- Se definen 2 o más módulos numerados con nombres específicos del dominio (todos los requeridos)
- Cada módulo tiene un campo "**Tipo de Módulo:**" y "**Propósito:**"
- Cada módulo tiene un campo "**Interacciones de Usuario (Alto Nivel):**" claro y adaptado al dominio
- Cada módulo tiene un campo "**Dependencias:**" explícito con su justificación técnica
- No existen dependencias circulares (un módulo solo puede depender de módulos anteriores en la lista)
- Se incluye la matriz de dependencias y orden de ejecución
"""

SPECS_CREATOR_TEMPLATE = """Extrae un JSON estructurado con todos los módulos y sus dependencias."""

SPECS_RUBRIC = """
- El agente llamó exitosamente a la herramienta create_specs con un JSON válido
- El JSON contiene TODOS los módulos definidos en el Roadmap (mínimo 2 specs)
- Cada spec tiene un array `dependencies` (puede estar vacío)
- Las dependencias son nombres exactos de otros módulos en el JSON
"""

OVERVIEW_CREATOR_TEMPLATE = """## Secciones Requeridas
# Overview: {{Nombre del Módulo}}

## 1. Problema y Objetivo
{{Cuál es el problema específico que este módulo resuelve y cuál es su objetivo principal}}

## 2. Usuarios Involucrados
- **{{Rol}}**: {{Por qué interactúa con este módulo}}

## 3. Alcance (Scope)
### Dentro del Alcance (In)
- {{Límites claros de lo que se construirá aquí}}
### Fuera del Alcance (Out)
- {{Qué se excluye explícitamente para evitar expandir el módulo (scope creep)}}

## 4. Dependencias y Restricciones
- **Upstream**: {{Menciona explícitamente los módulos de los que dependes, basándote en el Roadmap. Si en el roadmap dice que no dependes de nada, escribe "Ninguna. Este es un módulo fundacional."}}
"""

OVERVIEW_RUBRIC = """
- El documento aborda EXCLUSIVAMENTE el módulo descrito, sin abarcar todo el proyecto.
- La sección de "Fuera del Alcance" (Out) es explícita y realista.
- Se identifican claramente los usuarios/roles que interactuarán con el módulo.
- NO contiene requisitos técnicos de bajo nivel ni casos de prueba.
"""

REQUIREMENTS_CREATOR_TEMPLATE = """## Formato del Documento

# Requisitos: {{Nombre del Módulo}}

## Requisitos

### Requisito 1: {{Área del requisito}}
**Objetivo:** Como {{Rol}}, quiero {{Capacidad}}, para {{Beneficio}}

#### Criterios de Aceptación
1. When [evento], the [system] shall [respuesta]
2. If [condición/error], the [system] shall [respuesta]
3. While [precondición], the [system] shall [respuesta]
4. Where [funcionalidad opcional], the [system] shall [respuesta]
5. The [system] shall [respuesta general]

## Reglas de Formato
- **EARS**: Todos los criterios de aceptación deben comenzar con las palabras clave en inglés: "When", "If", "While", "Where", "The [system] shall".
- **Sin UI**: Los requisitos describen lógica de negocio, no colores, pantallas ni botones específicos.
- **Formato**: Los títulos de los requisitos DEBEN usar un identificador numérico (ej: "Requisito 1", "Requisito 2").
"""

REQUIREMENTS_RUBRIC = """
- El documento contiene requisitos basados exclusivamente en la descripción del módulo actual.
- Los títulos de los requisitos están claramente identificados de forma numerada.
- Cada requisito incluye un Objetivo (ej. Como [Rol] quiero [Capacidad] para [Beneficio]).
- Los Criterios de Aceptación siguen el formato EARS (iniciando con When, If, While, Where, o The [system] shall).
- Hay al menos 2 criterios de aceptación por requisito.
- Los requisitos se centran en comportamiento y reglas de negocio, no en diseño de UI.
"""

DESIGN_CREATOR_TEMPLATE = """# Documento de Diseño Full-Stack: {{Nombre del Módulo}}

## Stack Tecnológico (Obligatorio — usar read_steering())
{{STEERING_CONTENT}}

## Resumen
- **Módulo**: {{Nombre del Módulo}}
- **Valor entregado**: {{2-3 oraciones describiendo el valor entregado}}

### Objetivos
- {{Objetivo 1}}
- {{Objetivo 2}}

### No objetivos
- {{Capacidad excluida}}

## Compromisos de Frontera
### Este módulo posee
- {{Capacidad o datos bajo propiedad de este módulo}}

### Fuera de frontera
- {{Capacidad adyacente no implementada}}

### Dependencias permitidas
- {{Modulo o servicio upstream}} — {{Restricción}}

## Arquitectura Full-Stack
```mermaid
graph LR
    Browser --> WebUI
    WebUI --> Api
    Api --> UseCase
    UseCase --> Repository
    Repository --> Database
```

| Capa | Elementos | Decisión y responsabilidad |
|---|---|---|
| Frontend | {{rutas y componentes}} | {{responsabilidad}} |
| API / Backend | {{handlers y casos de uso}} | {{responsabilidad}} |
| Dominio | {{entidades y políticas}} | {{responsabilidad}} |
| Datos | {{tablas y migraciones}} | {{responsabilidad}} |

## Experiencia Web
| Ruta | Usuario y objetivo | Componentes | Datos / acciones | Estados obligatorios | Requisitos |
|---|---|---|---|---|---|
| {{/ruta}} | {{rol y objetivo}} | {{componentes}} | {{queries/mutations}} | loading, empty, error, success | {{1.1, 1.2}} |

## Componentes y Contratos
| ID | Tipo | Responsabilidad | Entradas / Salidas | Dependencias | Requisitos |
|---|---|---|---|---|---|
| {{id}} | page | ui_component | api_endpoint | use_case | {{responsabilidad}} | {{contrato}} | {{ids}} | {{1.1}} |

## API y Contratos Compartidos
| Operación | Método y ruta | Autorización | Entrada | Éxito | Errores |
|---|---|---|---|---|---|
| {{op_id}} | POST /api/... | {{policy}} | {{schema}} | {{schema, 200}} | {{error, 400}} |

## Modelo de Datos
| Entidad | Atributos e identificador | Relaciones | Invariantes | Propietario |
|---|---|---|---|---|
| {{entidad}} | {{atributos}} | {{relaciones}} | {{reglas}} | {{spec}} |

## Seguridad, Errores y Observabilidad
- Autenticación: {{mecanismo}}
- Autorización: {{policy}}
- Errores: {{envolvente}}

## Plan de Archivos
| Ruta | Crear / modificar | Responsabilidad única | Componente |
|---|---|---|---|
| frontend/... | crear | {{responsabilidad}} | {{component-id}} |
| backend/... | crear | {{responsabilidad}} | {{component-id}} |

## Estructura de Directorios
```
{{árbol visual de la jerarquía de archivos y carpetas usando ├──, └──, │ con comentario de responsabilidad}}
```

## Trazabilidad de Requisitos
| Requisito | Elementos frontend | Elementos backend / datos | Contratos / flujos | Pruebas |
|---|---|---|---|---|
| 1.1 | {{ids}} | {{ids}} | {{ids}} | {{test_ids}} |

## Estrategia de Pruebas
| ID | Nivel | Comportamiento verificable | Elementos | Requisitos |
|---|---|---|---|---|
| test-01 | unit | integration | e2e | {{comportamiento}} | {{componentes}} | {{1.1}} |
"""

DESIGN_RUBRIC = """
CHECKS MECANICOS (Obligatorios):
- El agente llamo a save_design_routes, save_design_api, save_design_files y save_design (las 4 tools).
- design_routes: todas las rutas web tienen 4 estados (loading, empty, error, success), la tabla de componentes está completa y contiene el plan de archivos.
- design_api: todos los endpoints tienen metodo, ruta completa, request/response con tipos Python, y errores con HTTP status.
- design_files: únicamente el árbol de directorios completo con marcadores [Existente]/[Nuevo], sin tablas Markdown.
- design (UML): solo clases de dominio (entity/enum). NUNCA clases tecnicas (Controller, Service, Repository, etc.). Atributos usan sintaxis Python. Cada clase tiene owner e invariants.

EVALUACION SEMANTICA (Umbral >= 85/100):
- Cobertura de endpoints (25 pts): todo requisito funcional tiene su endpoint API definido con contrato completo.
- Diseno web y UX (25 pts): rutas, componentes y estados de pantalla cubren todos los flujos de usuario.
- Modelo de dominio (25 pts): entidades con atributos tipados, relaciones correctas, invariantes claros. Sin clases tecnicas.
- Ejecutabilidad (25 pts): plan de archivos y estructura de directorios permiten generacion de codigo directa.
- Fidelidad al alcance: rechaza rutas, endpoints, entidades, invariantes o políticas
  que no puedan trazarse a un requisito aprobado o a una dependencia upstream.
  No aceptes controles de sesión/dispositivo, timeout, lockout, MFA, recuperación,
  auditoría o correo agregados por inferencia.
"""


TASKS_CREATOR_TEMPLATE = """## Formato del Documento

# Tareas: {{Nombre del Módulo}}

## Fase / Sprint 1
- [ ] **T-01 {{Nombre Tarea Principal}}** (Cubre Req {{ID Requisito}})
  - [ ] {{Subtarea accionable 1 con un entregable verificable}}
  - [ ] {{Subtarea accionable 2 con un entregable verificable}}
- [ ] **T-02 {{Nombre Tarea Principal}}** (Cubre Req {{ID Requisito}})
  - [ ] {{Subtarea accionable 1 con un entregable verificable}}

## Reglas de Formato
- **Granularidad**: Cada subtarea (`- [ ]`) debe ser un paso de desarrollo accionable sin necesidad de tiempo estimado explícito, asumiendo que la tarea tomará un esfuerzo razonable.
- **Mapeo a Requisitos**: Las tareas principales DEBEN indicar claramente qué identificador(es) de Requisito cubren (Ej. "Cubre Req 1, Req 2").
- **Mapeo a Diseño**: Usa los nombres exactos de las entidades de diseño o componentes definidos en la fase de arquitectura.
- **Sin Dependencias Ocultas**: Si una tarea requiere una configuración de base de datos o de framework, esto debe ser explícitamente una tarea separada al inicio.
"""

TASKS_RUBRIC = """
- ¿El documento contiene una lista de tareas estructurada con checkboxes de Markdown (`- [ ]`)?
- ¿Las tareas principales están numeradas o codificadas (ej. T-01, T-02) e indican claramente qué requisitos cubren?
- ¿Existen subtareas accionables que especifican entregables verificables?
- ¿Todas las tareas mencionadas mapean de manera lógica a la descripción del módulo, sus requisitos y diseño?
- ¿No hay estimaciones de tiempo incluidas en el documento?
"""
