import { ProjectLanguageField } from "@/components/kosmo/common/ProjectLanguageField";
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
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { usePromptTemplate } from "@/hooks/use-prompt-template";
import { useTranslation } from "react-i18next";
import {
  useDeletedProjects,
  useGenerated,
  useProjectDisplayName,
  useProjectSpecs,
  useVisibleProjects,
  useProjectById,
  useUpdateProject,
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

import {
  CodingAgentsTab,
  ProjectMonitoring,
  AgentRow,
  AgentPicker,
  AgentPickerInner,
  PromptEditorModal,
} from "@/components/kosmo/agents";

export function ProjectGeneralTab({ projectId }: { projectId: string }) {
  const { t } = useTranslation();
  const project = useProjectById(projectId);
  const update = useUpdateProject(projectId);
  const [name, setName] = useState(project.name);
  const [desc, setDesc] = useState(project.description);
  const [tagsStr, setTagsStr] = useState(project.tags.join(", "));
  const projectTagsStr = project.tags.join(",");

  useEffect(() => {
    setName(project.name);
    setDesc(project.description);
    setTagsStr(project.tags.join(", "));
  }, [project.id, project.name, project.description, projectTagsStr, project.tags]);

  useEffect(() => {
    if (!project.id || !project.name) return;
    const tags = tagsStr
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    const changed =
      name !== project.name ||
      desc !== project.description ||
      JSON.stringify(tags) !== JSON.stringify(project.tags);
    if (!changed) return;
    const t = setTimeout(() => {
      update.mutate({ name, description: desc, tags });
    }, 600);
    return () => clearTimeout(t);
  }, [name, desc, tagsStr, project.id, project.name, project.description, project.tags, update]);
  return (
    <div className="max-w-3xl space-y-6">
      <Card>
        <h3 className="font-semibold flex items-center gap-2">
          <Wrench className="h-4 w-4 text-indigo-500" />{" "}
          {t("projectSettings.generalInfo", "General information")}
        </h3>
        <p className="mt-1 text-sm text-muted-foreground">
          {t("projectSettings.generalInfoDesc", "Identify and describe the project.")}
        </p>
        <div className="mt-5">
          <PField label={t("projectSettings.projectName", "Project name")}>
            <input value={name} onChange={(e) => setName(e.target.value)} className={inputCls} />
            <div className="mt-1 flex justify-end">
              <span
                className={`text-[11px] tabular-nums ${
                  name.length > 120
                    ? "text-rose-600 dark:text-rose-400 font-medium"
                    : "text-muted-foreground"
                }`}
              >
                {name.length} / 120
              </span>
            </div>
          </PField>
        </div>
        <div className="mt-4">
          <PField label={t("projectSettings.description", "Project description")}>
            <textarea
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              rows={3}
              className={inputCls}
            />
            <div className="mt-1 flex justify-end">
              <span
                className={`text-[11px] tabular-nums ${
                  desc.length > 2000
                    ? "text-rose-600 dark:text-rose-400 font-medium"
                    : "text-muted-foreground"
                }`}
              >
                {desc.length} / 2000
              </span>
            </div>
          </PField>
        </div>
        <div className="mt-4">
          <PField label={t("projectSettings.tags", "Tags (comma-separated)")}>
            <input
              value={tagsStr}
              onChange={(e) => setTagsStr(e.target.value)}
              placeholder={t("projectSettings.tagsPlaceholder")}
              className={inputCls}
            />
          </PField>
        </div>
      </Card>

      <Card>
        <ProjectLanguageField
          id="project-content-language"
          value={project.contentLanguage ?? "es"}
          disabled={update.isPending || !project.name}
          onChange={(targetLanguage) => {
            if (targetLanguage === (project.contentLanguage ?? "es")) return;
            // Preserve the persisted selection until consent and translation succeed.
            window.dispatchEvent(
              new CustomEvent("kosmo:translate-project", {
                detail: { projectId, targetLanguage, intent: "project-language" },
              }),
            );
          }}
          existingProject
        />
      </Card>

      <div className="flex items-center justify-between">
        <p className="text-[11px] text-slate-400">
          {t(
            "projectSettings.autoSaveHint",
            "Changes are saved automatically, but you can also save them here.",
          )}
        </p>
        <button
          onClick={() => {
            const tags = tagsStr
              .split(",")
              .map((t) => t.trim())
              .filter(Boolean);
            update.mutate({ name, description: desc, tags });
          }}
          disabled={update.isPending}
          className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
        >
          <Save className="h-4 w-4" />{" "}
          {update.isPending
            ? t("common.saving", "Saving...")
            : t("common.saveChanges", "Save changes")}
        </button>
      </div>
    </div>
  );
}

/* ============== PROJECT DANGER ZONE ============== */
