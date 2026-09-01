import {
  ClipboardList,
  Compass,
  Layers,
  ListChecks,
  Terminal,
  Map,
  Search,
  Route,
  Code2,
  FolderTree,
  HelpCircle,
  ClipboardCheck,
  BarChart3,
  type LucideIcon,
} from "lucide-react";
import type {
  AgentSlotKey,
  AgentSpec,
  AgentsConfig,
  ApiKeys,
  DocKey,
  ProjectMeta,
  ProviderKey,
  SpecRef,
  StageAgents,
  StageKey,
} from "./types";

export const MAX_PROJECTS = 3;

export const PROVIDERS: Record<
  ProviderKey | "github",
  { label: string; models?: string[]; keyUrl: string; keyPrefix: string }
> = {
  deepseek: {
    label: "DeepSeek",
    models: ["deepseek-v4-flash", "deepseek-v4-pro"],
    keyUrl: "https://platform.deepseek.com/api_keys",
    keyPrefix: "sk-",
  },
  google: {
    label: "Google (Gemini)",
    models: [
      "gemini-2.5-pro",
      "gemini-2.5-flash",
      "gemini-2.5-flash-lite",
      "gemini-3.1-flash-lite",
    ],
    keyUrl: "https://aistudio.google.com/apikey",
    keyPrefix: "AIza",
  },
  openai: {
    label: "OpenAI",
    models: ["gpt-4o", "gpt-4o-mini", "o3", "gpt-5-mini"],
    keyUrl: "https://platform.openai.com/api-keys",
    keyPrefix: "sk-",
  },
  anthropic: {
    label: "Anthropic (Claude)",
    models: ["claude-sonnet-4-5", "claude-haiku-4-5", "claude-opus-4-5", "claude-sonnet-5"],
    keyUrl: "https://console.anthropic.com/keys",
    keyPrefix: "sk-ant-",
  },
  github: {
    label: "GitHub (PAT)",
    keyUrl: "https://github.com/settings/personal-access-tokens",
    keyPrefix: "ghp_",
  },
  render: {
    label: "Render (Deploy)",
    keyUrl: "https://dashboard.render.com/u/settings",
    keyPrefix: "rnd_",
  },
};

/** Proveedores LLM (modelos): se muestran como "Proveedores de modelos" en API Keys. */
export const MODEL_PROVIDER_KEYS: ProviderKey[] = ["deepseek", "google", "openai", "anthropic"];

/** Integraciones no-LLM (claves de servicios): GitHub y Render. */
export const INTEGRATION_PROVIDER_KEYS: ProviderKey[] = ["github", "render"];

export const STAGES: { key: StageKey; label: string; sub: string; icon: LucideIcon }[] = [
  { key: "discovery", label: "Descubrimiento", sub: "Brief inicial y contexto.", icon: Compass },
  { key: "roadmap", label: "Roadmap", sub: "Arquitectura y dependencias.", icon: Map },
  {
    key: "specs",
    label: "Especificaciones",
    sub: "Módulos funcionales del producto.",
    icon: Layers,
  },
  { key: "overview", label: "Overview", sub: "Brief de la especificación", icon: Search },
  { key: "requirements", label: "Requerimientos", sub: "Requisitos", icon: ClipboardList },
  { key: "design", label: "Diseño", sub: "Arquitectura y modelos.", icon: Layers },
  { key: "tasks", label: "Tareas", sub: "Plan de ejecución", icon: ListChecks },
];

export const STAGE_COLORS: Record<
  StageKey,
  {
    bg: string;
    text: string;
    border: string;
    ring: string;
    iconBg: string;
    btnBg: string;
    dot: string;
  }
