import { useState, useEffect, useRef } from "react";
import { PricingNotice } from "./PricingNotice";
import type { ReactNode } from "react";
import {
  Home,
  Briefcase,
  ChevronRight,
  ChevronDown,
  Settings,
  LogOut,
  User,
  FileText,
  Layers,
  ListChecks,
  Compass,
  Send,
  Sparkles,
  Plus,
  CheckCircle2,
  Circle,
  Github,
  Cpu,
  AlertTriangle,
  ShieldAlert,
  Globe,
  Wrench,
  BarChart3,
  Box,
  GitBranch,
  Bot,
  MoreHorizontal,
  Edit3,
  Eye,
  Search,
  Zap,
  Folder,
  FolderOpen,
  Terminal,
  Sun,
  Moon,
  MessageSquare,
  X,
  ArrowRight,
  Bold,
  Italic,
  Strikethrough,
  Code,
  Heading1,
  Heading2,
  List,
  ListOrdered,
  Quote,
  Code2,
  Minus,
  Table as TableIcon,
  Link as LinkIcon,
  Undo2,
  Redo2,
  Copy,
  Download,
  Maximize2,
  Wand2,
  RefreshCw,
  Save,
  PanelLeft,
  ClipboardList,
  Brain,
  Lock,
  GitCommit,
  GitMerge,
  ArrowDownToLine,
  ArrowUpFromLine,
  Trash2,
  FileCode2,
} from "lucide-react";
import type {
  AgentSlotKey,
  AgentSpec,
  AgentsConfig,
  ApiKeys,
  DocKey,
  ProjectMeta,
  ProjectStatus,
  ProviderKey,
  SpecRef,
  StageKey,
  View,
} from "@/lib/types";
import { STAGES } from "@/lib/constants";
import { useLocal } from "@/hooks/use-local";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { usePromptTemplate } from "@/hooks/use-prompt-template";
import {
  useDeletedProjects,
  useGenerated,
  useProjectDisplayName,
  useProjectSpecs,
  useVisibleProjects,
} from "@/hooks/use-project";
import { useProjectMonitoring } from "@/hooks/use-monitoring";
import { useProviderCatalog } from "@/hooks/use-provider-catalog";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";

import {
  Card,
  CardHeader,
  Badge,
  Stat,
  KpiCard,
  Donut,
  fmtTokens,
  fmtCost,
  MissingKeyHint,
  PromptEditButton,
  IconBtn,
  ToolBtn,
  ToolDiv,
  Section,
  Tree,
  DiagramBox,
  Arrow,
  Dot,
  InnerSidebar,
  iconFor,
  TerminalLog,
  timeAgo,
  PField,
  PlaceholderCard,
  StatusBadge,
  inputCls,
  SidebarProjectRow,
  SidebarItem,
  MenuItem,
  ProjectTree,
} from "@/components/kosmo/common";

export type AgentUsage = {
  role: string;
  stage: string;
  provider: ProviderKey;
  model: string;
  inputTokens: number;
  outputTokens: number;
  inputCost: number;
  outputCost: number;
};

export function buildUsage(agents: AgentsConfig, seed: number): AgentUsage[] {
  // Deterministic pseudo-data driven by project seed so each project differs.
  const rng = (i: number) => {
    const x = Math.sin(seed * 9301 + i * 49297) * 233280;
    return Math.abs(x - Math.floor(x));
  };
  const priceIn: Record<ProviderKey, number> = {
    openai: 2.5,
    google: 1.25,
    deepseek: 0.27,
    anthropic: 3.0,
    github: 0,
  }; // $ / 1M
  const priceOut: Record<ProviderKey, number> = {
    openai: 10,
    google: 5,
    deepseek: 1.1,
    anthropic: 15,
    github: 0,
  };
  const rows: AgentUsage[] = [];
  const push = (role: string, stage: string, spec: AgentSpec, i: number) => {
    const inT = Math.round(40000 + rng(i) * 220000);
    const outT = Math.round(20000 + rng(i + 99) * 140000);
    rows.push({
      role,
      stage,
      provider: spec.provider,
      model: spec.model,
      inputTokens: inT,
      outputTokens: outT,
      inputCost: (inT / 1_000_000) * priceIn[spec.provider],
      outputCost: (outT / 1_000_000) * priceOut[spec.provider],
    });
  };
  push("Clarificador", "Transversal", agents.clarifier, 1);
  STAGES.forEach((s, idx) => {
    push("Creador", s.label, agents[s.key].creator, 10 + idx * 2);
    push("Revisor", s.label, agents[s.key].reviewer, 11 + idx * 2);
  });
  return rows;
}

