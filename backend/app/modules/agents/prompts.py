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

## Módulos (Specs)

### 1. {{Nombre del Módulo 1}}
- **Interacciones de Usuario (Alto Nivel):**
  - {{Interacción 1: Ej. El administrador inicia sesión en el panel y visualiza el listado de usuarios.}}
  - {{Interacción 2: Ej. El administrador crea un nuevo usuario asignándole un rol específico.}}
  - {{Interacción N: Enumera TODAS las interacciones clave esperadas de manera completa pero en alto nivel.}}
- **Dependencias:** Ninguna.

### 2. {{Nombre del Módulo 2}}
- **Interacciones de Usuario (Alto Nivel):**
  - {{Interacción 1: ...}}
  - {{Interacción N: ...}}
- **Dependencias:** 
  - **{{Nombre del Módulo 1}}**: {{Justificación breve de por qué se necesita este módulo antes.}}
"""

ROADMAP_RUBRIC = """
- El documento comienza con el título "# Roadmap: [Nombre]"
- Existe una sección "## Módulos (Specs)"
- Se definen entre 2 y 5 módulos numerados
- Cada módulo tiene un campo "**Interacciones de Usuario (Alto Nivel):**" claro
- Cada módulo tiene un campo "**Dependencias:**" explícito
- Las dependencias hacia otros módulos incluyen una breve justificación del por qué.
- No existen dependencias circulares (un módulo solo puede depender de módulos anteriores en la lista)
"""

SPECS_CREATOR_TEMPLATE = """Extrae un JSON estructurado con los módulos y sus dependencias."""

SPECS_RUBRIC = """
- El agente llamó exitosamente a la herramienta create_specs con un JSON válido
- El JSON contiene entre 2 y 5 specs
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

DESIGN_CREATOR_TEMPLATE = """## Reglas de Formato
- Mínimo 5 clases de dominio en total (NO clases técnicas como Manager, Controller, Service)
- Si aplica, usa enumeraciones con 2+ literales
- Nombres sin tildes, eñes ni caracteres especiales
"""

DESIGN_RUBRIC = """
- ¿Hay al menos 5 clases de dominio?
- ¿Cada clase tiene atributos relevantes para los requisitos?
- ¿Los tipos de relaciones (ClassInheritance, ClassComposition, etc.) son válidos y lógicos?
- ¿Los nombres de clases no tienen tildes ni caracteres especiales?
- ¿El diseño cubre exhaustivamente las entidades mencionadas en los requisitos del módulo?
- CRÍTICO: Usa `read_upstream_architecture` y verifica que las clases reutilizadas del upstream conserven exactamente TODOS los atributos y métodos que tenían originalmente, más los nuevos de este módulo. Rechaza el diseño si se omitieron atributos antiguos.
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