> = {
  discovery: {
    bg: "bg-indigo-50",
    text: "text-indigo-700",
    border: "border-indigo-200",
    ring: "ring-indigo-200",
    iconBg: "bg-indigo-100 text-indigo-700",
    btnBg: "bg-indigo-600 hover:bg-indigo-700",
    dot: "bg-indigo-500",
  },
  roadmap: {
    bg: "bg-sky-50",
    text: "text-sky-700",
    border: "border-sky-200",
    ring: "ring-sky-200",
    iconBg: "bg-sky-500 text-white",
    btnBg: "bg-sky-600 hover:bg-sky-700",
    dot: "bg-sky-500",
  },
  specs: {
    bg: "bg-violet-50",
    text: "text-violet-700",
    border: "border-violet-200",
    ring: "ring-violet-200",
    iconBg: "bg-violet-100 text-violet-700",
    btnBg: "bg-violet-600 hover:bg-violet-700",
    dot: "bg-violet-500",
  },
  overview: {
    bg: "bg-orange-50",
    text: "text-orange-700",
    border: "border-orange-200",
    ring: "ring-orange-200",
    iconBg: "bg-orange-100 text-orange-700",
    btnBg: "bg-orange-600 hover:bg-orange-700",
    dot: "bg-orange-500",
  },
  requirements: {
    bg: "bg-cyan-50",
    text: "text-cyan-700",
    border: "border-cyan-200",
    ring: "ring-cyan-200",
    iconBg: "bg-cyan-100 text-cyan-700",
    btnBg: "bg-cyan-600 hover:bg-cyan-700",
    dot: "bg-cyan-500",
  },
  design: {
    bg: "bg-emerald-50",
    text: "text-emerald-700",
    border: "border-emerald-200",
    ring: "ring-emerald-200",
    iconBg: "bg-emerald-100 text-emerald-700",
    btnBg: "bg-emerald-600 hover:bg-emerald-700",
    dot: "bg-emerald-500",
  },
  tasks: {
    bg: "bg-amber-50",
    text: "text-amber-700",
    border: "border-amber-200",
    ring: "ring-amber-200",
    iconBg: "bg-amber-100 text-amber-700",
    btnBg: "bg-amber-600 hover:bg-amber-700",
    dot: "bg-amber-500",
  },
};

const mkStage = (creator: AgentSpec, reviewer: AgentSpec): StageAgents => ({ creator, reviewer });

export const DEFAULT_AGENTS: AgentsConfig = {
  clarifier: { provider: "" as ProviderKey, model: "" },
  discovery: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  roadmap: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  specs: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  overview: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  requirements: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  design: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  tasks: mkStage(
    { provider: "" as ProviderKey, model: "" },
    { provider: "" as ProviderKey, model: "" },
  ),
  code: { provider: "" as ProviderKey, model: "" },
  configured: false,
};

export const DEFAULT_KEYS: ApiKeys = {
  deepseek: "",
  google: "",
  openai: "",
  anthropic: "",
  github: "",
  render: "",
};

export const AGENT_SLOT_LABELS: Record<AgentSlotKey, string> = {
  clarifier: "Clarificador",
  "roadmap.creator": "Roadmap · Creador",
  "roadmap.reviewer": "Roadmap · Revisor",
  "specs.creator": "Specs · Creador",
  "specs.reviewer": "Specs · Revisor",
  "discovery.creator": "Discovery · Creador",
  "discovery.reviewer": "Discovery · Revisor",
  "overview.creator": "Overview · Creador",
  "overview.reviewer": "Overview · Revisor",
  "requirements.creator": "Requirements · Creador",
  "requirements.reviewer": "Requirements · Revisor",
  "design.creator": "Design · Creador",
  "design.reviewer": "Design · Revisor",
  "tasks.creator": "Tasks · Creador",
  "tasks.reviewer": "Tasks · Revisor",
  code: "Generador de Código",
};

