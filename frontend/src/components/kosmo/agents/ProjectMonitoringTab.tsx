import { useState, useEffect, useRef } from "react";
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
import {
  AGENT_SLOT_LABELS,
  ALL_AGENT_SLOTS,
  DEFAULT_AGENTS,
  DEFAULT_KEYS,
  DEFAULT_PROMPTS,
  DEFAULT_SPECS,
  DOCS,
  MAX_PROJECTS,
  PROJECTS,
  PROVIDERS,
  SPEC_DOCS,
  STAGE_COLORS,
  STAGES,
} from "@/lib/constants";
import {
  DELETED_KEY,
  KEYS_KEY,
  PREFS_KEY,
  docKey,
  generatedKey,
  openSpecsKey,
  projectAgentsKey,
  projectNameKey,
  promptKey,
  specsKey,
} from "@/lib/storage";
import { escapeHtml, htmlToMd, mdInline, mdToHtml } from "@/lib/markdown";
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
  Brief: "#6366f1",
  Descubrimiento: "#6366f1",
  Roadmap: "#0ea5e9",
  Specs: "#8b5cf6",
  Especificaciones: "#8b5cf6",
  Overview: "#f97316",
  Requirements: "#06b6d4",
  Requerimientos: "#06b6d4",
  Design: "#10b981",
  Diseño: "#10b981",
  Tasks: "#f59e0b",
  Tareas: "#f59e0b",
  Code: "#d946ef",
  Código: "#d946ef",
  Transversal: "#a78bfa",
};

