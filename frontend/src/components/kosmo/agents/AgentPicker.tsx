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

import {
  Card,
  CardHeader,
  Badge,
  Stat,
  KpiCard,
  Donut,
  fmtTokens,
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
import { useTranslation } from "react-i18next";
import { useProviderCatalog } from "@/hooks/use-provider-catalog";
import type { TFunction } from "i18next";

type CatalogEntry = { label: string; models?: string[]; keyUrl: string; keyPrefix: string };

export function buildProviderOptions(
  keys: ApiKeys,
  currentProvider: ProviderKey | "",
  t: TFunction,
  catalog: Record<string, CatalogEntry> = PROVIDERS,
) {
  const all = Object.keys(catalog) as ProviderKey[];
  const withKeys = all.filter((k) => !!keys[k]?.trim());
  const currentHasKey = currentProvider ? !!keys[currentProvider]?.trim() : false;
  const withKeysSet = new Set(withKeys);

  const options = [
    <option key="empty" value="" disabled>
      {t("globalSettings.selectProvider", "Seleccionar Proveedor...")}
    </option>,
  ];

  const seen = new Set(withKeys);
  for (const k of withKeys) {
    options.push(
      <option key={k} value={k}>
        {catalog[k]?.label ?? k}
      </option>,
    );
  }

  if (currentProvider && !currentHasKey) {
    seen.add(currentProvider);
    options.push(
      <option key={currentProvider} value={currentProvider} disabled>
        {catalog[currentProvider]?.label ?? currentProvider} (
        {t("globalSettings.missingKey", "sin API Key")})
      </option>,
    );
  }

  // Show remaining providers as disabled (no key)
  for (const k of all) {
    if (!seen.has(k)) {
      options.push(
        <option key={k} value={k} disabled>
          {catalog[k]?.label ?? k} ({t("globalSettings.missingKey", "sin API Key")})
        </option>,
      );
    }
  }

  return options;
}

export function AgentPicker({
  spec,
  keys,
  onChange,
  onOpenApiKeys,
}: {
  spec: AgentSpec;
  keys: ApiKeys;
  onChange: (p: Partial<AgentSpec>) => void;
  onOpenApiKeys?: () => void;
}) {
  return (
    <AgentPickerInner spec={spec} keys={keys} onChange={onChange} onOpenApiKeys={onOpenApiKeys} />
  );
}

export function AgentPickerInner({
  spec,
  keys,
  onChange,
  onOpenApiKeys,
  hideMissingKey,
}: {
  spec: AgentSpec;
  keys: ApiKeys;
  onChange: (p: Partial<AgentSpec>) => void;
  onOpenApiKeys?: () => void;
  hideMissingKey?: boolean;
}) {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();
  const hasKey = spec.provider ? !!keys[spec.provider]?.trim() : false;
  const models: string[] =
    spec.provider && catalog[spec.provider]?.models ? catalog[spec.provider].models! : [];
  return (
    <div>
      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <label className="text-[11px] font-medium text-muted-foreground">
            {t("globalSettings.provider", "Proveedor")}
          </label>
          <select
            value={spec.provider}
            onChange={(e) => {
              const p = e.target.value as ProviderKey;
              onChange({ provider: p, model: catalog[p]?.models?.[0] ?? "" });
            }}
            className="mt-1 w-full rounded-md border border-border bg-card px-3 py-2 text-sm"
          >
            {buildProviderOptions(keys, spec.provider, t, catalog)}
          </select>
        </div>
        <div>
          <label className="text-[11px] font-medium text-muted-foreground">
            {t("globalSettings.model", "Modelo")}
          </label>
          <select
            value={spec.model || ""}
            onChange={(e) => onChange({ model: e.target.value })}
            disabled={!hasKey || !spec.provider}
            className="mt-1 w-full rounded-md border border-border bg-card px-3 py-2 text-sm disabled:opacity-60"
          >
            <option value="" disabled>
              {t("globalSettings.selectModel", "Seleccionar Modelo...")}
            </option>
            {models.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>
      </div>
      {!hasKey && !hideMissingKey && Boolean(spec.provider) && (
        <MissingKeyHint provider={spec.provider} onOpenApiKeys={onOpenApiKeys} />
      )}
    </div>
  );
}

/* ============== PROJECT MONITORING ============== */
