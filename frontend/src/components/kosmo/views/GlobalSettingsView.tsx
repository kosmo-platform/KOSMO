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
  const tabKeys = ["General", "API Keys", "Coding Agents", "Integrations", "Global Monitoring"];
  const tabLabels: Record<string, string> = {
    General: t("globalSettings.tabGeneral", "General"),
    "API Keys": t("globalSettings.tabApiKeys", "API Keys"),
    "Coding Agents": t("globalSettings.tabCodingAgents", "Coding Agents"),
    Integrations: t("globalSettings.tabIntegrations", "Integrations"),
    "Global Monitoring": t("globalSettings.tabMonitoring", "Global Monitoring"),
  };
  const activeTab = tabKeys.includes(tab) ? tab : "General";
  const [prefs, setPrefs] = useAgentPrefs();
  return (
    <div className="flex h-full">
      <InnerSidebar
        title={t("globalSettings.title", "Workspace Settings")}
        tabs={tabKeys}
        active={activeTab}
        onSelect={onTab}
        tabLabels={tabLabels}
      />
      <div className="flex-1 overflow-y-auto px-10 py-8">
        {activeTab !== "Coding Agents" && (
          <>
            <h1 className="text-2xl font-semibold tracking-tight">
              {tabLabels[activeTab] || activeTab}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("globalSettings.subtitle", "Manage settings across your entire KOSMO workspace.")}
            </p>
          </>
        )}
        <div className={activeTab === "Coding Agents" ? "" : "mt-8"}>
          {activeTab === "Global Monitoring" && <GlobalMonitoringTab />}
          {activeTab === "Integrations" && <Integrations />}
          {activeTab === "API Keys" && <ApiKeysTab />}
          {activeTab === "Coding Agents" && (
            <CodingAgentsTab
              agents={prefs}
              setAgents={setPrefs}
              scope="global"
              scopeId="global"
              onOpenApiKeys={onOpenApiKeys}
            />
          )}
          {activeTab === "General" && <WorkspaceGeneralTab />}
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