export function ProjectMonitoring({
  projectId,
  agents,
}: {
  projectId: string;
  agents: AgentsConfig;
}) {
  const { data: realMonitoring, isLoading } = useProjectMonitoring(projectId);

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

  const maxRowCost = usage.length > 0 ? Math.max(...usage.map((r) => r.inputCost + r.outputCost), 0.0001) : 1;

  // Trend chart data (14 days)
  const trend = hasRealData && realMonitoring!.trend14d.length > 0
    ? realMonitoring!.trend14d.map((t) => t.cost)
    : Array.from({ length: 14 }, () => 0);
  const maxTrend = Math.max(...trend, 0.0001);

  // Donut: cost share by stage with official framework colors
  const stageItems = hasRealData && realMonitoring!.stageCosts.length > 0
    ? realMonitoring!.stageCosts
    : [];

  const donutTotal = stageItems.reduce((a, b) => a + b.cost, 0);
  let cumulative = 0;
  const segments = stageItems.map((s) => {
    const start = donutTotal > 0 ? (cumulative / donutTotal) * 360 : 0;
    cumulative += s.cost;
    const end = donutTotal > 0 ? (cumulative / donutTotal) * 360 : 0;
    return {
      start,
      end,
      color: STAGE_COLOR_MAP_FRONTEND[s.stage] || s.color || "#6366f1",
      label: s.stage,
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
      const rankA = STAGE_RANK[a.stage] || 99;
      const rankB = STAGE_RANK[b.stage] || 99;
      return sortDir === "asc" ? rankA - rankB : rankB - rankA;
    }

    let valA: any;
    let valB: any;

    if (sortField === "totalCost") {
      valA = a.inputCost + a.outputCost;
      valB = b.inputCost + b.outputCost;
    } else {
      valA = a[sortField];
      valB = b[sortField];
    }

    if (typeof valA === "string") {
      return sortDir === "asc" ? valA.localeCompare(valB) : valB.localeCompare(valA);
    }
    return sortDir === "asc" ? (valA as number) - (valB as number) : (valB as number) - (valA as number);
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
        Cargando telemetría de monitoreo del proyecto...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* KPI cards */}
      <div className="grid gap-4 md:grid-cols-4">
        <KpiCard
          icon={Zap}
          label="Tokens totales"
          value={fmtTokens(totalIn + totalOut)}
          sub={`${fmtTokens(totalIn)} in · ${fmtTokens(totalOut)} out`}
        />
        <KpiCard
          icon={BarChart3}
          label="Costo total"
          value={fmtCost(totalCost)}
          sub={`${fmtCost(totalCostIn)} in · ${fmtCost(totalCostOut)} out`}
        />
        <KpiCard
          icon={Bot}
          label="Agentes activos"
          value={String(activeAgentsCount)}
          sub={hasRealData ? "Roles y etapas ejecutados" : "Sin agentes ejecutados aún"}
        />
        <KpiCard
          icon={Cpu}
          label="Modelos en uso"
          value={String(modelsInUseCount)}
          sub={hasRealData ? "Modelos LLM invocados" : "Sin modelos invocados aún"}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Trend chart */}
        <Card className="lg:col-span-2">
          <CardHeader title="Costo por día" hint="Últimos 14 días" icon={BarChart3} />
          <div className="mt-4 flex items-end gap-1.5 h-40">
            {trend.map((v, i) => (
              <div key={i} className="flex-1 flex flex-col items-center gap-1">
                <div
                  className={`w-full rounded-t ${v > 0 ? "bg-gradient-to-t from-indigo-500 to-violet-400" : "bg-slate-100"}`}
                  style={{ height: v > 0 ? `${(v / maxTrend) * 100}%` : "4px" }}
                  title={`${realMonitoring?.trend14d[i]?.label || ""}: $${v.toFixed(6)}`}
                />
              </div>
            ))}
          </div>
          <div className="mt-2 flex justify-between text-[10px] text-slate-400 px-1">
            <span>-14d ({realMonitoring?.trend14d[0]?.label || ""})</span>
            <span>hoy ({realMonitoring?.trend14d[13]?.label || ""})</span>
          </div>
        </Card>

        {/* Donut by stage */}
        <Card>
          <CardHeader title="Costo por etapa" icon={Layers} />
          <div className="mt-4 flex items-center gap-4">
            {segments.length > 0 ? (
              <>
                <Donut
                  size={120}
                  stroke={18}
                  segments={segments}
                  centerLabel={fmtCost(donutTotal)}
                />
                <div className="flex-1 space-y-1.5">
                  {segments.map((s) => (
                    <div key={s.label} className="flex items-center gap-2 text-xs">
                      <span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />
                      <span className="flex-1 truncate text-slate-600">{s.label}</span>
                      <span className="tabular-nums text-muted-foreground">{fmtCost(s.cost)}</span>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <div className="py-8 text-center text-xs text-slate-400 w-full">
                Sin consumo registrado por etapa aún.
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
              <h3 className="font-semibold text-slate-900 leading-tight">Detalle por agente</h3>
              <p className="text-xs text-slate-400">Tokens y costos por rol</p>
            </div>
          </div>

          {/* Interactive Filters */}
          {usage.length > 0 && (
            <div className="flex items-center gap-3 text-xs">
              {/* Filter Stage */}
              <div className="flex items-center gap-1.5">
                <span className="text-slate-500 font-medium">Etapa:</span>
                <select
                  value={selectedStage}
                  onChange={(e) => setSelectedStage(e.target.value)}
                  className="rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-700 text-xs shadow-sm focus:border-indigo-500 focus:outline-none"
                >
                  <option value="all">Todas ({availableStages.length})</option>
                  {availableStages.map((stg) => (
                    <option key={stg} value={stg}>
                      {stg}
                    </option>
                  ))}
                </select>
              </div>

              {/* Filter Model */}
              <div className="flex items-center gap-1.5">
                <span className="text-slate-500 font-medium">Modelo:</span>
                <select
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  className="rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-700 text-xs shadow-sm focus:border-indigo-500 focus:outline-none"
                >
                  <option value="all">Todos ({availableModels.length})</option>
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
                  Agente
                </th>
                <th
                  onClick={() => toggleSort("stage")}
                  className="py-2 pr-3 font-medium cursor-pointer hover:text-slate-700"
                >
                  Etapa {renderSortIndicator("stage")}
                </th>
                <th
                  onClick={() => toggleSort("model")}
                  className="py-2 pr-3 font-medium cursor-pointer hover:text-slate-700"
                >
                  Modelo {renderSortIndicator("model")}
                </th>
                <th
                  onClick={() => toggleSort("inputTokens")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  Tokens in {renderSortIndicator("inputTokens")}
                </th>
                <th
                  onClick={() => toggleSort("outputTokens")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  Tokens out {renderSortIndicator("outputTokens")}
                </th>
                <th
                  onClick={() => toggleSort("inputCost")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  $ in {renderSortIndicator("inputCost")}
                </th>
                <th
                  onClick={() => toggleSort("outputCost")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  $ out {renderSortIndicator("outputCost")}
                </th>
                <th
                  onClick={() => toggleSort("totalCost")}
                  className="py-2 pr-3 font-medium text-right cursor-pointer hover:text-slate-700"
                >
                  $ total {renderSortIndicator("totalCost")}
                </th>
                <th className="py-2 font-medium w-32">Share</th>
              </tr>
            </thead>
            <tbody>
              {sortedUsage.length > 0 ? (
                sortedUsage.map((r, i) => {
                  const total = r.inputCost + r.outputCost;
                  const pct = (total / maxRowCost) * 100;
                  const providerLabel = PROVIDERS[r.provider]?.label || r.provider;
                  return (
                    <tr key={i} className="border-b border-slate-100 hover:bg-slate-50/60">
                      <td className="py-2 pr-3">
                        <div className="flex items-center gap-2">
                          <div className="grid h-7 w-7 place-items-center rounded-md bg-indigo-50 text-indigo-600">
                            <Bot className="h-3.5 w-3.5" />
                          </div>
                          <span className="font-medium">{r.role}</span>
                        </div>
                      </td>
                      <td className="py-2 pr-3 text-slate-600">{r.stage}</td>
                      <td className="py-2 pr-3">
                        <span className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                          {providerLabel} · {r.model}
                        </span>
                      </td>
                      <td className="py-2 pr-3 text-right tabular-nums text-slate-700">
                        {fmtTokens(r.inputTokens)}
                      </td>
                      <td className="py-2 pr-3 text-right tabular-nums text-slate-700">
                        {fmtTokens(r.outputTokens)}
                      </td>
                      <td className="py-2 pr-3 text-right tabular-nums text-muted-foreground">
                        {fmtCost(r.inputCost)}
                      </td>
                      <td className="py-2 pr-3 text-right tabular-nums text-muted-foreground">
                        {fmtCost(r.outputCost)}
                      </td>
                      <td className="py-2 pr-3 text-right tabular-nums font-semibold text-foreground">
                        {fmtCost(total)}
                      </td>
                      <td className="py-2">
                        <div className="h-1.5 rounded-full bg-slate-100 overflow-hidden">
                          <div
                            className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-violet-400"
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
                      ? "No hay agentes que coincidan con los filtros seleccionados."
                      : "Aún no hay consumo registrado para este proyecto. El conteo de tokens comenzará automáticamente cuando ejecutes una acción de IA (chat asistido, generación de brief, especificaciones o código)."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[11px] text-slate-400">
          {hasRealData
            ? "Métricas en tiempo real registradas desde la ejecución de agentes y llamadas a modelos. Haz clic en las cabeceras de la tabla para ordenar."
            : "Telemetría real activada. El consumo por llamada se mostrará automáticamente aquí tan pronto como interactúes con la IA."}
        </p>
      </Card>
    </div>
  );
}