const STAGE_RANK: Record<string, number> = {
  Discovery: 1,
  Brief: 1,
  Descubrimiento: 1,
  Roadmap: 2,
  Specs: 3,
  Especificaciones: 3,
  Overview: 4,
  Requirements: 5,
  Requerimientos: 5,
  Design: 6,
  Diseño: 6,
  Tasks: 7,
  Tareas: 7,
  Code: 8,
  Código: 8,
  Transversal: 9,
};

const STAGE_COLOR_MAP_FRONTEND: Record<string, string> = {
  Discovery: "#4f46e5", // Deep Indigo
  Brief: "#4f46e5",
  Descubrimiento: "#4f46e5",
  Roadmap: "#0284c7", // Bright Electric Blue
  Specs: "#9333ea", // Vivid Purple
  Especificaciones: "#9333ea",
  Overview: "#f97316", // Warm Orange
  Requirements: "#06b6d4", // Turquoise Cyan
  Requisitos: "#06b6d4",
  Requerimientos: "#06b6d4",
  Design: "#10b981", // Emerald Green
  Diseño: "#10b981",
  Tasks: "#f59e0b", // Amber Gold
  Tareas: "#f59e0b",
  Code: "#ec4899", // Hot Pink
  Código: "#ec4899",
  Transversal: "#8b5cf6", // Soft Violet
  // Quality Gates & Skills specific palettes
  Aclarar: "#8b5cf6",
  "Aclarar (Preguntas)": "#8b5cf6",
  "Aclarar (Aplicar)": "#7c3aed",
  Auditar: "#f59e0b",
  "Auditar (Análisis)": "#f59e0b",
  "Auditar (Remediación)": "#d97706",
  Checklist: "#10b981",
  "Checklist (Evaluación)": "#10b981",
  "Checklist (Remediación)": "#059669",
  "Co-piloto Chat": "#6366f1",
};

