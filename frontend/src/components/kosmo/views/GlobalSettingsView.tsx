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
import { useLocal } from "@/hooks/use-local";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api/client";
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

import {
  CodingAgentsTab,
  ProjectMonitoring,
  AgentRow,
  AgentPicker,
  AgentPickerInner,
  PromptEditorModal,
  buildUsage,
} from "@/components/kosmo/agents";
import { GlobalMonitoringTab } from "@/components/kosmo/agents/GlobalMonitoringTab";
import { ApiKeysTab } from "@/components/kosmo/settings/ApiKeysTab";
import { GitHubOAuthCard } from "@/components/kosmo/settings/GitHubOAuthCard";
import { WorkspaceGeneralTab } from "@/components/kosmo/settings/WorkspaceGeneralTab";
import { StandardsTab } from "@/components/kosmo/settings/StandardsTab";

export function GlobalSettings({
  tab,
  onTab,
  onOpenApiKeys,
}: {
  tab: string;
  onTab: (t: string) => void;
  onOpenApiKeys: () => void;
}) {
  const { t } = useTranslation();
  const tabKeys = [
    "General",
    "API Keys",
    "Coding Agents",
    "Standards",
    "Integrations",
    "Global Monitoring",
    "Danger Zone",
  ];
  const tabLabels: Record<string, string> = {
    General: t("globalSettings.tabGeneral", "General"),
    "API Keys": t("globalSettings.tabApiKeys", "API Keys"),
    "Coding Agents": t("globalSettings.tabCodingAgents", "Coding Agents"),
    Standards: t("globalSettings.tabStandards", "Standards"),
    Integrations: t("globalSettings.tabIntegrations", "Integrations"),
    "Global Monitoring": t("globalSettings.tabMonitoring", "Global Monitoring"),
    "Danger Zone": t("globalSettings.tabDangerZone", "Danger Zone"),
  };
  const [prefs, setPrefs] = useAgentPrefs();
  return (
    <div className="flex h-full">
      <InnerSidebar
        title={t("globalSettings.title", "Workspace Settings")}
        tabs={tabKeys}
        active={tab}
        onSelect={onTab}
        tabLabels={tabLabels}
      />
      <div className="flex-1 overflow-y-auto px-10 py-8">
        {tab !== "Coding Agents" && (
          <>
            <h1 className="text-2xl font-semibold tracking-tight">{tabLabels[tab] || tab}</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("globalSettings.subtitle", "Manage settings across your entire KOSMO workspace.")}
            </p>
          </>
        )}
        <div className={tab === "Coding Agents" ? "" : "mt-8"}>
          {tab === "Global Monitoring" && <GlobalMonitoringTab />}
          {tab === "Integrations" && <Integrations />}
          {tab === "API Keys" && <ApiKeysTab />}
          {tab === "Coding Agents" && (
            <CodingAgentsTab
              agents={prefs}
              setAgents={setPrefs}
              scope="global"
              scopeId="global"
              onOpenApiKeys={onOpenApiKeys}
            />
          )}
          {tab === "General" && <WorkspaceGeneralTab />}
          {tab === "Standards" && <StandardsTab />}
          {tab === "Danger Zone" && (
            <div className="rounded-xl border border-red-200 bg-red-50/50 p-6">
              <div className="flex items-center gap-2 text-red-700">
                <AlertTriangle className="h-4 w-4" />
                <span className="font-medium">
                  {t("globalSettings.deleteWorkspace", "Delete workspace")}
                </span>
              </div>
              <p className="mt-2 text-sm text-red-700/80">
                {t(
                  "globalSettings.deleteWorkspaceDesc",
                  "This action is permanent. All projects, specs, and history will be removed.",
                )}
              </p>
              <button className="mt-4 rounded-md bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-700">
                {t("globalSettings.deleteWorkspaceBtn", "Delete workspace")}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function Integrations() {
  return (
    <div className="max-w-2xl space-y-4">
      <GitHubOAuthCard />
    </div>
  );
}

/* ============== PROJECT SETTINGS ============== */
