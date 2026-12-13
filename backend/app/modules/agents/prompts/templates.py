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

### Incluye
- {{Funcionalidad incluida}}

### Excluye
- {{Funcionalidad excluida}}

### Supuestos y Dependencias
- {{Supuesto o dependencia}}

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
- Tiene sección "## Alcance" con subsecciones Incluye, Excluye y Supuestos y Dependencias
- Tiene sección "## Restricciones" con al menos 1 restricción
- Se mantiene a nivel estratégico de Discovery Brief de producto (sin derivar en especificaciones detalladas tipo RF/RNF, historias de usuario con criterios de aceptación, modelo de datos, reglas de negocio o matriz de trazabilidad)
"""

ROADMAP_CREATOR_TEMPLATE = """## Formato Requerido del Roadmap
# Roadmap: {{Nombre del Proyecto}}

## 1. Visión General de la Solución

{{Explicación concisa sobre el propósito del sistema, cómo resuelve las necesidades del negocio y la estrategia de descomposición en áreas de valor basándose en el Brief.}}

---

## 2. Áreas Funcionales del Sistema (Specs)

### 1. {{Nombre del Área Funcional 1}}

- **Propósito:** {{Descripción del objetivo operativo y la responsabilidad única de esta área en el negocio.}}
- **Usuarios Clave:** {{Roles o actores que interactúan con esta área.}}
- **Flujos de Trabajo Principales:**
  - {{Flujo 1: Ej. El cliente registra sus datos básicos y preferencias de contacto.}}
  - {{Flujo 2: Ej. El personal valida y activa la cuenta del cliente.}}
  - {{Flujo N: Enumera las acciones clave de manera completa en lenguaje de negocio.}}
- **Dependencias:** Ninguna (Área Fundacional de partida).

### 2. {{Nombre del Área Funcional 2}}

- **Propósito:** {{propósito}}
- **Usuarios Clave:** {{usuarios}}
- **Flujos de Trabajo Principales:**
  - {{Flujo 1: ...}}
  - {{Flujo N: ...}}
- **Dependencias:**
  - **{{Nombre del Área 1}}**: {{Justificación de negocio de por qué se necesita esta área previa.}}

---

## 3. Secuencia de Hitos de Implementación

| Área Funcional | Áreas Previas Requeridas | Justificación de Negocio |
|---|---|---|
| {{Área 1}} | Ninguna | Área fundacional y base de partida |
| {{Área 2}} | {{Área 1}} | Requiere los registros generados en {{Área 1}} |
"""

ROADMAP_RUBRIC = """
- El documento comienza con el título "# Roadmap: [Nombre]"
- Existe una sección "## 2. Áreas Funcionales del Sistema (Specs)" o "## 2. Áreas Funcionales"
- Se definen 2 o más áreas funcionales numeradas con granularidad equilibrada y proporcional al Discovery Brief (habitualmente 3 a 7 áreas cohesionadas; sin sobrecargar el Área 1 con múltiples dominios inconexos ni fragmentar catálogos triviales en micro-áreas)
- Cada área tiene fronteras claras de responsabilidad y cubre en conjunto todas las capacidades clave y casos de uso del Discovery Brief sin solapamientos ambiguos ni vacíos
- Cada área representa un incremento operativo utilizable de extremo a extremo y cuenta con "**Propósito:**", "**Usuarios Clave:**" y "**Flujos de Trabajo Principales:**" claros y adaptados al dominio
- Cada área tiene un campo "**Dependencias:**" explícito con su justificación de negocio (pudiendo depender de una o varias áreas previas cuando el flujo lo requiera)
- No existen dependencias circulares ni hacia adelante (un área solo puede depender de áreas numeradas antes en la lista)
- Se incluye la tabla completa de secuencia de hitos de implementación en la sección 3
"""

SPECS_CREATOR_TEMPLATE = """Extrae un JSON estructurado con todos los módulos y sus dependencias."""

SPECS_RUBRIC = """
- Se extrajo exitosamente un array JSON válido con los módulos del Roadmap
- El JSON contiene TODOS los módulos definidos en el Roadmap (mínimo 2 specs)
- Cada spec tiene un array `dependencies` (puede estar vacío)
- Las dependencias son nombres exactos de otros módulos en el JSON
"""

OVERVIEW_CREATOR_TEMPLATE = """## Secciones Requeridas
# Overview: {{Nombre del Módulo}}

## 1. Problema
{{Cuál es el problema específico que este módulo resuelve}}

## 2. Objetivo
{{Cuál es el objetivo principal y el valor de negocio que aporta este módulo}}

## 3. Usuarios Involucrados
- **{{Rol}}**: {{Por qué interactúa con este módulo}}

## 4. Alcance
### Incluye
- {{Límites claros de lo que se construirá aquí}}
### Excluye
- {{Qué se excluye explícitamente para evitar expandir el módulo}}