const STAGE_BADGE_STYLE: Record<string, { bg: string; text: string; border: string; bar: string }> =
  {
    Discovery: {
      bg: "bg-indigo-50",
      text: "text-indigo-600",
      border: "border-indigo-200",
      bar: "bg-indigo-600",
    },
    Brief: {
      bg: "bg-indigo-50",
      text: "text-indigo-600",
      border: "border-indigo-200",
      bar: "bg-indigo-600",
    },
    Descubrimiento: {
      bg: "bg-indigo-50",
      text: "text-indigo-600",
      border: "border-indigo-200",
      bar: "bg-indigo-600",
    },
    Roadmap: { bg: "bg-sky-50", text: "text-sky-600", border: "border-sky-200", bar: "bg-sky-500" },
    Specs: {
      bg: "bg-purple-50",
      text: "text-purple-600",
      border: "border-purple-200",
      bar: "bg-purple-600",
    },
    Especificaciones: {
      bg: "bg-purple-50",
      text: "text-purple-600",
      border: "border-purple-200",
      bar: "bg-purple-600",
    },
    Overview: {
      bg: "bg-orange-50",
      text: "text-orange-600",
      border: "border-orange-200",
      bar: "bg-orange-500",
    },
    Requirements: {
      bg: "bg-cyan-50",
      text: "text-cyan-600",
      border: "border-cyan-200",
      bar: "bg-cyan-500",
    },
    Requisitos: {
      bg: "bg-cyan-50",
      text: "text-cyan-600",
      border: "border-cyan-200",
      bar: "bg-cyan-500",
    },
    Requerimientos: {
      bg: "bg-cyan-50",
      text: "text-cyan-600",
      border: "border-cyan-200",
      bar: "bg-cyan-500",
    },
    Design: {
      bg: "bg-emerald-50",
      text: "text-emerald-600",
      border: "border-emerald-200",
      bar: "bg-emerald-500",
    },
    Diseño: {
      bg: "bg-emerald-50",
      text: "text-emerald-600",
      border: "border-emerald-200",
      bar: "bg-emerald-500",
    },
    Tasks: {
      bg: "bg-amber-50",
      text: "text-amber-600",
      border: "border-amber-200",
      bar: "bg-amber-500",
    },
    Tareas: {
      bg: "bg-amber-50",
      text: "text-amber-600",
      border: "border-amber-200",
      bar: "bg-amber-500",
    },
    Code: {
      bg: "bg-pink-50",
      text: "text-pink-600",
      border: "border-pink-200",
      bar: "bg-pink-500",
    },
    Código: {
      bg: "bg-pink-50",
      text: "text-pink-600",
      border: "border-pink-200",
      bar: "bg-pink-500",
    },
    Transversal: {
      bg: "bg-violet-50",
      text: "text-violet-600",
      border: "border-violet-200",
      bar: "bg-violet-500",
    },
    // Quality Gates & Skills specific palettes
    Aclarar: {
      bg: "bg-violet-50",
      text: "text-violet-700",
      border: "border-violet-200",
      bar: "bg-violet-600",
    },
    "Aclarar (Preguntas)": {
      bg: "bg-violet-50",
      text: "text-violet-700",
      border: "border-violet-200",
      bar: "bg-violet-600",
    },
    "Aclarar (Aplicar)": {
      bg: "bg-purple-50",
      text: "text-purple-700",
      border: "border-purple-200",
      bar: "bg-purple-600",
    },
    Auditar: {
      bg: "bg-amber-50",
      text: "text-amber-700",
      border: "border-amber-200",
      bar: "bg-amber-500",
    },
    "Auditar (Análisis)": {
      bg: "bg-amber-50",
      text: "text-amber-700",
      border: "border-amber-200",
      bar: "bg-amber-500",
    },
    "Auditar (Remediación)": {
      bg: "bg-orange-50",
      text: "text-orange-700",
      border: "border-orange-200",
      bar: "bg-orange-600",
    },
    Checklist: {
      bg: "bg-emerald-50",
      text: "text-emerald-700",
      border: "border-emerald-200",
      bar: "bg-emerald-500",
    },
    "Checklist (Evaluación)": {
      bg: "bg-emerald-50",
      text: "text-emerald-700",
      border: "border-emerald-200",
      bar: "bg-emerald-500",
    },
    "Checklist (Remediación)": {
      bg: "bg-teal-50",
      text: "text-teal-700",
      border: "border-teal-200",
      bar: "bg-teal-600",
    },
    "Co-piloto Chat": {
      bg: "bg-indigo-50",
      text: "text-indigo-700",
      border: "border-indigo-200",
      bar: "bg-indigo-500",
    },
    "Agente Creador": {
      bg: "bg-blue-50",
      text: "text-blue-700",
      border: "border-blue-200",
      bar: "bg-blue-600",
    },
    "Agente Revisor": {
      bg: "bg-slate-100",
      text: "text-slate-700",
      border: "border-slate-300",
      bar: "bg-slate-600",
    },
  };