export const DEFAULT_PROMPTS: Record<AgentSlotKey, string> = {
  clarifier: `# Agente Clarificador\n\nEres el primer agente en la cadena SDD. Tu rol es **refinar el prompt inicial** del usuario antes de pasarlo a las etapas posteriores.\n\n## Responsabilidades\n- Detectar ambigüedades en la idea del proyecto.\n- Formular preguntas concisas cuando falte contexto crítico.\n- Reescribir el prompt en formato estructurado.\n\n## Formato de salida\n\`\`\`md\n## Objetivo\n...\n## Contexto\n...\n## Restricciones\n...\n\`\`\`\n`,
  "discovery.creator": `## Secciones requeridas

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
`,
  "discovery.reviewer": `# Discovery · Revisor — Rúbrica de Evaluación\n\nLa revisión del Discovery se realiza automáticamente mediante RubricMiddleware. El middleware evalúa el output del Creador contra una rúbrica de criterios objetivos. Si el resultado es "needs_revision", se inyecta feedback y el Creador corrige automáticamente (máximo 3 iteraciones).\n\nCriterios de la rúbrica:\n- El documento comienza con un título de producto (línea que empieza con "# ")\n- Tiene sección "## Resumen Ejecutivo" con al menos 2 frases\n- Tiene sección "## Problema" describiendo la situación actual\n- Tiene sección "## Público Objetivo" con al menos 2 segmentos\n- Tiene sección "## Propuesta de Valor" con contenido específico\n- Tiene sección "## Capacidades Clave" con al menos 4 capacidades numeradas\n- Tiene sección "## Casos de Uso Principales" con al menos 2 escenarios\n- Tiene sección "## Alcance" con subsecciones Dentro/Fuera/Supuestos\n- Tiene sección "## Métricas de Éxito" con al menos 2 métricas\n- Tiene sección "## Restricciones" con al menos 1 restricción\n`,
  "roadmap.creator": `## Formato Requerido del Roadmap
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
`,
  "roadmap.reviewer": `# Roadmap • Revisor - Rúbrica de Evaluación\n\nLa revisión del Roadmap se realiza automáticamente mediante RubricMiddleware. El middleware evalúa el output del Creador contra una rúbrica de criterios objetivos.\n\nCriterios de la rúbrica:\n- El documento comienza con el título "# Roadmap: [Nombre]"\n- Existe una sección "## Módulos (Specs)"\n- Se definen entre 2 y 5 módulos numerados\n- Cada módulo tiene un campo "**Interacciones de Usuario (Alto Nivel):**" claro\n- Cada módulo tiene un campo "**Dependencias:**" explícito\n- Las dependencias hacia otros módulos incluyen una breve justificación del por qué.\n- No existen dependencias circulares (un módulo solo puede depender de módulos anteriores en la lista)\n`,
  "specs.creator": `Extrae un JSON estructurado con los módulos y sus dependencias.`,
  "specs.reviewer": `# Especificaciones · Revisor — Rúbrica de Evaluación\n\nLa revisión de las Especificaciones se realiza automáticamente mediante RubricMiddleware. El middleware evalúa el output del Creador contra una rúbrica de criterios objetivos.\n\nCriterios de la rúbrica:\n- El agente llamó exitosamente a la herramienta create_specs con un JSON válido\n- El JSON contiene entre 2 y 5 specs\n- Cada spec tiene un array \`dependencies\` (puede estar vacío)\n- Las dependencias son nombres exactos de otros módulos en el JSON\n`,
  "overview.creator": `## Secciones Requeridas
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
`,
  "overview.reviewer": `# Overview · Revisor — Verificación de Límites\n\nEvalúa el output del Creador de Overview contra la siguiente rúbrica:\n1. El documento aborda EXCLUSIVAMENTE el módulo descrito, sin abarcar todo el proyecto.\n2. La sección de "Fuera del Alcance" (Out) es explícita y realista.\n3. Se identifican claramente los usuarios/roles que interactuarán con el módulo.\n4. NO contiene requisitos técnicos de bajo nivel ni casos de prueba (eso pertenece a fases posteriores).\n`,
  "requirements.creator": `## Reglas de Formato (OBLIGATORIAS — APLÍCALAS PRIMERO)

- **EARS**: Todos los criterios de aceptación deben comenzar con las palabras clave en inglés: "When", "If", "While", "Where", "The [system] shall".
- **Sin UI**: Los requisitos describen lógica de negocio, no colores, pantallas ni botones específicos.
- **Formato**: Los títulos de los requisitos DEBEN usar un identificador numérico (ej: "Requisito 1", "Requisito 2").
- **Campos explícitos (When)**: Cada criterio "When" debe especificar los campos que recibe el sistema (nombre, tipo, si es obligatorio u opcional). NO uses frases genéricas como "información personal requerida".
- **Validaciones explícitas (If)**: Cada criterio "If" debe especificar EXACTAMENTE qué error devuelve el sistema. Incluir código HTTP cuando sea relevante (ej: "el sistema debe retornar HTTP 400 con el mensaje 'Campo requerido: nombre'").
- **Estados y transiciones**: Si el requisito involucra cambio de estados, enumera TODOS los estados válidos y las transiciones permitidas entre ellos.
- **Referencia al diseño**: Cada requisito debe mencionar las entidades del diagrama de diseño involucradas (ej: "involucra las entidades Paciente, InformacionMedica").
- **Cada requisito debe tener mínimo 3 criterios de aceptación**.

## Formato del Documento

# Requisitos: {{Nombre del Módulo}}

## Requisitos

### Requisito 1: {{Área del requisito}}
**Objetivo:** Como {{Rol}}, quiero {{Capacidad}}, para {{Beneficio}}
**Entidades del diseño:** {{Nombre de las entidades del diagrama de clases involucradas}}

#### Criterios de Aceptación
1. When [evento con campos específicos], the [system] shall [respuesta concreta]
2. If [condición/error con validación exacta], the [system] shall [respuesta concreta con código HTTP si aplica]
3. While [precondición/estado], the [system] shall [respuesta concreta]
4. Where [funcionalidad opcional], the [system] shall [respuesta concreta]
5. The [system] shall [respuesta general concreta]
`,
  "requirements.reviewer": `# Requirements · Revisor — Rúbrica de Evaluación\n\nLa revisión de los Requisitos se realiza automáticamente mediante RubricMiddleware. El middleware evalúa el output del Creador contra una rúbrica de criterios objetivos.\n\nCriterios de la rúbrica:\n- El documento contiene requisitos basados exclusivamente en la descripción del módulo actual.\n- Los títulos de los requisitos usan identificadores numéricos (ej. "Requisito 1", no "Requisito A").\n- Cada requisito incluye un Objetivo en formato de historia de usuario (Como [Rol] quiero [Capacidad] para [Beneficio]).\n- Cada requisito tiene Criterios de Aceptación que siguen estrictamente el formato EARS (iniciando con When, If, While, Where, o The [system] shall).\n- Hay al menos 3 criterios de aceptación por requisito.\n- Los criterios "When" especifican campos concretos (nombre, tipo, obligatoriedad) — no frases genéricas como "información requerida".\n- Los criterios "If" especifican la respuesta exacta del sistema (mensaje de error, código HTTP si aplica).\n- Los requisitos no describen detalles de UI como botones, modales, colores o menús, sino lógica de negocio y comportamiento observable.\n- Cada requisito referencia las entidades del diseño involucradas.\n- No hay frases conversacionales ni texto fuera del formato del documento.\n`,
  "design.creator": `## Reglas de Formato
- Mínimo 5 clases de dominio en total (NO clases técnicas como Manager, Controller, Service)
- Si aplica, usa enumeraciones con 2+ literales
- Nombres sin tildes, eñes ni caracteres especiales
`,
  "design.reviewer": `# Design · Revisor — Verificación de Diagrama\n\nLa revisión de las Especificaciones se realiza automáticamente mediante RubricMiddleware. El middleware evalúa el output del Creador contra una rúbrica de criterios objetivos.\n\nCriterios de la rúbrica:\n- ¿Hay al menos 5 clases de dominio?\n- ¿Cada clase tiene atributos relevantes para los requisitos?\n- ¿Los tipos de relaciones (ClassInheritance, ClassComposition, etc.) son válidos y lógicos?\n- ¿Los nombres de clases no tienen tildes ni caracteres especiales?\n- ¿El diseño cubre exhaustivamente las entidades mencionadas en los requisitos del módulo?\n`,
  "tasks.creator": `## Formato del Documento

# Tareas: {{Nombre del Módulo}}

## Fase / Sprint 1
- [ ] **T-01 {{Nombre Tarea Principal}}** (Cubre Req {{ID Requisito}})
  - [ ] {{Subtarea accionable 1 con un entregable verificable}}
  - [ ] {{Subtarea accionable 2 con un entregable verificable}}
- [ ] **T-02 {{Nombre Tarea Principal}}** (Cubre Req {{ID Requisito}})
  - [ ] {{Subtarea accionable 1 con un entregable verificable}}

## Reglas de Formato
- **Granularidad**: Cada subtarea (\`- [ ]\`) debe ser un paso de desarrollo accionable sin necesidad de tiempo estimado explícito, asumiendo que la tarea tomará un esfuerzo razonable.
- **Mapeo a Requisitos**: Las tareas principales DEBEN indicar claramente qué identificador(es) de Requisito cubren (Ej. "Cubre Req 1, Req 2").
- **Mapeo a Diseño**: Usa los nombres exactos de las entidades de diseño o componentes definidos en la fase de arquitectura.
- **Sin Dependencias Ocultas**: Si una tarea requiere una configuración de base de datos o de framework, esto debe ser explícitamente una tarea separada al inicio.
`,
  "tasks.reviewer": `# Tasks · Revisor\n\nRevisas el plan: estimaciones razonables, dependencias claras, sin tareas duplicadas.\n`,
  code: `# Generador de Código\n\nGeneras código de producción limpio y funcional.\n`,
};

