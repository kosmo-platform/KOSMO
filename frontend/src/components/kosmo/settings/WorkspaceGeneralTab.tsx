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

import {
  CodingAgentsTab,
  ProjectMonitoring,
  AgentRow,
  AgentPicker,
  AgentPickerInner,
  PromptEditorModal,
  buildUsage,
} from "@/components/kosmo/agents";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";

export function WorkspaceGeneralTab() {
  const { t } = useTranslation();
  const [theme, setTheme] = useLocal<"light" | "dark">("kosmo_theme", "light");
  const currentLang = i18n.language?.startsWith("en") ? "en" : "es";

  return (
    <div className="max-w-3xl space-y-6">
      <Card>
        <h3 className="font-semibold flex items-center gap-2">
          <Globe className="h-4 w-4 text-indigo-500" />{" "}
          {t("globalSettings.localization", "Localización")}
        </h3>
        <p className="mt-1 text-sm text-muted-foreground">
          {t("globalSettings.localizationDesc", "Se aplican a la interfaz de KOSMO.")}
        </p>
        <div className="mt-5 grid gap-4 md:grid-cols-2">
          <PField label={t("globalSettings.language", "Idioma")}>
            <select
              id="settings-language"
              value={currentLang}
              onChange={(e) => {
                const language = e.target.value;
                i18n.changeLanguage(language);
                localStorage.setItem("kosmo_lang", language);
              }}
              className={inputCls}
            >
              <option value="es">{t("common.spanish", "Español")}</option>
              <option value="en">{t("common.english", "English")}</option>
            </select>
          </PField>
          <PField label={t("globalSettings.defaultTheme", "Tema por defecto")}>
            <select
              id="settings-theme"
              value={theme}
              onChange={(e) => setTheme(e.target.value as "light" | "dark")}
              className={inputCls}
            >
              <option value="light">{t("common.light", "Claro")}</option>
              <option value="dark">{t("common.dark", "Oscuro")}</option>
            </select>
          </PField>
        </div>
        <p className="mt-4 text-xs text-muted-foreground">
          {t("globalSettings.autoSaved", "Los cambios se aplican de inmediato.")}
        </p>
      </Card>
    </div>
  );
}