export function getRoleBadge(role: string, t: TFunction) {
  const r = role.toLowerCase();
  if (r.includes("checklist")) {
    const isRemed = r.includes("remed");
    return {
      icon: <ListChecks className="h-3.5 w-3.5 text-emerald-600" />,
      bg: isRemed ? "bg-teal-50" : "bg-emerald-50",
      text: isRemed ? "text-teal-700" : "text-emerald-700",
      border: isRemed ? "border-teal-200" : "border-emerald-200",
      bar: isRemed ? "bg-teal-600" : "bg-emerald-500",
      category: isRemed
        ? t("projectMonitoring.correction", "Correction")
        : t("projectMonitoring.checklist", "Checklist"),
    };
  }
  if (r.includes("audit") || r.includes("anal")) {
    const isRemed = r.includes("remed");
    return {
      icon: <ShieldAlert className="h-3.5 w-3.5 text-amber-600" />,
      bg: isRemed ? "bg-orange-50" : "bg-amber-50",
      text: isRemed ? "text-orange-700" : "text-amber-700",
      border: isRemed ? "border-orange-200" : "border-amber-200",
      bar: isRemed ? "bg-orange-600" : "bg-amber-500",
      category: isRemed
        ? t("projectMonitoring.remediation", "Remediation")
        : t("projectMonitoring.audit", "Audit"),
    };
  }
  if (r.includes("aclarar") || r.includes("clarif")) {
    const isApply = r.includes("aplica") || r.includes("apply");
    return {
      icon: <Sparkles className="h-3.5 w-3.5 text-violet-600" />,
      bg: isApply ? "bg-purple-50" : "bg-violet-50",
      text: isApply ? "text-purple-700" : "text-violet-700",
      border: isApply ? "border-purple-200" : "border-violet-200",
      bar: isApply ? "bg-purple-600" : "bg-violet-500",
      category: isApply
        ? t("projectMonitoring.apply", "Apply")
        : t("projectMonitoring.clarification", "Clarification"),
    };
  }
  if (r.includes("co-piloto") || r.includes("chat")) {
    return {
      icon: <MessageSquare className="h-3.5 w-3.5 text-indigo-600" />,
      bg: "bg-indigo-50",
      text: "text-indigo-700",
      border: "border-indigo-200",
      bar: "bg-indigo-500",
      category: t("projectMonitoring.copilot", "Copilot"),
    };
  }
  if (r.includes("revisor") || r.includes("reviewer")) {
    return {
      icon: <Eye className="h-3.5 w-3.5 text-slate-600" />,
      bg: "bg-slate-100",
      text: "text-slate-700",
      border: "border-slate-300",
      bar: "bg-slate-500",
      category: t("projectMonitoring.reviewer", "Reviewer"),
    };
  }
  return {
    icon: <Bot className="h-3.5 w-3.5 text-blue-600" />,
    bg: "bg-blue-50",
    text: "text-blue-700",
    border: "border-blue-200",
    bar: "bg-blue-600",
    category: t("projectMonitoring.creator", "Creator"),
  };
}

const TELEMETRY_STAGE_KEYS: Record<string, string> = {
  brief: "discovery",
  discovery: "discovery",
  descubrimiento: "discovery",
  roadmap: "roadmap",
  specs: "specs",
  especificaciones: "specs",
  overview: "overview",
  requirements: "requirements",
  requisitos: "requirements",
  requerimientos: "requirements",
  design: "design",
  diseno: "design",
  tasks: "tasks",
  tareas: "tasks",
  code: "code",
  codigo: "code",
  transversal: "transversal",
  "cross-cutting": "transversal",
};

const STAGE_STYLE_KEYS: Record<string, string> = {
  discovery: "Discovery",
  roadmap: "Roadmap",
  specs: "Specs",
  overview: "Overview",
  requirements: "Requirements",
  design: "Design",
  tasks: "Tasks",
  code: "Code",
  transversal: "Transversal",
};

function getTelemetryStageKey(stage: string) {
  const normalized = stage
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim()
    .toLowerCase();
  const rawStage = normalized.includes(":")
    ? (normalized.split(":").at(-1)?.trim() ?? normalized)
    : normalized;
  return TELEMETRY_STAGE_KEYS[rawStage] ?? TELEMETRY_STAGE_KEYS[normalized] ?? null;
}

function localizeStage(stage: string, t: TFunction) {
  const key = getTelemetryStageKey(stage);
  return key ? t(`projectMonitoring.stages.${key}`) : stage;
}

function localizeRole(role: string, t: TFunction) {
  const value = role.toLowerCase();
  if (value.includes("checklist")) {
    return value.includes("remed")
      ? t("projectMonitoring.correction")
      : t("projectMonitoring.checklist");
  }
  if (value.includes("audit") || value.includes("anal")) {
    return value.includes("remed") || value.includes("apply")
      ? t("projectMonitoring.remediation")
      : t("projectMonitoring.audit");
  }
  if (value.includes("clarif") || value.includes("aclar")) {
    return value.includes("apply") || value.includes("aplica")
      ? t("projectMonitoring.apply")
      : t("projectMonitoring.clarification");
  }
  if (value.includes("chat") || value.includes("copilot") || value.includes("co-piloto")) {
    return t("projectMonitoring.copilot");
  }
  if (value.includes("review") || value.includes("revisor")) {
    return t("projectMonitoring.reviewer");
  }
  if (value.includes("creator") || value.includes("creador") || value.includes("agente")) {
    return t("projectMonitoring.creator");
  }
  return role;
}

