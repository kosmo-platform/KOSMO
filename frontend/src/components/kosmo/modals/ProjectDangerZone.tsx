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

import {
  CodingAgentsTab,
  ProjectMonitoring,
  AgentRow,
  AgentPicker,
  AgentPickerInner,
  PromptEditorModal,
  buildUsage,
} from "@/components/kosmo/agents";

import { useAuth } from "@/hooks/use-auth";
import { deleteProject } from "@/lib/api/api";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";

export function ProjectDangerZone({
  projectId,
  onDeleted,
}: {
  projectId: string;
  onDeleted: (projectName: string) => void;
}) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const project = useProjectById(projectId);
  const [deleted, setDeleted] = useDeletedProjects();
  const [confirm, setConfirm] = useState("");
  const [isDeleting, setIsDeleting] = useState(false);
  const canDelete = !!project.name && confirm.trim() === project.name;

  const handleDelete = async () => {
    if (!canDelete || isDeleting) return;
    setIsDeleting(true);

    try {
      if (token) {
        await deleteProject(token, projectId);
      }
    } catch (err) {
      console.error("Error soft-deleting project in backend:", err);
    }

    setTimeout(() => {
      const pName = project.name || t("projectSettings.projectFallbackName", "Project");
      setDeleted([...deleted, projectId]);
      setIsDeleting(false);
      onDeleted(pName);
    }, 1200);
  };

  return (
    <div className="max-w-3xl">
      {/* Deleting Progress Modal Overlay */}
      {isDeleting && (
        <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-slate-900/60 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-2xl flex flex-col items-center text-center animate-in zoom-in-95 duration-200">
            <div className="relative mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-red-50 text-red-600 dark:bg-red-950/50">
              <RefreshCw className="h-7 w-7 animate-spin text-red-600" />
            </div>
            <h3 className="text-lg font-bold text-slate-800 dark:text-slate-100">
              {t("projectSettings.deletingProject", "Deleting project...")}
            </h3>
            <p className="mt-1.5 text-sm text-slate-500 dark:text-slate-400">
              {t(
                "projectSettings.deletingProjectDesc",
                "Deleting documents, specifications, and data for",
              )}{" "}
              <span className="font-semibold text-slate-700 dark:text-slate-200">
                {project.name}
              </span>
              .
            </p>
            <div className="mt-5 w-full bg-slate-100 dark:bg-slate-800 rounded-full h-1.5 overflow-hidden">
              <div className="bg-red-500 h-full w-full animate-pulse" />
            </div>
          </div>
        </div>
      )}

      <Card className="border-red-200 bg-red-50/40">
        <h3 className="font-semibold flex items-center gap-2 text-red-700">
          <AlertTriangle className="h-4 w-4" /> {t("projectSettings.dangerZone", "Danger Zone")}
        </h3>
        <p className="mt-2 text-sm text-red-700/80">
          {t(
            "projectSettings.deleteProjectDesc",
            "Deleting this project will remove all its specs, documents, agent configuration, and associated prompts. This action cannot be undone.",
          )}
        </p>
        <div className="mt-5">
          <label className="text-xs font-medium text-red-700">
            {t("projectSettings.typeToConfirm", "Type")}{" "}
            <span className="font-mono font-semibold">{project.name}</span>{" "}
            {t("projectSettings.toConfirm", "to confirm")}
          </label>
          <input
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            placeholder={project.name}
            disabled={isDeleting}
            className="mt-1 w-full max-w-sm rounded-md border border-red-200 bg-card px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500/30 focus:border-red-500 disabled:opacity-50"
          />
        </div>
        <div className="mt-5 flex justify-end">
          <button
            onClick={handleDelete}
            disabled={!canDelete || isDeleting}
            className="inline-flex items-center gap-1.5 rounded-md bg-red-600 px-3.5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-red-700 disabled:opacity-40 disabled:cursor-not-allowed transition"
          >
            {isDeleting ? (
              <RefreshCw className="h-4 w-4 animate-spin" />
            ) : (
              <Trash2 className="h-4 w-4" />
            )}
            {isDeleting
              ? t("projectSettings.deleting", "Deleting...")
              : t("projectSettings.deleteProject", "Delete project")}
          </button>
        </div>
      </Card>
    </div>
  );
}
