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
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api/client";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { usePromptTemplate } from "@/hooks/use-prompt-template";
import {
  useDeletedProjects,
  useGenerated,
  useProjectDisplayName,
  useProjectSpecs,
  useVisibleProjects,
  useProjectById,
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
import { ProjectGeneralTab } from "@/components/kosmo/settings/ProjectGeneralTab";
import { StandardsTab } from "@/components/kosmo/settings/StandardsTab";
import { ProjectDangerZone } from "@/components/kosmo/modals/ProjectDangerZone";

export function ProjectSettings({
  projectId,
  tab,
  onTab,
  onOpenApiKeys,
  onDeleted,
}: {
  projectId: string;
  tab: string;
  onTab: (t: string) => void;
  onOpenApiKeys: () => void;
  onDeleted: (projectName: string) => void;
}) {
  const { t } = useTranslation();
  const tabKeys = [
    "General",
    "Constitution",
    "Repository",
    "Coding Agents",
    "Monitoring",
    "Danger Zone",
  ];
  const tabLabels: Record<string, string> = {
    General: t("projectSettings.tabGeneral", "General"),
    Constitution: t("projectSettings.tabConstitution", "Constitución / Estándares"),
    Repository: t("projectSettings.tabRepository", "Repository"),
    "Coding Agents": t("projectSettings.tabCodingAgents", "Coding Agents"),
    Monitoring: t("projectSettings.tabMonitoring", "Monitoring"),
    "Danger Zone": t("projectSettings.tabDangerZone", "Danger Zone"),
  };
  const project = useProjectById(projectId);
  const [agents, setAgents] = useProjectAgents(projectId);
  return (
    <div className="flex h-full">
      <InnerSidebar
        title={`${project.name} · ${t("projectSettings.title", "Settings")}`}
        tabs={tabKeys}
        active={tab}
        onSelect={onTab}
        tabLabels={tabLabels}
      />
      <div className="flex-1 overflow-y-auto px-10 py-8">
        <h1 className="text-2xl font-semibold tracking-tight">{tabLabels[tab] || tab}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {t("projectSettings.subtitle", "Project-scoped configuration for {{name}}.", {
            name: project.name,
          })}
        </p>
        <div className="mt-8">
          {tab === "General" && <ProjectGeneralTab projectId={projectId} />}
          {tab === "Constitution" && <StandardsTab projectId={projectId} />}
          {tab === "Repository" && <RepositoryTab projectId={projectId} />}
          {tab === "Coding Agents" && (
            <CodingAgentsTab
              agents={agents}
              setAgents={setAgents}
              scope="project"
              scopeId={projectId}
              onOpenApiKeys={onOpenApiKeys}
            />
          )}
          {tab === "Monitoring" && <ProjectMonitoring projectId={projectId} agents={agents} />}
          {tab === "Danger Zone" && (
            <ProjectDangerZone projectId={projectId} onDeleted={onDeleted} />
          )}
        </div>
      </div>
    </div>
  );
}

type GitRepoInfo = {
  id: number;
  name: string;
  full_name: string;
  private: boolean;
  html_url: string;
  updated_at?: string;
};

export function RepositoryTab({ projectId }: { projectId: string }) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const [linkedRepo, setLinkedRepo] = useLocal<GitRepoInfo | null>(
    `kosmo.project.${projectId}.git.repo`,
    null,
  );
  const [branch, setBranch] = useLocal<string>(`kosmo.project.${projectId}.git.branch`, "main");
  const [repos, setRepos] = useState<GitRepoInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [repoInput, setRepoInput] = useState("");

  const fetchRepos = async () => {
    if (!session) return;
    setLoading(true);
    try {
      const res = await apiClient.get<GitRepoInfo[]>("/github/repos", session.access_token);
      setRepos(res);
    } catch {
    } finally {
      setLoading(false);
    }
  };

  const handleLink = () => {
    const found = repos.find((r) => r.full_name === repoInput);
    if (found) setLinkedRepo(found);
  };

  return (
    <Card>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <GitBranch className="h-4 w-4 text-muted-foreground" />
          <h3 className="font-semibold">{t("projectSettings.linkedRepo", "Linked repository")}</h3>
        </div>
        {linkedRepo ? (
          <Badge tone="green">Vinculado</Badge>
        ) : (
          <Badge tone="slate">{t("globalSettings.notConnected", "Not connected")}</Badge>
        )}
      </div>

      {linkedRepo ? (
        <div className="mt-4">
          <div className="flex items-center gap-3 rounded-lg border border-border bg-slate-50 p-3">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-slate-900 text-white">
              <Github className="h-4 w-4" />
            </div>
            <div className="flex-1">
              <div className="text-sm font-medium">{linkedRepo.full_name}</div>
              <div className="flex items-center gap-2 mt-0.5">
                <span className="text-[11px] font-mono text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                  {branch}
                </span>
                {linkedRepo.private && (
                  <span className="text-[10px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                    Privado
                  </span>
                )}
              </div>
            </div>
            <a
              href={linkedRepo.html_url}
              target="_blank"
              rel="noreferrer"
              className="text-xs text-indigo-600 hover:text-indigo-700 font-medium"
            >
              Abrir
            </a>
          </div>
          <div className="mt-4">
            <label className="text-xs font-medium text-slate-600">
              {t("projectSettings.defaultBranch", "Default branch")}
            </label>
            <select
              value={branch}
              onChange={(e) => setBranch(e.target.value)}
              className="mt-1 w-full rounded-md border border-border px-3 py-2 text-sm bg-card"
            >
              <option>main</option>
              <option>develop</option>
              <option>staging</option>
            </select>
          </div>
          <div className="mt-5 flex justify-end">
            <button
              onClick={() => setLinkedRepo(null)}
              className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2 text-sm font-medium text-red-700 hover:bg-red-100"
            >
              Desvincular
            </button>
          </div>
        </div>
      ) : (
        <>
          <p className="mt-1 text-sm text-muted-foreground">
            {t(
              "projectSettings.linkedRepoDesc",
              "Link this project to a GitHub repository so KOSMO can read and write code.",
            )}
          </p>
          <div className="mt-5">
            <label className="text-xs font-medium text-slate-600">
              {t("projectSettings.repository", "Repository")}
            </label>
            <div className="mt-1 flex gap-2">
              <select
                value={repoInput}
                onChange={(e) => setRepoInput(e.target.value)}
                onClick={() => {
                  if (repos.length === 0) fetchRepos();
                }}
                className="flex-1 rounded-md border border-border px-3 py-2 text-sm bg-card"
              >
                <option value="">— Seleccionar repositorio —</option>
                {loading && <option disabled>Cargando…</option>}
                {repos.map((r) => (
                  <option key={r.id} value={r.full_name}>
                    {r.full_name}
                    {r.private ? " (privado)" : ""}
                  </option>
                ))}
              </select>
              <button
                onClick={handleLink}
                disabled={!repoInput}
                className="rounded-md bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {t("projectSettings.linkRepository", "Link repository")}
              </button>
            </div>
          </div>
        </>
      )}
    </Card>
  );
}