function localizeTelemetryLabel(label: string, t: TFunction) {
  const parts = label.split(/\s*·\s*/, 2);
  if (parts.length === 2) {
    return `${localizeRole(parts[0], t)} · ${localizeStage(parts[1], t)}`;
  }
  return localizeStage(label, t);
}

function getStageStyle(stage: string) {
  const styleKey = getTelemetryStageKey(stage);
  return STAGE_BADGE_STYLE[styleKey ? STAGE_STYLE_KEYS[styleKey] : ""];
}

function getStageColor(stage: string, fallback: string) {
  const styleKey = getTelemetryStageKey(stage);
  return STAGE_COLOR_MAP_FRONTEND[styleKey ? STAGE_STYLE_KEYS[styleKey] : ""] || fallback;
}

export function ProjectMonitoring({
  projectId,
  agents,
}: {
  projectId: string;
  agents: AgentsConfig;
}) {
  const { t, i18n } = useTranslation();
  const { data: realMonitoring, isLoading } = useProjectMonitoring(projectId);
  const catalog = useProviderCatalog();

  type SortField =
    | "stage"
    | "model"
    | "inputTokens"
    | "outputTokens"
    | "inputCost"
    | "outputCost"
    | "totalCost";
  type SortDir = "asc" | "desc";

  const [sortField, setSortField] = useState<SortField>("totalCost");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [selectedStage, setSelectedStage] = useState<string>("all");
  const [selectedModel, setSelectedModel] = useState<string>("all");

  const hasRealData = Boolean(realMonitoring?.hasRealData);

  const usage: AgentUsage[] = hasRealData ? (realMonitoring!.agentUsage as AgentUsage[]) : [];

  const totalIn = hasRealData ? realMonitoring!.totalInputTokens : 0;
  const totalOut = hasRealData ? realMonitoring!.totalOutputTokens : 0;
  const totalCost = hasRealData ? realMonitoring!.totalCost : 0;
  const totalCostIn = hasRealData ? realMonitoring!.totalCostIn : 0;
  const totalCostOut = hasRealData ? realMonitoring!.totalCostOut : 0;
  const activeAgentsCount = hasRealData ? realMonitoring!.activeAgentsCount : 0;
  const modelsInUseCount = hasRealData ? realMonitoring!.modelsInUseCount : 0;

  const maxRowCost =
    usage.length > 0 ? Math.max(...usage.map((r) => r.inputCost + r.outputCost), 0.0001) : 1;

  // Trend chart data (14 days)
  const trend =
    hasRealData && realMonitoring!.trend14d.length > 0
      ? realMonitoring!.trend14d.map((t) => t.cost)
      : Array.from({ length: 14 }, () => 0);
  const maxTrend = Math.max(...trend, 0.0001);
  const formatTrendDate = (date?: string) => {
    if (!date) return "";
    const [year, month, day] = date.split("-").map(Number);
    return new Intl.DateTimeFormat(i18n.resolvedLanguage || i18n.language, {
      day: "numeric",
      month: "short",
    }).format(new Date(year, month - 1, day));
  };

  // Donut: cost share by stage with official framework colors
  const stageItems =
    hasRealData && realMonitoring!.stageCosts.length > 0 ? realMonitoring!.stageCosts : [];

  const donutTotal = stageItems.reduce((a, b) => a + b.cost, 0);
  let cumulative = 0;
  const segments = stageItems.map((s) => {
    const start = donutTotal > 0 ? (cumulative / donutTotal) * 360 : 0;
    cumulative += s.cost;
    const end = donutTotal > 0 ? (cumulative / donutTotal) * 360 : 0;
    return {
      start,
      end,
      color: getStageColor(s.stage, s.color || "#6366f1"),
      label: localizeTelemetryLabel(s.stage, t),
      key: s.stage,
      cost: s.cost,
    };
  });

  // Filter & Sort logic
  const availableStages = Array.from(new Set(usage.map((u) => u.stage)));
  const availableModels = Array.from(new Set(usage.map((u) => u.model)));

  const filteredUsage = usage.filter((u) => {
    if (selectedStage !== "all" && u.stage !== selectedStage) return false;
    if (selectedModel !== "all" && u.model !== selectedModel) return false;
    return true;
  });

  const sortedUsage = [...filteredUsage].sort((a, b) => {
    if (sortField === "stage") {
      const rankA = STAGE_RANK[STAGE_STYLE_KEYS[getTelemetryStageKey(a.stage) || ""]] || 99;
      const rankB = STAGE_RANK[STAGE_STYLE_KEYS[getTelemetryStageKey(b.stage) || ""]] || 99;
      return sortDir === "asc" ? rankA - rankB : rankB - rankA;
    }

    let valA: string | number | undefined;
    let valB: string | number | undefined;

    if (sortField === "totalCost") {
      valA = a.inputCost + a.outputCost;
      valB = b.inputCost + b.outputCost;
    } else {
      valA = a[sortField];
      valB = b[sortField];
    }

    if (typeof valA === "string" || typeof valB === "string") {
      const sA = String(valA ?? "");
      const sB = String(valB ?? "");
      return sortDir === "asc" ? sA.localeCompare(sB) : sB.localeCompare(sA);
    }
    return sortDir === "asc"
      ? (valA as number) - (valB as number)
      : (valB as number) - (valA as number);
  });

  const toggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortField(field);
      setSortDir("asc");
    }
  };

  const renderSortIndicator = (field: SortField) => {
    if (sortField !== field) return <span className="ml-1 text-slate-300">↕</span>;
    return <span className="ml-1 text-indigo-600">{sortDir === "desc" ? "↓" : "↑"}</span>;
  };

  if (isLoading) {
    return (
      <div className="flex h-48 items-center justify-center text-sm text-muted-foreground">
        {t("projectMonitoring.loading", "Loading project monitoring telemetry...")}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PricingNotice />
      {/* KPI cards */}
      <div className="grid gap-4 md:grid-cols-4">
        <KpiCard
          icon={Zap}
          label={t("projectMonitoring.totalTokens", "Total tokens")}
          value={fmtTokens(totalIn + totalOut)}
          sub={`${fmtTokens(totalIn)} ${t("projectMonitoring.in")} · ${fmtTokens(totalOut)} ${t("projectMonitoring.out")}`}
        />
        <KpiCard
          icon={BarChart3}
          label={t("projectMonitoring.totalCost", "Total cost")}
          value={fmtCost(totalCost)}
          sub={`${fmtCost(totalCostIn)} ${t("projectMonitoring.in")} · ${fmtCost(totalCostOut)} ${t("projectMonitoring.out")}`}
        />
        <KpiCard
          icon={Bot}
          label={t("projectMonitoring.activeAgents", "Active agents")}
          value={String(activeAgentsCount)}
          sub={
            hasRealData
              ? t("projectMonitoring.executedRolesStages", "Executed roles and stages")
              : t("projectMonitoring.noAgentsYet", "No agents executed yet")
          }
        />
        <KpiCard
          icon={Cpu}
          label={t("projectMonitoring.modelsInUse", "Models in use")}
          value={String(modelsInUseCount)}
          sub={
            hasRealData
              ? t("projectMonitoring.invokedModels", "Invoked LLM models")
              : t("projectMonitoring.noModelsYet", "No models invoked yet")
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Trend chart */}
        <Card className="lg:col-span-2">
          <CardHeader
            title={t("projectMonitoring.costByDay", "Cost by day")}
            hint={t("projectMonitoring.last14Days", "Last 14 days")}
            icon={BarChart3}
          />
          <div className="mt-4 flex items-end gap-1.5 h-40 pt-6 pb-1">
            {trend.map((v, i) => {
              const dayItem = realMonitoring?.trend14d[i];
              const isPositive = v > 0;
              const heightPct = isPositive ? Math.max(14, Math.min(100, (v / maxTrend) * 100)) : 4;
              return (
                <div
                  key={i}
                  className="group relative flex-1 flex flex-col items-center gap-1 h-full justify-end"
                >
                  {/* Tooltip on hover */}
                  <div className="absolute -top-7 hidden group-hover:flex items-center gap-1 rounded bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-white shadow-lg whitespace-nowrap z-30 pointer-events-none">
                    <span>{formatTrendDate(dayItem?.date)}:</span>
                    <span className="text-indigo-300">{fmtCost(v)}</span>
                  </div>

                  <div
                    className={`w-full rounded-t transition-all duration-300 ${
                      isPositive
                        ? "bg-gradient-to-t from-indigo-600 via-indigo-500 to-violet-400 group-hover:from-indigo-700 group-hover:to-violet-500 shadow-sm cursor-pointer"
                        : "bg-slate-100"
                    }`}
                    style={{ height: `${heightPct}%` }}
                  />
                  <span className="text-[9px] text-slate-400 truncate max-w-[28px] select-none">
                    {formatTrendDate(dayItem?.date).split(" ")[0] || ""}
                  </span>
                </div>
              );
            })}
          </div>
          <div className="mt-2 flex justify-between text-[10px] text-slate-400 px-1">
            <span>{formatTrendDate(realMonitoring?.trend14d[0]?.date)}</span>
            <span>
              {t("projectMonitoring.today", "today")} (
              {formatTrendDate(realMonitoring?.trend14d[13]?.date)})
            </span>
          </div>
        </Card>

        {/* Donut by stage */}
        <Card>
          <CardHeader title={t("projectMonitoring.costByStage", "Cost by stage")} icon={Layers} />
          <div className="mt-4 flex min-h-44 items-center gap-4">
            {segments.length > 0 ? (
              <>
                <Donut
                  size={120}
                  stroke={18}
                  segments={segments}
                  centerLabel={fmtCost(donutTotal)}
                />
                <div
                  className="kosmo-scroll min-w-0 flex-1 max-h-44 overflow-y-auto pr-1"
                  aria-label={t("projectMonitoring.costByStage", "Cost by stage")}
                >
                  <div className="space-y-1.5">
                    {segments.map((s) => (
                      <div key={s.key} className="flex items-center gap-2 text-xs">
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-sm"
                          style={{ background: s.color }}
                        />
                        <span className="flex-1 truncate text-slate-600">{s.label}</span>
                        <span className="tabular-nums text-muted-foreground">
                          {fmtCost(s.cost)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            ) : (
              <div className="py-8 text-center text-xs text-slate-400 w-full">
                {t("projectMonitoring.noStageCost", "No usage recorded by stage yet.")}
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Per-agent breakdown */}
      <Card>
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-3">
          <div className="flex items-center gap-2.5">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-indigo-50 text-indigo-600">
              <Bot className="h-4 w-4" />
            </div>
            <div>
              <h3 className="font-semibold text-slate-900 leading-tight">
                {t("projectMonitoring.perAgent", "Per-agent detail")}
              </h3>
              <p className="text-xs text-slate-400">
                {t("projectMonitoring.tokensCostByRole", "Tokens and costs by role")}
              </p>
            </div>
          </div>

          {/* Interactive Filters */}
          {usage.length > 0 && (
            <div className="flex items-center gap-3 text-xs">
              {/* Filter Stage */}
              <div className="flex items-center gap-1.5">
                <span className="text-slate-500 font-medium">
                  {t("projectMonitoring.stage", "Stage")}:
                </span>
                <select
                  value={selectedStage}
                  onChange={(e) => setSelectedStage(e.target.value)}
                  className="rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-700 text-xs shadow-sm focus:border-indigo-500 focus:outline-none"
                >
                  <option value="all">
                    {t("projectMonitoring.allStages", "All")} ({availableStages.length})
                  </option>
                  {availableStages.map((stg) => (
                    <option key={stg} value={stg}>
                      {localizeStage(stg, t)}
                    </option>
                  ))}
                </select>
              </div>

              {/* Filter Model */}
              <div className="flex items-center gap-1.5">
                <span className="text-slate-500 font-medium">
                  {t("projectMonitoring.model", "Model")}:
                </span>
                <select
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  className="rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-700 text-xs shadow-sm focus:border-indigo-500 focus:outline-none"
                >
                  <option value="all">
                    {t("projectMonitoring.allModels", "All")} ({availableModels.length})
                  </option>
                  {availableModels.map((mdl) => (
                    <option key={mdl} value={mdl}>
                      {mdl}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[11px] uppercase tracking-wider text-slate-400 border-b border-border select-none">
                <th className="py-2 pr-3 font-medium text-slate-400">
                  {t("projectMonitoring.agent", "Agent")}
                </th>
                <th
                  onClick={() => toggleSort("stage")}
                  className="py-2 pr-3 font-medium cursor-pointer hover:text-slate-700"
                >
                  {t("projectMonitoring.stage", "Stage")} {renderSortIndicator("stage")}
                </th>
                <th
                  onClick={() => toggleSort("model")}
                  className="py-2 pr-3 font-medium cursor-pointer hover:text-slate-700"
                >
                  {t("projectMonitoring.model", "Model")} {renderSortIndicator("model")}
                </th>
                <th
                  onClick={() => toggleSort("inputTokens")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  {t("projectMonitoring.tokensIn", "Tokens in")}{" "}
                  {renderSortIndicator("inputTokens")}
                </th>
                <th
                  onClick={() => toggleSort("outputTokens")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  {t("projectMonitoring.tokensOut", "Tokens out")}{" "}
                  {renderSortIndicator("outputTokens")}
                </th>
                <th
                  onClick={() => toggleSort("inputCost")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  $ {t("projectMonitoring.in", "in")} {renderSortIndicator("inputCost")}
                </th>
                <th
                  onClick={() => toggleSort("outputCost")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  $ {t("projectMonitoring.out", "out")} {renderSortIndicator("outputCost")}
                </th>
                <th
                  onClick={() => toggleSort("totalCost")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  $ {t("projectMonitoring.total", "total")} {renderSortIndicator("totalCost")}
                </th>
                <th className="py-2 font-medium w-32">{t("projectMonitoring.share", "Share")}</th>
              </tr>
            </thead>
            <tbody>
              {sortedUsage.length > 0 ? (
                sortedUsage.map((r, i) => {
                  const total = r.inputCost + r.outputCost;
                  const pct = (total / maxRowCost) * 100;
                  const providerLabel = catalog[r.provider]?.label || r.provider;
                  const roleBadge = getRoleBadge(r.role, t);
                  const stgStyle = getStageStyle(r.stage) || {
                    bg: "bg-indigo-50",
                    text: "text-indigo-600",
                    border: "border-indigo-200",
                    bar: "bg-indigo-600",
                  };
                  return (
                    <tr
                      key={i}
                      className="border-b border-slate-100 hover:bg-slate-50/60 transition-colors"
                    >
                      <td className="py-2.5 pr-3">
                        <div className="flex items-center gap-2.5">
                          <div
                            className={`grid h-7 w-7 place-items-center rounded-lg ${roleBadge.bg} ${roleBadge.border} border shadow-xs`}
                          >
                            {roleBadge.icon}
                          </div>
                          <div className="flex flex-col min-w-0">
                            <span className="font-semibold text-slate-800 text-xs truncate">
                              {localizeRole(r.role, t)}
                            </span>
                            <span className="text-[10px] text-slate-400 font-medium">
                              {roleBadge.category}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-flex items-center rounded-md ${stgStyle.bg} ${stgStyle.text} border ${stgStyle.border} px-2.5 py-0.5 text-xs font-semibold`}
                        >
                          {localizeStage(r.stage, t)}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                          {providerLabel} · {r.model}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-700">
                        {fmtTokens(r.inputTokens)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-700">
                        {fmtTokens(r.outputTokens)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-muted-foreground">
                        {fmtCost(r.inputCost)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-muted-foreground">
                        {fmtCost(r.outputCost)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold text-foreground">
                        {fmtCost(total)}
                      </td>
                      <td className="py-2.5">
                        <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden">
                          <div
                            className={`h-full rounded-full ${roleBadge.bar}`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </td>
                    </tr>
                  );
                })
              ) : (
                <tr>
                  <td colSpan={9} className="py-8 text-center text-xs text-slate-400">
                    {usage.length > 0
                      ? t(
                          "projectMonitoring.noMatchingAgents",
                          "No agents match the selected filters.",
                        )
                      : t(
                          "projectMonitoring.noUsage",
                          "No usage has been recorded for this project yet. Token counting will start automatically when you run an AI action.",
                        )}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[11px] text-slate-400">
          {hasRealData
            ? t(
                "projectMonitoring.realMetricsHint",
                "Real-time metrics from agent executions and model calls. Click table headers to sort.",
              )
            : t(
                "projectMonitoring.waitMetricsHint",
                "Real telemetry is enabled. Per-call usage will appear here as soon as you interact with AI.",
              )}
        </p>
      </Card>
    </div>
  );
}
