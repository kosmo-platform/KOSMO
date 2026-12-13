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
import { useLocal } from "@/hooks/use-local";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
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
  IconBtn,
  ToolBtn,
  ToolDiv,
  Section,
  Tree,
  Arrow,
  Dot,
  InnerSidebar,
  iconFor,
  TerminalLog,
  timeAgo,
  PField,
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
  canonicalStageId?: string;
  canonicalRoleId?: string;
  provider: ProviderKey;
  model: string;
  inputTokens: number;
  outputTokens: number;
  inputCost: number;
  outputCost: number;
};

const STAGE_ORDER_BY_CANONICAL_ID: Record<string, number> = {
  discovery: 1,
  roadmap: 2,
  specs: 3,
  overview: 4,
  requirements: 5,
  design: 6,
  tasks: 7,
  code: 8,
  technical_requirements: 8,
  transversal: 9,
};

const STAGE_COLOR_BY_CANONICAL_ID: Record<string, string> = {
  discovery: "#4f46e5",
  roadmap: "#0284c7",
  specs: "#9333ea",
  overview: "#f97316",
  requirements: "#06b6d4",
  design: "#10b981",
  tasks: "#f59e0b",
  code: "#ec4899",
  technical_requirements: "#6366f1",
  transversal: "#8b5cf6",
};

const STAGE_BADGE_STYLE_BY_CANONICAL_ID: Record<
  string,
  { bg: string; text: string; border: string; bar: string }
> = {
  discovery: {
    bg: "bg-indigo-50",
    text: "text-indigo-600",
    border: "border-indigo-200",
    bar: "bg-indigo-600",
  },
  roadmap: { bg: "bg-sky-50", text: "text-sky-600", border: "border-sky-200", bar: "bg-sky-500" },
  specs: {
    bg: "bg-purple-50",
    text: "text-purple-600",
    border: "border-purple-200",
    bar: "bg-purple-600",
  },
  overview: {
    bg: "bg-orange-50",
    text: "text-orange-600",
    border: "border-orange-200",
    bar: "bg-orange-500",
  },
  requirements: {
    bg: "bg-cyan-50",
    text: "text-cyan-600",
    border: "border-cyan-200",
    bar: "bg-cyan-500",
  },
  design: {
    bg: "bg-emerald-50",
    text: "text-emerald-600",
    border: "border-emerald-200",
    bar: "bg-emerald-500",
  },
  tasks: {
    bg: "bg-amber-50",
    text: "text-amber-600",
    border: "border-amber-200",
    bar: "bg-amber-500",
  },
  code: {
    bg: "bg-pink-50",
    text: "text-pink-600",
    border: "border-pink-200",
    bar: "bg-pink-500",
  },
  technical_requirements: {
    bg: "bg-indigo-50",
    text: "text-indigo-600",
    border: "border-indigo-200",
    bar: "bg-indigo-600",
  },
  transversal: {
    bg: "bg-violet-50",
    text: "text-violet-600",
    border: "border-violet-200",
    bar: "bg-violet-500",
  },
};