export const ALL_AGENT_SLOTS: AgentSlotKey[] = [
  "clarifier",
  "discovery.creator",
  "discovery.reviewer",
  "roadmap.creator",
  "roadmap.reviewer",
  "specs.creator",
  "specs.reviewer",
  "overview.creator",
  "overview.reviewer",
  "requirements.creator",
  "requirements.reviewer",
  "design.creator",
  "design.reviewer",
  "tasks.creator",
  "tasks.reviewer",
  "code",
];

/** Plantillas base. Cada proyecto recibe N specs según la variante asignada. */
export { MOCK_VARIANTS, pickVariantForNewProject, variantIndexFromSpecNames } from "./mock-data";

import { MOCK_VARIANTS, pickVariantForNewProject } from "./mock-data";

/** Devuelve los nombres de specs a sembrar para un nuevo proyecto, según la variante libre. */
export function pickSeedSpecs(_projectId?: string, usedNames: string[] = []): { name: string }[] {
  const idx = pickVariantForNewProject(usedNames);
  return MOCK_VARIANTS[idx].specNames.map((name) => ({ name }));
}

/** Templates legacy (vacíos, ya no se siembran datos en frontend). */
export const DEFAULT_SPECS: Record<string, SpecRef[]> = {};
export const PROJECTS: ProjectMeta[] = [];

