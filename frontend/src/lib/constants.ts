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
  SpecRef,
  StageAgents,
  StageKey,
} from "./types";

export const STAGES: { key: StageKey; label: string; sub: string; icon: LucideIcon }[] = [
  {
    key: "discovery",
    label: "Descubrimiento",
    sub: "Brief inicial y contexto del proyecto.",
    icon: Compass,
  },
  { key: "roadmap", label: "Roadmap", sub: "Plan Maestro y áreas funcionales.", icon: Map },
  {
    key: "specs",
    label: "Especificaciones",
    sub: "Áreas funcionales del producto.",
    icon: Layers,
  },
  {
    key: "overview",
    label: "Visión",
    sub: "Objetivo y alcance de la especificación.",
    icon: Search,
  },
  {
    key: "requirements",
    label: "Requisitos",
    sub: "Historias de usuario y funcionalidades.",
    icon: ClipboardList,
  },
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
  clarifier: { provider: "", model: "" },
  chat: { provider: "", model: "" },
  discovery: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  roadmap: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  specs: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  overview: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  requirements: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  design: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  tasks: mkStage({ provider: "", model: "" }, { provider: "", model: "" }),
  code: { provider: "", model: "" },
  configured: false,
};

export const DEFAULT_KEYS: ApiKeys = {};

export const AGENT_SLOT_LABELS: Record<AgentSlotKey, string> = {
  clarifier: "Clarificador",
  chat: "Asistente de Chat",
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
    overview: { label: "Visión", sub: "Objetivo y alcance", file: "overview.md", icon: Search },
    requirements: {
      label: "Requisitos",
      sub: "Historias de usuario y funcionalidades",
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
    code: {
      label: "Generación de Código",
      sub: "Generar aplicación",
      file: "src/",
      icon: Terminal,
    },
  };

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