function resolveMonitoringRoleBadge(canonicalRoleId: string, fallbackRole: string, t: TFunction) {
  const roleId = canonicalRoleId || fallbackRole.toLowerCase();
  if (roleId === "checklist_remediation" || roleId.includes("checklist_remed")) {
    return {
      icon: <ListChecks className="h-3.5 w-3.5 text-emerald-600" />,
      bg: "bg-teal-50",
      text: "text-teal-700",
      border: "border-teal-200",
      bar: "bg-teal-600",
      category: t("projectMonitoring.correction", "Correction"),
    };
  }
  if (roleId === "checklist_evaluation" || roleId.includes("checklist")) {
    return {
      icon: <ListChecks className="h-3.5 w-3.5 text-emerald-600" />,
      bg: "bg-emerald-50",
      text: "text-emerald-700",
      border: "border-emerald-200",
      bar: "bg-emerald-500",
      category: t("projectMonitoring.checklist", "Checklist"),
    };
  }
  if (roleId === "audit_remediation" || roleId.includes("audit_remed")) {
    return {
      icon: <ShieldAlert className="h-3.5 w-3.5 text-amber-600" />,
      bg: "bg-orange-50",
      text: "text-orange-700",
      border: "border-orange-200",
      bar: "bg-orange-600",
      category: t("projectMonitoring.remediation", "Remediation"),
    };
  }
  if (roleId === "audit_analysis" || roleId.includes("audit")) {
    return {
      icon: <ShieldAlert className="h-3.5 w-3.5 text-amber-600" />,
      bg: "bg-amber-50",
      text: "text-amber-700",
      border: "border-amber-200",
      bar: "bg-amber-500",
      category: t("projectMonitoring.audit", "Audit"),
    };
  }
  if (roleId === "clarify_apply" || roleId.includes("clarify_apply")) {
    return {
      icon: <Sparkles className="h-3.5 w-3.5 text-violet-600" />,
      bg: "bg-purple-50",
      text: "text-purple-700",
      border: "border-purple-200",
      bar: "bg-purple-600",
      category: t("projectMonitoring.apply", "Apply"),
    };
  }
  if (roleId === "clarify_questions" || roleId.includes("clarif")) {
    return {
      icon: <Sparkles className="h-3.5 w-3.5 text-violet-600" />,
      bg: "bg-violet-50",
      text: "text-violet-700",
      border: "border-violet-200",
      bar: "bg-violet-500",
      category: t("projectMonitoring.clarification", "Clarification"),
    };
  }
  if (roleId === "copilot") {
    return {
      icon: <MessageSquare className="h-3.5 w-3.5 text-indigo-600" />,
      bg: "bg-indigo-50",
      text: "text-indigo-700",
      border: "border-indigo-200",
      bar: "bg-indigo-500",
      category: t("projectMonitoring.copilot", "Copilot"),
    };
  }
  if (roleId === "reviewer") {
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

function resolveMonitoringStageLabel(
  canonicalStageId: string,
  fallbackStage: string,
  t: TFunction,
) {
  if (canonicalStageId && canonicalStageId in STAGE_ORDER_BY_CANONICAL_ID) {
    return t(`projectMonitoring.stages.${canonicalStageId}`, fallbackStage || canonicalStageId);
  }
  return fallbackStage || canonicalStageId;
}

function resolveMonitoringRoleLabel(canonicalRoleId: string, fallbackRole: string, t: TFunction) {
  switch (canonicalRoleId) {
    case "checklist_remediation":
      return t("projectMonitoring.correction");
    case "checklist_evaluation":
      return t("projectMonitoring.checklist");
    case "audit_remediation":
      return t("projectMonitoring.remediation");
    case "audit_analysis":
      return t("projectMonitoring.audit");
    case "clarify_apply":
      return t("projectMonitoring.apply");
    case "clarify_questions":
      return t("projectMonitoring.clarification");
    case "copilot":
      return t("projectMonitoring.copilot");
    case "reviewer":
      return t("projectMonitoring.reviewer");
    case "creator":
      return t("projectMonitoring.creator");
    default:
      return fallbackRole || canonicalRoleId;
  }
}

function resolveTelemetryDisplayLabel(
  canonicalStageId: string,
  canonicalRoleId: string,
  fallbackCombinedLabel: string,
  t: TFunction,
) {
  const stageLabel = resolveMonitoringStageLabel(canonicalStageId, fallbackCombinedLabel, t);
  if (!canonicalRoleId || canonicalRoleId === "creator") {
    return stageLabel;
  }
  const roleLabel = resolveMonitoringRoleLabel(canonicalRoleId, "", t);
  return roleLabel ? `${roleLabel} · ${stageLabel}` : stageLabel;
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
  const segments = stageItems.map((stageCostItem) => {
    const start = donutTotal > 0 ? (cumulative / donutTotal) * 360 : 0;
    cumulative += stageCostItem.cost;
    const end = donutTotal > 0 ? (cumulative / donutTotal) * 360 : 0;
    const canonicalStageId = stageCostItem.canonicalStageId || stageCostItem.stage.toLowerCase();
    const canonicalRoleId = stageCostItem.canonicalRoleId || "";
    return {
      start,
      end,
      color: stageCostItem.color || STAGE_COLOR_BY_CANONICAL_ID[canonicalStageId] || "#6366f1",
      label: resolveTelemetryDisplayLabel(
        canonicalStageId,
        canonicalRoleId,
        stageCostItem.stage,
        t,
      ),
      key: `${canonicalRoleId}:${canonicalStageId}:${stageCostItem.stage}`,
      cost: stageCostItem.cost,
    };
  });

  // Filter & Sort logic keyed by canonical stage identifier
  const availableStages = Array.from(
    new Map(
      usage.map((entry) => {
        const canonicalId = entry.canonicalStageId || entry.stage;
        return [canonicalId, { id: canonicalId, fallback: entry.stage }];
      }),
    ).values(),
  );
  const availableModels = Array.from(new Set(usage.map((u) => u.model)));

  const filteredUsage = usage.filter((entry) => {
    const stageKey = entry.canonicalStageId || entry.stage;
    if (selectedStage !== "all" && stageKey !== selectedStage) return false;
    if (selectedModel !== "all" && entry.model !== selectedModel) return false;
    return true;
  });

  const sortedUsage = [...filteredUsage].sort((a, b) => {
    if (sortField === "stage") {
      const rankA = STAGE_ORDER_BY_CANONICAL_ID[a.canonicalStageId || ""] || 99;
      const rankB = STAGE_ORDER_BY_CANONICAL_ID[b.canonicalStageId || ""] || 99;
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
                  {availableStages.map((stageOption) => (
                    <option key={stageOption.id} value={stageOption.id}>
                      {resolveMonitoringStageLabel(stageOption.id, stageOption.fallback, t)}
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
                sortedUsage.map((usageEntry, index) => {
                  const total = usageEntry.inputCost + usageEntry.outputCost;
                  const percentage = (total / maxRowCost) * 100;
                  const providerLabel = catalog[usageEntry.provider]?.label || usageEntry.provider;
                  const canonicalRoleId = usageEntry.canonicalRoleId || "";
                  const canonicalStageId = usageEntry.canonicalStageId || "";
                  const roleBadge = resolveMonitoringRoleBadge(canonicalRoleId, usageEntry.role, t);
                  const stageStyle = STAGE_BADGE_STYLE_BY_CANONICAL_ID[canonicalStageId] || {
                    bg: "bg-indigo-50",
                    text: "text-indigo-600",
                    border: "border-indigo-200",
                    bar: "bg-indigo-600",
                  };
                  return (
                    <tr
                      key={index}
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
                              {resolveMonitoringRoleLabel(canonicalRoleId, usageEntry.role, t)}
                            </span>
                            <span className="text-[10px] text-slate-400 font-medium">
                              {roleBadge.category}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-flex items-center rounded-md ${stageStyle.bg} ${stageStyle.text} border ${stageStyle.border} px-2.5 py-0.5 text-xs font-semibold`}
                        >
                          {resolveMonitoringStageLabel(canonicalStageId, usageEntry.stage, t)}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                          {providerLabel} · {usageEntry.model}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-700">
                        {fmtTokens(usageEntry.inputTokens)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-slate-700">
                        {fmtTokens(usageEntry.outputTokens)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-muted-foreground">
                        {fmtCost(usageEntry.inputCost)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-muted-foreground">
                        {fmtCost(usageEntry.outputCost)}
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums font-semibold text-foreground">
                        {fmtCost(total)}
                      </td>
                      <td className="py-2.5">
                        <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden">
                          <div
                            className={`h-full rounded-full ${roleBadge.bar}`}
                            style={{ width: `${percentage}%` }}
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