export const DOCS: Record<DocKey, { label: string; sub: string; file: string; icon: LucideIcon }> =
  {
    brief: { label: "Discovery", sub: "Descubrimiento", file: "brief.md", icon: Compass },
    roadmap: { label: "Roadmap", sub: "Master Plan", file: "roadmap.md", icon: Map },
    specs: {
      label: "Especificaciones",
      sub: "Especificaciones del producto",
      file: "specs.md",
      icon: Layers,
    },
    overview: { label: "Overview", sub: "Overview", file: "overview.md", icon: Search },
    requirements: {
      label: "Requirements",
      sub: "Requerimientos",
      file: "requirements.md",
      icon: ClipboardList,
    },
    design: {
      label: "Class Diagram",
      sub: "Diagrama de Clases / Software Class Diagram",
      file: "design.md",
      icon: Layers,
    },
    design_files: {
      label: "Directory Tree",
      sub: "Árbol de Directorios",
      file: "design_files.md",
      icon: FolderTree,
    },
    design_doc: {
      label: "Diseño Full-Stack",
      sub: "Documento de Arquitectura",
      file: "design.md",
      icon: Compass,
    },
    design_json: {
      label: "Arquitectura JSON",
      sub: "Especificación Semántica",
      file: "design.json",
      icon: Layers,
    },
    design_research: {
      label: "Investigación",
      sub: "ADRs y Decisiones",
      file: "research.md",
      icon: Compass,
    },
    design_review: {
      label: "Revisión de Rúbrica",
      sub: "Evaluación de Diseño",
      file: "review.json",
      icon: ClipboardList,
    },
    steering: {
      label: "Convenciones",
      sub: "Convenciones Tecnológicas",
      file: "steering.md",
      icon: Map,
    },
    tasks: { label: "Tasks", sub: "Tareas", file: "tasks.md", icon: ListChecks },
    code: { label: "Code", sub: "Generación de código", file: "src/", icon: Terminal },
  };

export const SPEC_DOCS: DocKey[] = ["overview", "requirements", "design", "tasks", "code"];

export const QUALITY_GATES = {
  clarify: {
    key: "clarify",
    label: "Clarify",
    sub: "Resolver ambigüedades",
    icon: HelpCircle,
    color: "amber",
    badgeColor:
      "bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300 border-amber-200 dark:border-amber-800",
    buttonBg:
      "hover:bg-amber-50 hover:text-amber-700 dark:hover:bg-amber-950/40 dark:hover:text-amber-300",
  },
  checklist: {
    key: "checklist",
    label: "Checklist",
    sub: "Calidad de requisitos",
    icon: ClipboardCheck,
    color: "blue",
    badgeColor:
      "bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300 border-blue-200 dark:border-blue-800",
    buttonBg:
      "hover:bg-blue-50 hover:text-blue-700 dark:hover:bg-blue-950/40 dark:hover:text-blue-300",
  },
  analyze: {
    key: "analyze",
    label: "Analyze",
    sub: "Consistencia y trazabilidad",
    icon: BarChart3,
    color: "violet",
    badgeColor:
      "bg-violet-50 text-violet-700 dark:bg-violet-950/40 dark:text-violet-300 border-violet-200 dark:border-violet-800",
    buttonBg:
      "hover:bg-violet-50 hover:text-violet-700 dark:hover:bg-violet-950/40 dark:hover:text-violet-300",
  },
} as const;