## 5. Dependencias y Restricciones
- **Upstream**: {{Menciona explícitamente los módulos de los que dependes, basándote en el Roadmap. Si en el roadmap dice que no dependes de nada, escribe "Ninguna. Este es un módulo fundacional."}}
"""

OVERVIEW_RUBRIC = """
- El documento aborda EXCLUSIVAMENTE el módulo descrito, sin abarcar todo el proyecto.
- Separa claramente las secciones de Problema y Objetivo.
- La sección "Excluye" dentro de Alcance es explícita y realista.
- Se identifican claramente los usuarios/roles que interactuarán con el módulo.
- NO contiene requisitos técnicos de bajo nivel ni casos de prueba.
"""

REQUIREMENTS_CREATOR_TEMPLATE = """## Formato del Documento

# Requisitos: {{Nombre del Módulo}}

## Requisitos

### Requisito 1: {{Área del requisito}}
Como {{Rol}}, quiero {{Capacidad}}, para {{Beneficio}}.

#### Funcionalidades
1. Cuando [evento o acción con datos concretos], el sistema debe [respuesta concreta].
2. Si [condición de error o validación], el sistema debe [respuesta o mensaje esperado].
3. Mientras [precondición o estado], el sistema debe [comportamiento esperado].
4. Como regla general, el sistema debe [respuesta general verificable].

## Reglas de Formato
- **Idioma limpio**: Redacta todo el documento estrictamente en el idioma configurado del proyecto. En español usa conectores naturales ("Cuando...", "Si...", "Mientras...", "El sistema debe..."); NUNCA dejes palabras clave en inglés como "When", "If", "While", "Where", "shall" o "Given/When/Then".
- **Sin etiqueta Objetivo**: Integra la historia de usuario directamente debajo del encabezado `### Requisito N: ...`, sin agregar `**Objetivo:**` ni `#### Criterios de Aceptación`. Usa siempre `#### Funcionalidades` (`#### Features` en inglés).
- **Sin UI**: Los requisitos describen lógica de negocio, no colores, pantallas ni botones específicos.
- **Formato**: Los títulos de los requisitos DEBEN usar un identificador numérico (ej: "Requisito 1", "Requisito 2").
"""

REQUIREMENTS_RUBRIC = """
- El documento contiene requisitos basados exclusivamente en la descripción del módulo actual.
- Los títulos de los requisitos están claramente identificados de forma numerada (ej. "Requisito 1", "Requisito 2").
- Cada requisito integra la historia de usuario directamente bajo el título (Como [Rol], quiero [Capacidad], para [Beneficio]) sin etiqueta "Objetivo" aparte.
- Cada requisito agrupa sus reglas verificables bajo "#### Funcionalidades" (o "#### Features" en inglés) con al menos 2 funcionalidades numeradas.
- Todo el texto (incluidos conectores condicionales y reglas) está redactado en el idioma del proyecto, sin mezclar palabras en inglés (When/If/While/Where/shall/Given/Then) en documentos en español.
- Los requisitos se centran en comportamiento y reglas de negocio, no en diseño de UI.
"""

DESIGN_CREATOR_TEMPLATE = """# Documento de Diseño Full-Stack: {{Nombre del Módulo}}

## Stack Tecnológico (Steering)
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
- Se generaron y persistieron correctamente ambos artefactos técnicos (design_files y design).
- design_files: únicamente el árbol de directorios completo con marcadores [Existente]/[Nuevo], sin tablas Markdown.
- design (Software Class Diagram): incluye clases de dominio y clases técnicas (Services, Repositories, Routers, etc.). Atributos y métodos usan sintaxis Python. Cada clase tiene owner e invariants.

EVALUACION SEMANTICA (Umbral >= 85/100):
- Arquitectura de Software y Clases (40 pts): servicios, controladores y entidades modelan adecuadamente las responsabilidades del módulo con métodos y tipos Python claros.
- Estructura de Directorios (30 pts): árbol de archivos limpio, coherente y modular que permite generación de código directa.
- Cobertura de Requisitos (30 pts): todo requisito funcional tiene sus clases o servicios de soporte representados.
- Fidelidad al alcance: rechaza entidades, servicios o políticas que no puedan trazarse a un requisito aprobado o a una dependencia upstream.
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
- ¿El plan de tareas inicia directamente con '# Plan de Tareas: [Nombre del Módulo]' y está organizado en las 4 fases lógicas (infraestructura/modelos, esquemas/endpoints, interfaz React y pruebas)?
- ¿Cada tarea usa el encabezado `### TASK-[Número]: [Título]` y declara explícitamente Requisito Satisfecho (`REQ-XX`), Archivo exacto bajo `src/`, Capa, Descripción, Criterio de Aceptación y Dependencias?
- ¿Cada requisito aprobado del módulo queda trazado a al menos una tarea y una prueba verificable sin inventar rutas heredadas ni wrappers de compatibilidad?
- ¿El plan omite estimaciones de tiempo, código fuente completo de aplicación y comandos que dejen servidores en segundo plano?
"""
