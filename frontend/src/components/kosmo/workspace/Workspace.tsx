import { authenticatedFetch } from "@/lib/api/client";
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
  Check,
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
  FileDiff,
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
  Map,
  HelpCircle,
  ClipboardCheck,
  Loader2,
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
import { DOCS, SPEC_DOCS, STAGE_COLORS } from "@/lib/constants";
import { docKey, generatedKey } from "@/lib/storage";
import { mdToHtml } from "@/lib/markdown";
import { useLocal } from "@/hooks/use-local";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { useProjectGithub } from "@/hooks/use-project-github";
import { usePromptTemplate } from "@/hooks/use-prompt-template";
import { useAuth } from "@/hooks/use-auth";
import { useTranslation } from "react-i18next";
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

import { DocOutline } from "@/components/kosmo/workspace/DocOutline";
import { PhaseEditor, phaseInitialHtml } from "@/components/kosmo/workspace/PhaseEditor";
import { VibeChat } from "@/components/kosmo/workspace/VibeChat";
import { AgentWorkingModal } from "@/components/kosmo/workspace/AgentWorkingModal";
import { DesignPhaseView } from "@/components/kosmo/workspace/DesignPhaseView";
import { CodeGenView } from "@/components/kosmo/workspace/CodeGenView";
import { SpecsOverview } from "@/components/kosmo/workspace/SpecsOverview";
import { GitPanelModal } from "@/components/kosmo/modals/GitPanelModal";
import { DiffViewerModal, type ProposalData } from "@/components/kosmo/workspace/DiffViewerModal";
import {
  ApplyingProposalModal,
  type ApplyStepItem,
} from "@/components/kosmo/workspace/ApplyingProposalModal";
import {
  ArchitecturalAuditModal,
  type ArchitectureAlertData,
} from "@/components/kosmo/workspace/ArchitecturalAuditModal";
import { ChecklistPanel } from "@/components/kosmo/workspace/ChecklistPanel";
import { ClarifyModal } from "@/components/kosmo/workspace/ClarifyModal";
import { AnalyzeReportModal } from "@/components/kosmo/workspace/AnalyzeReportModal";
import { useCodeGen, resumeFromServer } from "@/hooks/use-codegen";
import { useProjectLock, type ProjectSpecRef } from "@/hooks/use-project-lock";
import { useCodegenSettings } from "@/hooks/use-codegen-settings";
import { toast } from "sonner";
import {
  applyClarifyBatch,
  applyAnalyzeRemediations,
  applyChecklistRemediations,
} from "@/lib/api/api";
import { apiClient } from "@/lib/api/client";

export type DocSlot = { specId: string | null; specName: string | null; doc: DocKey };

export function buildSequence(specs: SpecRef[]): DocSlot[] {
  const seq: DocSlot[] = [
    { specId: null, specName: null, doc: "brief" },
    { specId: null, specName: null, doc: "roadmap" },
    { specId: null, specName: null, doc: "specs" },
  ];
  for (const s of specs)
    for (const d of SPEC_DOCS) seq.push({ specId: s.id, specName: s.name, doc: d });
  return seq;
}

function getSavedProposal(pId: string, dKey: string, sId?: string | null): ProposalData | null {
  if (!pId || !dKey) return null;
  const key = `kosmo.proposal.${pId}.${dKey}.${sId || "global"}`;
  try {
    const saved = localStorage.getItem(key);
    if (saved) {
      const parsed = JSON.parse(saved);
      if (parsed && parsed.id && (parsed.status === "pending" || !parsed.status)) {
        const expectedDoc = dKey === "discovery" ? "brief" : dKey;
        const propDoc = parsed.doc_key === "discovery" ? "brief" : parsed.doc_key || expectedDoc;
        if (propDoc === expectedDoc && (parsed.spec_id || null) === (sId || null)) {
          return parsed;
        } else {
          // Stale / leaked cross-phase proposal -> clean it up immediately
          localStorage.removeItem(key);
        }
      }
    }
  } catch {}
  return null;
}

function parseSpecsMarkdown(
  markdown: string,
): { name: string; description: string; dependencies?: string }[] {
  const parsedSpecs: { name: string; description: string; dependencies?: string }[] = [];
  if (!markdown || !markdown.trim()) return parsedSpecs;

  const lines = markdown.split("\n");
  let currentSpec: { name: string; description: string; dependencies?: string } | null = null;
  let currentDescLines: string[] = [];
  let currentDepsLines: string[] = [];
  let mode: "desc" | "deps" | "none" = "none";

  for (const line of lines) {
    const headerMatch = line.match(/^#{2,3}\s+(?:\d+[.-]\s*)?(.+)/);
    if (headerMatch) {
      const title = headerMatch[1].trim();
      if (
        title.toLowerCase().includes("especificaciones") ||
        title.toLowerCase().includes("módulos identificados") ||
        title.toLowerCase().includes("matriz de dependencias")
      ) {
        continue;
      }

      if (currentSpec) {
        currentSpec.description = currentDescLines.join(" ").trim();
        if (currentDepsLines.length > 0) {
          currentSpec.dependencies = currentDepsLines.join(" ").trim();
        }
        parsedSpecs.push(currentSpec);
      }

      currentSpec = { name: title, description: "", dependencies: "Ninguna" };
      currentDescLines = [];
      currentDepsLines = [];
      mode = "desc";
      continue;
    }

    if (!currentSpec) continue;

    if (line.match(/^\s*-\s*\*\*Dependencias:\*\*/i) || line.match(/^\s*\*\*Dependencias:\*\*/i)) {
      mode = "deps";
      const depVal = line
        .replace(/^\s*-\s*\*\*Dependencias:\*\*/i, "")
        .replace(/^\s*\*\*Dependencias:\*\*/i, "")
        .trim();
      if (depVal) currentDepsLines.push(depVal);
      continue;
    }

    if (line.match(/^\s*-\s*\*\*Descripción:\*\*/i) || line.match(/^\s*\*\*Descripción:\*\*/i)) {
      mode = "desc";
      const descVal = line
        .replace(/^\s*-\s*\*\*Descripción:\*\*/i, "")
        .replace(/^\s*\*\*Descripción:\*\*/i, "")
        .trim();
      if (descVal) currentDescLines.push(descVal);
      continue;
    }

    if (mode === "deps") {
      if (line.trim()) currentDepsLines.push(line.trim());
    } else if (mode === "desc") {
      if (line.trim()) currentDescLines.push(line.trim());
    }
  }

  if (currentSpec) {
    currentSpec.description = currentDescLines.join(" ").trim();
    if (currentDepsLines.length > 0) {
      currentSpec.dependencies = currentDepsLines.join(" ").trim();
    }
    parsedSpecs.push(currentSpec);
  }

  return parsedSpecs;
}

export function Workspace({
  projectId,
  specId,
  doc,
  autoStartBrief = false,
  onNav,
  onHome,
  chatOpen,
  onToggleChat,
  onCloseChat,
  gitOpen,
  onToggleGit,
  onOpenSettings,
  onOpenAgents,
  onOpenRepository,
}: {
  projectId: string;
  specId: string | null;
  doc: DocKey;
  autoStartBrief?: boolean;
  onNav: (specId: string | null, doc: DocKey) => void;
  onHome: () => void;
  chatOpen: boolean;
  onToggleChat: () => void;
  onCloseChat: () => void;
  gitOpen: boolean;
  onToggleGit: () => void;
  onOpenSettings?: () => void;
  onOpenAgents?: () => void;
  onOpenRepository?: () => void;
}) {
  const { session } = useAuth();
  const { t } = useTranslation();
  const token = session?.access_token ?? null;
  const [agents] = useProjectAgents(projectId);
  const project = useProjectById(projectId);
  const [specs] = useProjectSpecs(projectId);
  const {
    repoName: gitRepoName,
    linked: gitLinked,
    patConfigured,
    githubConnected,
    isLoading: gitLoading,
  } = useProjectGithub(projectId);
  const [generated, setGenerated, { isLoaded: generatedLoaded }] = useGenerated(projectId);
  const [working, setWorking] = useState<null | {
    specId: string | null;
    doc: DocKey;
    mode: "generate" | "regenerate" | "generate-specs";
    toLabel: string;
    navigateOnDone?: boolean;
  }>(null);
  const [outlineOpen, setOutlineOpen] = useState<boolean>(true);
  const [editorKey, setEditorKey] = useState(0);
  const [checklistOpen, setChecklistOpen] = useState<boolean>(false);
  const [clarifyOpen, setClarifyOpen] = useState<boolean>(false);
  const [analyzeOpen, setAnalyzeOpen] = useState<boolean>(false);
  const codeGen = useCodeGen();
  const settings = useCodegenSettings();
  const lock = useProjectLock(projectId, specs as ProjectSpecRef[]);
  const autoStartedRef = useRef<string | null>(null);

  // Reanudación robusta: si el estado global está idle, recuperar el run activo del servidor
  // (protege contra Ctrl+Shift+R / storage limpio; el snapshot de localStorage es vía rápida).
  useEffect(() => {
    if (!projectId) return;
    void resumeFromServer(projectId);
    // El estado global de codegen pertenece a OTRO proyecto (p.ej. proyecto recién borrado y
    // uno nuevo creado): limpiar el snapshot para no mostrar commit/repo viejos en este proyecto.
    // Si hay una generación ACTIVA se conserva (el widget global debe seguir streameando ese run).
    if (codeGen.status !== "generating" && codeGen.projectId && codeGen.projectId !== projectId) {
      codeGen.resetState();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // Guard de modo bloqueante: si este proyecto está generando código, no permitir estar en el workspace
  useEffect(() => {
    const isBlocking = settings.lock_mode !== "read-only" && settings.lock_mode !== "free";
    if (codeGen.isGenerating && codeGen.projectId === projectId && isBlocking) {
      toast.info(t("codegen.projectAccessBlocked"));
      onHome();
    }
  }, [codeGen.isGenerating, codeGen.projectId, projectId, settings.lock_mode, onHome, t]);

  const [activeProposal, setActiveProposal] = useState<ProposalData | null>(() => {
    return getSavedProposal(projectId, doc, specId);
  });

  useEffect(() => {
    setActiveProposal(getSavedProposal(projectId, doc, specId));
  }, [projectId, doc, specId]);
  const [diffModalProposal, setDiffModalProposal] = useState<ProposalData | null>(null);
  const [auditModalAlert, setAuditModalAlert] = useState<ArchitectureAlertData | null>(null);
  const [proposalStatusUpdate, setProposalStatusUpdate] = useState<{
    id: string;
    status: "applied" | "discarded";
  } | null>(null);

  const [applyingModalState, setApplyingModalState] = useState<{
    isOpen: boolean;
    steps: ApplyStepItem[];
    progress: number;
    isFinished: boolean;
  }>({
    isOpen: false,
    steps: [],
    progress: 0,
    isFinished: false,
  });

  const handleApplyProposal = async (prop: ProposalData | string) => {
    const proposalObj: ProposalData =
      typeof prop === "string"
        ? {
            id: "temp",
            doc_key: slot.doc,
            summary: "Actualización de contenido",
            proposed_content: prop,
            original_content: currentDocContent,
            changes: [],
            downstream_impacts: [],
          }
        : prop;

    const downstreamValid = (proposalObj.downstream_impacts || []).filter(
      (imp) => imp.impact_level !== "sin_cambio" && imp.proposed_content,
    );

    const totalStepsCount = 1 + downstreamValid.length;

    const initialSteps: ApplyStepItem[] = [
      {
        id: "primary",
        label: `Guardando ${DOCS[slot.doc]?.sub || slot.doc}${slot.specName ? ` · ${slot.specName}` : ""}`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "running",
      },
      ...downstreamValid.map((imp, idx) => ({
        id: `downstream_${idx}_${imp.doc_key}_${imp.spec_id || "global"}`,
        label: imp.name || `Actualizando ${imp.doc_key}`,
        doc_key: imp.doc_key,
        spec_name: imp.spec_name,
        status: "pending" as const,
      })),
    ];

    setApplyingModalState({
      isOpen: true,
      steps: initialSteps,
      progress: 10,
      isFinished: false,
    });

    // 1. Apply primary document
    try {
      const primaryContent = proposalObj.proposed_content;
      const htmlContent = primaryContent.trim().startsWith("<")
        ? primaryContent
        : mdToHtml(primaryContent);

      const storageKey = `kosmo.phase.${projectId}.${currentKey}`;
      localStorage.setItem(storageKey, htmlContent);
      setCurrentDocContent(htmlContent);

      if (slot.doc === "specs") {
        const parsedSpecs = parseSpecsMarkdown(primaryContent);
        if (parsedSpecs.length > 0 && token) {
          const backendUrl =
            (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
            "http://localhost:8000";
          try {
            const res = await authenticatedFetch(
              `${backendUrl}/api/v1/projects/${projectId}/specs/sync`,
              {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify({ specs: parsedSpecs }),
              },
            );
            if (res.ok) {
              const data = await res.json();
              const updatedSpecs = data?.specs && data.specs.length > 0 ? data.specs : parsedSpecs;
              try {
                localStorage.setItem(`kosmo.mock.specs.${projectId}`, JSON.stringify(updatedSpecs));
              } catch {}
              window.dispatchEvent(
                new CustomEvent("kosmo:specs_updated", {
                  detail: { projectId, specs: updatedSpecs },
                }),
              );
            }
          } catch (err) {
            console.error("Failed to sync specs with backend:", err);
          }
        }
      }

      if (slot.doc === "design") {
        try {
          const apollonKey = `kosmo.apollon.${projectId}.${slot.specId ? `${slot.specId}_design` : "design"}`;
          let model = null;
          try {
            model = JSON.parse(primaryContent);
          } catch {
            const { parseApollonDesign } = await import("@/lib/apollon-parser");
            model = parseApollonDesign(primaryContent);
          }
          if (model && Array.isArray(model.nodes) && model.nodes.length > 0) {
            localStorage.setItem(apollonKey, JSON.stringify(model));
          }
        } catch (e) {
          console.warn("Could not sync Apollon model in localStorage:", e);
        }
      }

      if (token) {
        const realDocKey = (slot.doc as string) === "discovery" ? "brief" : slot.doc;
        await apiClient.put(
          `/projects/${projectId}/documents/${realDocKey}`,
          { content: primaryContent, spec_id: slot.specId || null },
          token,
        );
      }

      setGenerated((prev) => ({ ...prev, [currentKey]: true }));

      // Update primary step to completed
      setApplyingModalState((prev) => ({
        ...prev,
        progress: Math.round((1 / totalStepsCount) * 85),
        steps: prev.steps.map((s, i) =>
          i === 0 ? { ...s, status: "completed" } : i === 1 ? { ...s, status: "running" } : s,
        ),
      }));
    } catch (err) {
      console.error("[handleApplyProposal] Error applying primary doc:", err);
      setApplyingModalState((prev) => ({
        ...prev,
        steps: prev.steps.map((s, i) => (i === 0 ? { ...s, status: "error" } : s)),
      }));
    }

    // 2. Apply downstream impacts sequentially
    for (let i = 0; i < downstreamValid.length; i++) {
      const impact = downstreamValid[i];
      const stepIndex = i + 1;

      setApplyingModalState((prev) => ({
        ...prev,
        steps: prev.steps.map((s, idx) => (idx === stepIndex ? { ...s, status: "running" } : s)),
      }));

      try {
        const htmlContent = impact.proposed_content.trim().startsWith("<")
          ? impact.proposed_content
          : mdToHtml(impact.proposed_content);

        const impactKey = docKey(impact.spec_id, impact.doc_key as DocKey);
        const storageKey = `kosmo.phase.${projectId}.${impactKey}`;
        localStorage.setItem(storageKey, htmlContent);

        if (token && impact.doc_key !== "specs") {
          const realImpactDocKey = impact.doc_key === "discovery" ? "brief" : impact.doc_key;
          await apiClient.put(
            `/projects/${projectId}/documents/${realImpactDocKey}`,
            { content: impact.proposed_content, spec_id: impact.spec_id },
            token,
          );
        }

        if (impact.doc_key === "specs") {
          const parsedSpecs = parseSpecsMarkdown(impact.proposed_content);
          if (parsedSpecs.length > 0 && token) {
            const backendUrl =
              (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
              "http://localhost:8000";
            try {
              const res = await authenticatedFetch(
                `${backendUrl}/api/v1/projects/${projectId}/specs/sync`,
                {
                  method: "POST",
                  headers: {
                    "Content-Type": "application/json",
                    Authorization: `Bearer ${token}`,
                  },
                  body: JSON.stringify({ specs: parsedSpecs }),
                },
              );
              if (res.ok) {
                const data = await res.json();
                const updatedSpecs =
                  data?.specs && data.specs.length > 0 ? data.specs : parsedSpecs;
                try {
                  localStorage.setItem(
                    `kosmo.mock.specs.${projectId}`,
                    JSON.stringify(updatedSpecs),
                  );
                } catch {}
                window.dispatchEvent(
                  new CustomEvent("kosmo:specs_updated", {
                    detail: { projectId, specs: updatedSpecs },
                  }),
                );
              }
            } catch (err) {
              console.error("Failed to sync specs with backend:", err);
            }
          }
        }

        if (impact.doc_key === "design") {
          try {
            const apollonKey = `kosmo.apollon.${projectId}.${impact.spec_id ? `${impact.spec_id}_design` : "design"}`;
            let model = null;
            try {
              model = JSON.parse(impact.proposed_content);
            } catch {
              const { parseApollonDesign } = await import("@/lib/apollon-parser");
              model = parseApollonDesign(impact.proposed_content);
            }
            if (model && Array.isArray(model.nodes) && model.nodes.length > 0) {
              localStorage.setItem(apollonKey, JSON.stringify(model));
            }
          } catch (e) {
            console.warn("Could not sync downstream Apollon model in localStorage:", e);
          }
        }

        setGenerated((prev) => ({ ...prev, [impactKey]: true }));

        const nextRunningIdx = stepIndex + 1;
        setApplyingModalState((prev) => ({
          ...prev,
          progress: Math.round(((stepIndex + 1) / totalStepsCount) * 85),
          steps: prev.steps.map((s, idx) =>
            idx === stepIndex
              ? { ...s, status: "completed" }
              : idx === nextRunningIdx
                ? { ...s, status: "running" }
                : s,
          ),
        }));
      } catch (impErr) {
        console.error(
          `[handleApplyProposal] Error applying downstream impact for ${impact.doc_key}:`,
          impErr,
        );
        setApplyingModalState((prev) => ({
          ...prev,
          steps: prev.steps.map((s, idx) => (idx === stepIndex ? { ...s, status: "error" } : s)),
        }));
      }
    }

    // 3. Mark proposal as applied and cleanup local storage proposal draft
    setActiveProposal(null);
    const key = `kosmo.proposal.${projectId}.${slot.doc}.${slot.specId || "global"}`;
    try {
      localStorage.removeItem(key);
    } catch {}

    const msgId = proposalObj.messageId || proposalObj.id;
    if (msgId) {
      setProposalStatusUpdate({ id: msgId, status: "applied" });
      if (token && !msgId.startsWith("prop_")) {
        const backendUrl =
          (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
          "http://localhost:8000";
        authenticatedFetch(`${backendUrl}/api/v1/agents/chat-messages/${msgId}/status`, {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ status: "applied" }),
        }).catch(() => {});
      }
    }

    // 4. Force editor remount to show updated content immediately
    setEditorKey((k) => k + 1);

    // 5. Complete modal state (will wait for user to click Continue)
    setApplyingModalState((prev) => ({
      ...prev,
      progress: 100,
      isFinished: true,
      steps: prev.steps.map((s) => (s.status === "running" ? { ...s, status: "completed" } : s)),
    }));
  };

  const handleDiscardProposal = async (prop: ProposalData) => {
    setActiveProposal(null);
    const key = `kosmo.proposal.${projectId}.${slot.doc}.${slot.specId || "global"}`;
    try {
      localStorage.removeItem(key);
    } catch {}

    const msgId = prop.messageId || prop.id;
    if (msgId) {
      setProposalStatusUpdate({ id: msgId, status: "discarded" });
      if (token && !msgId.startsWith("prop_")) {
        const backendUrl =
          (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
          "http://localhost:8000";
        authenticatedFetch(`${backendUrl}/api/v1/agents/chat-messages/${msgId}/status`, {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ status: "discarded" }),
        }).catch(() => {});
      }
    }
  };

  const handleApplyClarifyBatch = async (
    sessionId: string,
    approvedQuestionIds: string[],
    answersMap: Record<string, string>,
  ) => {
    if (!token || !projectId) return;

    const phaseName = t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc);
    const initialSteps: ApplyStepItem[] = [
      {
        id: "clarify_1",
        label: `Consolidando ${approvedQuestionIds.length} decisiones seleccionadas`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "completed",
      },
      {
        id: "clarify_2",
        label: `Agente IA integrando decisiones y refinando ${phaseName}`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "running",
      },
      {
        id: "clarify_3",
        label: "Persistiendo especificación refinada en la base de datos",
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "pending",
      },
      {
        id: "clarify_4",
        label: "Actualizando editor y sincronizando vista en vivo",
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "pending",
      },
    ];

    setApplyingModalState({
      isOpen: true,
      steps: initialSteps,
      progress: 35,
      isFinished: false,
    });

    try {
      const res = await applyClarifyBatch(
        token,
        projectId,
        sessionId,
        slot.doc,
        slot.specId,
        approvedQuestionIds,
        answersMap,
      );

      // Backend finished rewriting and saving
      setApplyingModalState((prev) => ({
        ...prev,
        progress: 85,
        steps: prev.steps.map((s, i) =>
          i <= 2 ? { ...s, status: "completed" } : i === 3 ? { ...s, status: "running" } : s,
        ),
      }));

      const currentKey = docKey(slot.specId, slot.doc);
      const storageKey = `kosmo.phase.${projectId}.${currentKey}`;

      if (res?.updated_content) {
        const html = mdToHtml(res.updated_content);
        setCurrentDocContent(html);
        try {
          localStorage.setItem(storageKey, html);
          window.dispatchEvent(
            new CustomEvent("kosmo:local", {
              detail: { key: storageKey, value: html },
            }),
          );
        } catch {}
      }

      setEditorKey((k) => k + 1);

      // All steps finished
      setApplyingModalState((prev) => ({
        ...prev,
        progress: 100,
        isFinished: true,
        steps: prev.steps.map((s) => ({ ...s, status: "completed" })),
      }));
    } catch (err) {
      console.error("Error applying clarify batch in workspace:", err);
      setApplyingModalState((prev) => ({
        ...prev,
        steps: prev.steps.map((s) => (s.status === "running" ? { ...s, status: "error" } : s)),
      }));
    }
  };

  const handleApplyAnalyzeRemediations = async (
    reportId: string,
    acceptedFindingIds: string[],
    remediationsMap: Record<string, string>,
  ) => {
    if (!token || !projectId) return;

    const phaseName = t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc);
    const initialSteps: ApplyStepItem[] = [
      {
        id: "analyze_1",
        label: `Consolidando ${acceptedFindingIds.length} remediaciones seleccionadas`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "completed",
      },
      {
        id: "analyze_2",
        label: `Agente IA integrando remediaciones y corrigiendo ${phaseName}`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "running",
      },
      {
        id: "analyze_3",
        label: "Persistiendo especificación corregida en la base de datos",
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "pending",
      },
      {
        id: "analyze_4",
        label: "Actualizando editor y sincronizando vista en vivo",
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "pending",
      },
    ];

    setApplyingModalState({
      isOpen: true,
      steps: initialSteps,
      progress: 35,
      isFinished: false,
    });

    try {
      const res = await applyAnalyzeRemediations(
        token,
        projectId,
        reportId,
        slot.doc,
        slot.specId,
        acceptedFindingIds,
        remediationsMap,
      );

      // Backend finished rewriting and saving
      setApplyingModalState((prev) => ({
        ...prev,
        progress: 85,
        steps: prev.steps.map((s, i) =>
          i <= 2 ? { ...s, status: "completed" } : i === 3 ? { ...s, status: "running" } : s,
        ),
      }));

      const currentKey = docKey(slot.specId, slot.doc);
      const storageKey = `kosmo.phase.${projectId}.${currentKey}`;

      if (res?.updated_content) {
        const html = mdToHtml(res.updated_content);
        setCurrentDocContent(html);
        try {
          localStorage.setItem(storageKey, html);
          window.dispatchEvent(
            new CustomEvent("kosmo:local", {
              detail: { key: storageKey, value: html },
            }),
          );
        } catch {}
      }

      setEditorKey((k) => k + 1);

      // All steps finished
      setApplyingModalState((prev) => ({
        ...prev,
        progress: 100,
        isFinished: true,
        steps: prev.steps.map((s) => ({ ...s, status: "completed" })),
      }));
    } catch (err) {
      console.error("Error applying analyze remediations in workspace:", err);
      setApplyingModalState((prev) => ({
        ...prev,
        steps: prev.steps.map((s) => (s.status === "running" ? { ...s, status: "error" } : s)),
      }));
    }
  };

  const handleApplyChecklistRemediations = async (checklistId: string, failedItemIds: string[]) => {
    if (!token || !projectId) return;

    const phaseName = t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc);
    const initialSteps: ApplyStepItem[] = [
      {
        id: "checklist_1",
        label: `Consolidando ${failedItemIds.length} criterios del checklist a corregir`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "completed",
      },
      {
        id: "checklist_2",
        label: `Agente IA remediando criterios y refinando ${phaseName}`,
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "running",
      },
      {
        id: "checklist_3",
        label: "Persistiendo especificación corregida en la base de datos",
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "pending",
      },
      {
        id: "checklist_4",
        label: "Actualizando editor y sincronizando vista en vivo",
        doc_key: slot.doc,
        spec_name: slot.specName,
        status: "pending",
      },
    ];

    setApplyingModalState({
      isOpen: true,
      steps: initialSteps,
      progress: 35,
      isFinished: false,
    });

    try {
      const res = await applyChecklistRemediations(
        token,
        projectId,
        checklistId,
        slot.doc,
        slot.specId,
        failedItemIds,
      );

      // Backend finished rewriting and saving
      setApplyingModalState((prev) => ({
        ...prev,
        progress: 85,
        steps: prev.steps.map((s, i) =>
          i <= 2 ? { ...s, status: "completed" } : i === 3 ? { ...s, status: "running" } : s,
        ),
      }));

      const currentKey = docKey(slot.specId, slot.doc);
      const storageKey = `kosmo.phase.${projectId}.${currentKey}`;

      if (res?.updated_content) {
        const html = mdToHtml(res.updated_content);
        setCurrentDocContent(html);
        try {
          localStorage.setItem(storageKey, html);
          window.dispatchEvent(
            new CustomEvent("kosmo:local", {
              detail: { key: storageKey, value: html },
            }),
          );
        } catch {}
      } else {
        // Fallback: fetch latest document from DB if not returned in response
        const { apiClient: api } = await import("@/lib/api/client");
        const docRes = await api.get<{ content: string | null; generated: boolean }>(
          `/projects/${projectId}/documents/${slot.doc}${slot.specId ? `?spec_id=${slot.specId}` : ""}`,
          token,
        );
        if (docRes?.content) {
          const html = mdToHtml(docRes.content);
          setCurrentDocContent(html);
          try {
            localStorage.setItem(storageKey, html);
            window.dispatchEvent(
              new CustomEvent("kosmo:local", {
                detail: { key: storageKey, value: html },
              }),
            );
          } catch {}
        }
      }

      setEditorKey((k) => k + 1);

      // All steps finished
      setApplyingModalState((prev) => ({
        ...prev,
        progress: 100,
        isFinished: true,
        steps: prev.steps.map((s) => ({ ...s, status: "completed" })),
      }));
    } catch (err) {
      console.error("Error applying checklist remediations in workspace:", err);
      setApplyingModalState((prev) => ({
        ...prev,
        steps: prev.steps.map((s) => (s.status === "running" ? { ...s, status: "error" } : s)),
      }));
    }
  };

  // Auto-arrancar el modal de Descubrimiento SOLO cuando el padre lo indica
  // explícitamente (al venir desde "Crear proyecto"). Navegar por la sidebar
  // NUNCA dispara una nueva generación.
  useEffect(() => {
    if (!projectId) return;
    if (!autoStartBrief) return;
    if (!generatedLoaded) return;
    if (autoStartedRef.current === projectId) return;
    if (generated["brief"]) {
      autoStartedRef.current = projectId;
      return;
    }
    if (working) return;
    if (doc !== "brief" || specId !== null) return;
    autoStartedRef.current = projectId;
    setWorking({
      specId: null,
      doc: "brief",
      mode: "generate",
      toLabel: `${DOCS["brief"].sub}`,
    });
  }, [projectId, autoStartBrief, generated, generatedLoaded, working, doc, specId]);

  const seq = buildSequence(specs);
  const idx = seq.findIndex((x) => x.specId === specId && x.doc === doc);
  const slot = seq[idx] ?? seq[0];
  const prev = idx > 0 ? seq[idx - 1] : null;
  const next = idx >= 0 && idx < seq.length - 1 ? seq[idx + 1] : null;

  const currentKey = docKey(slot.specId, slot.doc);
  const isGenerated = generatedLoaded && !!generated[currentKey];
  const nextGenerated =
    generatedLoaded && next ? !!generated[docKey(next.specId, next.doc)] : false;

  // Dentro de una especificación no se puede abrir una fase hasta completar todas las previas.
  // Overview es siempre el punto de entrada.
  const isSpecPhaseUnlocked = (targetSpecId: string | null, targetDoc: DocKey) => {
    if (!targetSpecId) return true;
    const phaseIndex = SPEC_DOCS.indexOf(targetDoc);
    if (phaseIndex <= 0) return true;
    if (!generatedLoaded) return false;
    return SPEC_DOCS.slice(0, phaseIndex).every((phase) =>
      Boolean(generated[docKey(targetSpecId, phase)]),
    );
  };

  const navigateTo = (targetSpecId: string | null, targetDoc: DocKey) => {
    if (!isSpecPhaseUnlocked(targetSpecId, targetDoc)) {
      toast.info(t("workspace.completePreviousPhaseFirst"));
      return;
    }
    onNav(targetSpecId, targetDoc);
  };

  // Si la fase es 'code' pero el servidor no tiene código generado y no hay generación en curso,
  // resetear el estado para limpiar banners/completados viejos y permitir generar de inmediato.
  useEffect(() => {
    if (
      slot.doc === "code" &&
      generatedLoaded &&
      !isGenerated &&
      codeGen.status !== "generating" &&
      codeGen.status !== "idle"
    ) {
      codeGen.resetState();
    }
  }, [slot.doc, generatedLoaded, isGenerated, codeGen.status]);

  const handleApplyProposalContent = async (proposedContent: string) => {
    try {
      const htmlContent = proposedContent.trim().startsWith("<")
        ? proposedContent
        : mdToHtml(proposedContent);

      const storageKey = `kosmo.phase.${projectId}.${currentKey}`;
      localStorage.setItem(storageKey, htmlContent);
      setCurrentDocContent(htmlContent);

      if (slot.doc === "specs") {
        const parsedSpecs = parseSpecsMarkdown(proposedContent);

        if (parsedSpecs.length > 0 && token) {
          const backendUrl =
            (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
            "http://localhost:8000";
          try {
            const res = await authenticatedFetch(
              `${backendUrl}/api/v1/projects/${projectId}/specs/sync`,
              {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify({ specs: parsedSpecs }),
              },
            );
            if (res.ok) {
              const data = await res.json();
              const updatedSpecs = data?.specs && data.specs.length > 0 ? data.specs : parsedSpecs;
              try {
                localStorage.setItem(`kosmo.mock.specs.${projectId}`, JSON.stringify(updatedSpecs));
              } catch {}
              window.dispatchEvent(
                new CustomEvent("kosmo:specs_updated", {
                  detail: { projectId, specs: updatedSpecs },
                }),
              );
            }
          } catch (err) {
            console.error("Failed to sync specs with backend:", err);
          }
        }
      }

      const realDocKey = slot.doc;
      if (token) {
        await apiClient.put(
          `/projects/${projectId}/documents/${realDocKey}`,
          { content: proposedContent, spec_id: slot.specId || null },
          token,
        );
      }
      setEditorKey((k) => k + 1);
    } catch (e) {
      console.error("Error applying proposal content:", e);
    }
  };

  const startGenerate = (
    target: DocSlot,
    mode: "generate" | "regenerate",
    navigateOnDone = false,
  ) => {
    if (!isSpecPhaseUnlocked(target.specId, target.doc)) {
      toast.error(t("workspace.completePreviousPhaseFirst"));
      return;
    }

    console.log(
      "[Workspace] startGenerate",
      JSON.stringify({
        doc: target.doc,
        mode,
        hasToken: !!token,
        projectId,
        provider: agents.discovery.creator.provider,
        model: agents.discovery.creator.model,
      }),
    );

    if (target.doc === "code") {
      // Guard de orden + busy (espejo del backend; la autoridad es el servidor).
      const ordered = specs as ProjectSpecRef[];
      const firstPending = ordered.find((s) => !lock.implementedSpecIds.has(s.id));
      if (lock.projectLocked) {
        toast.error(t("codegen.generationAlreadyRunning"));
        return;
      }
      if (target.specId) {
        if (lock.implementedSpecIds.has(target.specId)) {
          toast.info(t("codegen.specAlreadyGenerated"));
          return;
        }
        if (firstPending && firstPending.id !== target.specId) {
          toast.error(t("codegen.generatePendingSpecFirst", { name: firstPending.name }));
          return;
        }
      } else if (lock.implementedSpecIds.size > 0) {
        toast.error(t("codegen.generateNextSpecInstead"));
        return;
      }

      // Política del sistema: si sync_github=true, es obligatorio tener cuenta y repo vinculados
      if (settings.sync_github && !gitLoading) {
        if (!githubConnected && !patConfigured) {
          toast.error(t("codegen.connectGithubBeforeGenerating"));
          if (onToggleGit) onToggleGit();
          return;
        }
        if (!gitLinked || !gitRepoName) {
          toast.error(t("codegen.linkRepositoryBeforeGenerating"));
          if (onToggleGit) onToggleGit();
          return;
        }
      }

      // La fase Code usa el flujo real de codegen (opencode + SSE), no el pipeline de fases.
      codeGen.startGeneration({
        projectId,
        projectName: project.name,
        userId: session?.user?.id ?? null,
        specId: target.specId ?? null,
        specName: target.specName ?? null,
        token,
        onDone: () => setGenerated((prev) => ({ ...prev, [docKey(target.specId, "code")]: true })),
      });
      const isBlocking = settings.lock_mode !== "read-only" && settings.lock_mode !== "free";
      if (isBlocking) {
        toast.info(t("codegen.generationStartedLocked"));
        onHome();
      }
      return;
    }

    if (lock.projectLocked && !lock.canWriteDoc(target.specId)) {
      toast.error(t("codegen.documentReadOnlyWhileGenerating"));
      return;
    }

    // Orden estricto spec-por-spec (CODEGEN_STRICT_SPEC_ORDER): las fases de una spec
    // solo pueden generarse cuando TODAS las specs anteriores están terminadas.
    if (settings.strict_spec_order && target.specId && !lock.specUnlocked(target.specId)) {
      const ordered = specs as ProjectSpecRef[];
      const idx = ordered.findIndex((s) => s.id === target.specId);
      const prev = ordered.slice(0, idx).find((s) => !lock.implementedSpecIds.has(s.id));
      if (prev) {
        toast.error(t("codegen.completePreviousSpecFirst", { name: prev.name }));
        return;
      }
    }

    const label = `${DOCS[target.doc].sub}${target.specName ? ` · ${target.specName}` : ""}`;
    setWorking({ specId: target.specId, doc: target.doc, mode, toLabel: label, navigateOnDone });
  };

  // Semantic flags
  const isDiscovery = specId === null && doc === "brief";
  const isRoadmap = specId === null && doc === "roadmap";
  const isSpecsView = specId === null && doc === "specs";
  const isSpecPhase = specId !== null;

  // Orden estricto spec-por-spec (espejo del guard backend CODEGEN_STRICT_SPEC_ORDER):
  // la spec actual está bloqueada si alguna spec anterior no está terminada (code generado).
  const phaseOrderLocked =
    settings.strict_spec_order && !!slot.specId && !lock.specUnlocked(slot.specId);

  // Stepper context: 3 spec-level steps (Visión → Requisitos → Construir Solución)
  const specStepDocs: DocKey[] = SPEC_DOCS;
  const contextSpec = slot.specId ? (specs.find((s) => s.id === slot.specId) ?? null) : null;
  const specStepActiveIdx = isSpecPhase ? specStepDocs.indexOf(slot.doc) : -1;
  const discoveryGenerated = generatedLoaded && !!generated["brief"];
  const roadmapGenerated = generatedLoaded && !!generated["roadmap"];

  const [currentDocContent, setCurrentDocContent] = useState<string>("");

  useEffect(() => {
    if (!projectId || !slot.doc) return;

    if (slot.doc === "specs" && specs && specs.length > 0) {
      const lines = ["# Especificaciones del Producto\n\n## Módulos Identificados\n"];
      specs.forEach((s, idx) => {
        lines.push(`### ${idx + 1}. ${s.name}\n- **Descripción:** ${s.description || ""}\n`);
      });
      setCurrentDocContent(lines.join("\n"));
      return;
    }

    const storageKey = `kosmo.phase.${projectId}.${currentKey}`;
    let html = "";
    try {
      html = localStorage.getItem(storageKey) ?? "";
    } catch {}

    const clean = html.replace(/<[^>]*>?/gm, "").trim();
    if (html && clean.length > 0) {
      setCurrentDocContent(html);
      return;
    }

    if (token) {
      const backendUrl =
        (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
        "http://localhost:8000";
      let url = `${backendUrl}/api/v1/projects/${projectId}/documents/${slot.doc}`;
      if (slot.specId) url += `?spec_id=${slot.specId}`;

      authenticatedFetch(url, { headers: { Authorization: `Bearer ${token}` } })
        .then((r) => r.json())
        .then((data) => {
          const c = data.content || "";
          if (c) {
            setCurrentDocContent(c);
            try {
              localStorage.setItem(storageKey, c);
            } catch {}
          } else {
            const initial = phaseInitialHtml(slot.doc, slot.specName, 0);
            setCurrentDocContent(initial);
          }
        })
        .catch(() => {
          const initial = phaseInitialHtml(slot.doc, slot.specName, 0);
          setCurrentDocContent(initial);
        });
    } else {
      const initial = phaseInitialHtml(slot.doc, slot.specName, 0);
      setCurrentDocContent(initial);
    }
  }, [projectId, currentKey, token, slot.doc, slot.specName, slot.specId, editorKey, specs]);

  // Sync active proposal when switching phase/slot
  useEffect(() => {
    if (!projectId || !slot.doc) return;
    const saved = getSavedProposal(projectId, slot.doc, slot.specId);
    setActiveProposal(saved);
  }, [projectId, slot.doc, slot.specId]);

  // Persist active proposal changes to LocalStorage immediately (only if matching current slot)
  useEffect(() => {
    if (!projectId || !slot.doc) return;
    const proposalStorageKey = `kosmo.proposal.${projectId}.${slot.doc}.${slot.specId || "global"}`;
    try {
      if (activeProposal) {
        const expectedDoc = slot.doc;
        const propDoc =
          activeProposal.doc_key === "discovery" ? "brief" : activeProposal.doc_key || expectedDoc;
        if (propDoc === expectedDoc && (activeProposal.spec_id || null) === (slot.specId || null)) {
          localStorage.setItem(proposalStorageKey, JSON.stringify(activeProposal));
        }
      } else {
        localStorage.removeItem(proposalStorageKey);
      }
    } catch {}
  }, [activeProposal, projectId, slot.doc, slot.specId]);

  const stageKey: StageKey = isDiscovery
    ? "discovery"
    : isRoadmap
      ? "roadmap"
      : isSpecsView
        ? "specs"
        : ((slot.doc === "brief" ? "discovery" : slot.doc) as StageKey);

  const stageTheme = STAGE_COLORS[stageKey] || STAGE_COLORS.discovery;

  // Verify active proposal belongs strictly to current slot
  const isMatchingProposal =
    activeProposal &&
    (() => {
      const expectedDoc = slot.doc;
      const propDoc =
        activeProposal.doc_key === "discovery" ? "brief" : activeProposal.doc_key || expectedDoc;
      return propDoc === expectedDoc && (activeProposal.spec_id || null) === (slot.specId || null);
    })();

  return (
    <div className="flex h-full flex-col">
      {/* Active Proposal Floating Banner */}
      {isMatchingProposal && (
        <div
          className={`px-6 py-2.5 flex items-center justify-between shadow-2xs border-b z-30 animate-in slide-in-from-top-2 duration-300 transition-colors ${stageTheme.bg} ${stageTheme.border} dark:bg-slate-900 dark:border-slate-800`}
        >
          <div className="flex items-center gap-3">
            <div
              className={`grid h-7 w-7 place-items-center rounded-lg ${stageTheme.iconBg} shadow-2xs`}
            >
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <div className="text-xs font-bold flex items-center gap-2">
                <span className={`${stageTheme.text} dark:text-slate-100`}>
                  ⚡ Propuesta de Cambios Pendiente en{" "}
                  {t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || "Descubrimiento")}
                </span>
                <span
                  className={`px-2 py-0.5 rounded text-[10px] uppercase font-mono font-bold tracking-wider ${stageTheme.iconBg}`}
                >
                  {activeProposal.changes.length} cambios
                </span>
              </div>
              <div className="text-[11px] text-slate-600 dark:text-slate-400 font-normal truncate max-w-2xl mt-0.5">
                {activeProposal.summary}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setDiffModalProposal(activeProposal)}
              className={`flex items-center gap-1.5 font-bold px-3 py-1.5 text-xs rounded-xl shadow-2xs transition-all ${stageTheme.iconBg} hover:opacity-90 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700`}
            >
              <FileDiff className="h-3.5 w-3.5" /> Revisar Cambios (Diff)
            </button>
            <button
              onClick={() => handleApplyProposal(activeProposal)}
              className="flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white font-bold px-3 py-1.5 text-xs rounded-xl shadow-2xs transition cursor-pointer"
            >
              <Check className="h-3.5 w-3.5" /> Aplicar Directo
            </button>
            <button
              onClick={() => handleDiscardProposal(activeProposal)}
              className="grid h-7 w-7 place-items-center rounded-lg text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 transition cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* Breadcrumb Original Content Structure */}
      <div className="border-b border-border px-6 pt-4 pb-3">
        {/* Breadcrumb */}
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <button onClick={onHome} className="hover:text-indigo-600 hover:underline">
            {t("workspace.projectsBreadcrumb", "Proyectos")}
          </button>
          <ChevronRight className="h-3 w-3" />
          <button
            onClick={() => navigateTo(null, "brief")}
            className="hover:text-indigo-600 hover:underline"
          >
            {project.name}
          </button>
          {contextSpec && (
            <>
              <ChevronRight className="h-3 w-3" />
              <button
                onClick={() => navigateTo(contextSpec.id, "overview")}
                className="hover:text-indigo-600 hover:underline"
              >
                {contextSpec.name}
              </button>
            </>
          )}
          <ChevronRight className="h-3 w-3" />
          <span className="text-foreground font-medium">
            {t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc)}
          </span>
        </div>
        {/* Title + Quality Gates + Git button */}
        <div className="mt-2 flex items-start justify-between gap-4 flex-wrap">
          <h1 className="text-xl font-semibold tracking-tight">
            {project.name}
            {contextSpec && (
              <span className="ml-2 text-slate-400 font-normal text-lg">/ {contextSpec.name}</span>
            )}
          </h1>

          <div className="flex items-center gap-2 flex-wrap">
            {/* ── Quality Gates Contextual Buttons ── */}
            {(() => {
              const isCurrentPhaseGenerated =
                slot.doc === "brief"
                  ? discoveryGenerated
                  : slot.doc === "roadmap"
                    ? roadmapGenerated
                    : slot.doc === "specs"
                      ? specs.length > 0
                      : isGenerated;

              const showClarify =
                isCurrentPhaseGenerated &&
                ["brief", "discovery", "roadmap", "requirements"].includes(slot.doc);
              const showAnalyze =
                isCurrentPhaseGenerated &&
                ["roadmap", "overview", "requirements", "tasks"].includes(slot.doc);
              const showChecklist =
                isCurrentPhaseGenerated && ["overview", "requirements", "tasks"].includes(slot.doc);

              return (
                <>
                  {showClarify && (
                    <button
                      onClick={() => setClarifyOpen(true)}
                      title={t(
                        "qualityGates.clarify.tooltip",
                        "Aclarar: Resolver dudas y tomar decisiones clave",
                      )}
                      className="inline-flex items-center gap-1.5 rounded-md border border-amber-300 dark:border-amber-700/70 bg-amber-50/90 dark:bg-amber-950/50 px-2.5 py-1.5 text-xs font-semibold text-amber-900 dark:text-amber-200 hover:bg-amber-100 dark:hover:bg-amber-900/60 shadow-2xs transition-colors cursor-pointer"
                    >
                      <HelpCircle className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
                      <span>{t("qualityGates.clarify.title", "Aclarar")}</span>
                    </button>
                  )}

                  {showAnalyze && (
                    <button
                      onClick={() => setAnalyzeOpen(true)}
                      title={t(
                        "qualityGates.analyze.tooltip",
                        "Auditar: Consistencia y trazabilidad entre fases",
                      )}
                      className="inline-flex items-center gap-1.5 rounded-md border border-violet-300 dark:border-violet-700/70 bg-violet-50/90 dark:bg-violet-950/50 px-2.5 py-1.5 text-xs font-semibold text-violet-900 dark:text-violet-200 hover:bg-violet-100 dark:hover:bg-violet-900/60 shadow-2xs transition-colors cursor-pointer"
                    >
                      <BarChart3 className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />
                      <span>{t("qualityGates.analyze.title", "Auditar")}</span>
                    </button>
                  )}

                  {showChecklist && (
                    <button
                      onClick={() => setChecklistOpen(true)}
                      title={t(
                        "qualityGates.checklist.tooltip",
                        "Checklist: Validar calidad y completitud de requisitos",
                      )}
                      className="inline-flex items-center gap-1.5 rounded-md border border-blue-300 dark:border-blue-700/70 bg-blue-50/90 dark:bg-blue-950/50 px-2.5 py-1.5 text-xs font-semibold text-blue-900 dark:text-blue-200 hover:bg-blue-100 dark:hover:bg-blue-900/60 shadow-2xs transition-colors cursor-pointer"
                    >
                      <ClipboardCheck className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
                      <span>{t("qualityGates.checklist.title", "Checklist")}</span>
                    </button>
                  )}
                </>
              );
            })()}

            {/* Git Button */}
            {(() => {
              const repoName = gitRepoName;
              return (
                <div className="flex items-center gap-2">
                  {/* ── Background Code Generation Pill (active during generation) ── */}
                  {codeGen.isGenerating && (
                    <button
                      onClick={codeGen.openWidget}
                      title={t("codegen.viewGenerationProgress")}
                      className="inline-flex items-center gap-1.5 rounded-full border border-violet-300 dark:border-violet-700 bg-violet-50/95 dark:bg-violet-950/90 px-3 py-1.5 text-xs font-semibold text-violet-700 dark:text-violet-300 shadow-2xs hover:bg-violet-100 dark:hover:bg-violet-900 transition-all cursor-pointer animate-pulse"
                    >
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-violet-600 dark:text-violet-400" />
                      <span>{t("codegen.generatingProgress", { progress: codeGen.progress })}</span>
                    </button>
                  )}

                  <button
                    onClick={onToggleGit}
                    title={
                      repoName
                        ? t("codegen.linkedRepository", { name: repoName })
                        : t("workspace.openGit", "Abrir panel de Git")
                    }
                    className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                      repoName
                        ? "border-slate-300 bg-slate-100 text-slate-800 hover:bg-slate-200"
                        : "border-border bg-card text-slate-600 hover:bg-slate-50 hover:border-slate-300"
                    }`}
                  >
                    <GitBranch
                      className={`h-3.5 w-3.5 ${repoName ? "text-indigo-500" : "text-indigo-500"}`}
                    />
                    <span className="max-w-[120px] truncate">
                      {repoName ? repoName.split("/")[1] || repoName : "Git"}
                    </span>
                  </button>
                </div>
              );
            })()}
          </div>
        </div>

        {/* ── Discovery Banner (project-level, only visible in Discovery) ── */}
        {isDiscovery && (
          <>
            <button
              onClick={() => navigateTo(null, "brief")}
              className="mt-3 flex w-full items-center gap-3 rounded-xl border px-4 py-2.5 transition-all bg-indigo-50 border-indigo-200 ring-1 ring-indigo-200 shadow-sm"
            >
              <div className="grid h-8 w-8 place-items-center rounded-lg transition bg-indigo-600 text-white shadow-sm">
                <Compass className="h-4 w-4" />
              </div>
              <div className="text-left flex-1 min-w-0">
                <div className="text-sm font-medium text-indigo-900">
                  {t("workspace.discovery")}
                </div>
                <div className="text-[11px] text-slate-500">
                  {t("workspace.brief_sub", "Brief inicial y contexto del proyecto.")}
                </div>
              </div>
              {discoveryGenerated ? (
                <Badge tone="green">
                  <CheckCircle2 className="h-3 w-3 mr-1" /> {t("status.completed")}
                </Badge>
              ) : (
                <Badge tone="slate">
                  <Circle className="h-3 w-3 mr-1" /> {t("status.pending")}
                </Badge>
              )}
            </button>
          </>
        )}

        {/* ── Roadmap Banner (project-level, only visible in Roadmap) ── */}
        {isRoadmap && (
          <button
            onClick={() => navigateTo(null, "roadmap")}
            className="mt-3 flex w-full items-center gap-3 rounded-xl border px-4 py-2.5 transition-all bg-sky-50 border-sky-200 ring-1 ring-sky-200 shadow-sm"
          >
            <div className="grid h-8 w-8 place-items-center rounded-lg transition bg-sky-600 text-white shadow-sm">
              <Map className="h-4 w-4" />
            </div>
            <div className="text-left flex-1 min-w-0">
              <div className="text-sm font-medium text-sky-900">
                {t("workspace.roadmap", "Hoja de Ruta")}
              </div>
              <div className="text-[11px] text-slate-500">
                {t("workspace.roadmap_sub", "Plan Maestro y módulos del sistema.")}
              </div>
            </div>
            {roadmapGenerated ? (
              <Badge tone="green">
                <CheckCircle2 className="h-3 w-3 mr-1" /> {t("status.completed")}
              </Badge>
            ) : (
              <Badge tone="slate">
                <Circle className="h-3 w-3 mr-1" /> {t("status.pending")}
              </Badge>
            )}
          </button>
        )}

        {/* ── Specs Banner (global, only visible in Specs view) ── */}
        {isSpecsView && (
          <button
            onClick={() => navigateTo(null, "specs")}
            className="mt-3 flex w-full items-center gap-3 rounded-xl border px-4 py-2.5 transition-all bg-violet-50 border-violet-200 ring-1 ring-violet-200 shadow-sm"
          >
            <div className="grid h-8 w-8 place-items-center rounded-lg transition bg-violet-600 text-white shadow-sm">
              <Layers className="h-4 w-4" />
            </div>
            <div className="text-left flex-1 min-w-0">
              <div className="text-sm font-medium text-violet-900">{t("workspace.specs")}</div>
              <div className="text-[11px] text-slate-400">{t("workspace.specs")}</div>
            </div>
            {specs.length > 0 ? (
              <Badge tone="green">
                <CheckCircle2 className="h-3 w-3 mr-1" /> {specs.length}
              </Badge>
            ) : (
              <Badge tone="slate">
                <Circle className="h-3 w-3 mr-1" /> {t("status.pending")}
              </Badge>
            )}
          </button>
        )}

        {/* ── Spec Stepper (3 phases: Visión, Requisitos, Construir) ── */}
        {isSpecPhase && contextSpec && (
          <div className="mt-4">
            <div className="flex items-center">
              {specStepDocs.map((dk, i) => {
                const D = DOCS[dk];
                const Icon = D.icon;
                const active = i === specStepActiveIdx;
                const stepKey = docKey(slot.specId, dk);
                const isGen = generatedLoaded && !!generated[stepKey];
                const done = isGen && !active;
                const phaseUnlocked = isSpecPhaseUnlocked(slot.specId, dk);
                return (
                  <div key={dk} className="flex items-center flex-1">
                    <button
                      onClick={() => navigateTo(slot.specId, dk)}
                      disabled={!phaseUnlocked}
                      title={!phaseUnlocked ? t("workspace.completePreviousPhaseFirst") : undefined}
                      className={`flex items-center gap-2 ${
                        phaseUnlocked ? "group" : "cursor-not-allowed opacity-60"
                      }`}
                    >
                      <div
                        className={`grid h-9 w-9 place-items-center rounded-xl border transition ${
                          active
                            ? "bg-indigo-600 border-indigo-600 text-white shadow-sm"
                            : done
                              ? "bg-emerald-500 border-emerald-500 text-white shadow-sm"
                              : "bg-card border-border text-slate-400 group-hover:border-slate-400 group-hover:text-slate-600"
                        }`}
                      >
                        {done ? (
                          <CheckCircle2 className="h-4 w-4" />
                        ) : !phaseUnlocked && !active ? (
                          <Lock className="h-4 w-4" />
                        ) : (
                          <Icon className="h-4 w-4" />
                        )}
                      </div>
                      <div className="text-left">
                        <div
                          className={`text-sm font-medium ${active ? "text-foreground" : "text-slate-600"}`}
                        >
                          {t(`workspace.${dk}`, D.label)}
                        </div>
                        <div className="text-[11px] text-slate-400">
                          {t(`workspace.${dk}_sub`, D.sub)}
                        </div>
                      </div>
                    </button>
                    {i < specStepDocs.length - 1 && (
                      <div
                        className={`mx-3 flex-1 h-px ${
                          isGen &&
                          generatedLoaded &&
                          !!generated[docKey(slot.specId, specStepDocs[i + 1])]
                            ? "bg-emerald-500"
                            : "bg-slate-200"
                        }`}
                      />
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Banner de solo lectura durante codegen (espejo del guard del backend) */}
      {lock.projectLocked && (
        <div className="border-b border-amber-200 bg-amber-50 px-8 py-2.5 flex items-center gap-2 text-xs text-amber-800 dark:bg-amber-950/30 dark:border-amber-900 dark:text-amber-300">
          <Lock className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400 shrink-0" />
          <span>
            Generación de código en curso
            {lock.runningSpecName ? ` (${lock.runningSpecName})` : ""} — documentos en solo lectura.
            Puedes crear/editar documentos de specs no generadas.
          </span>
        </div>
      )}

      {/* Split: outline | editor | chat */}
      <div className="flex flex-1 min-h-0">
        <div className="flex-1 min-w-0 flex flex-col border-r border-border">
          <div
            className={`flex-1 min-h-0 flex gap-5 overflow-hidden ${slot.doc === "specs" ? "p-0" : "px-4 py-6"}`}
          >
            {outlineOpen &&
              slot.doc !== "code" &&
              slot.doc !== "design" &&
              slot.doc !== "specs" && (
                <DocOutline key={`${currentKey}-${editorKey}`} editorScope={currentKey} />
              )}
            <div className="flex-1 min-w-0 min-h-0">
              {slot.doc === "specs" ? (
                <SpecsOverview
                  projectId={projectId}
                  specs={specs}
                  generated={generated}
                  generatedLoaded={generatedLoaded}
                  locked={lock.projectLocked}
                  onNavigateSpec={navigateTo}
                  chatOpen={chatOpen}
                  onToggleChat={onToggleChat}
                  onGenerateSpecs={() =>
                    setWorking({
                      specId: null,
                      doc: "brief",
                      mode: "generate-specs",
                      toLabel: t("workspace.productSpecs", "Especificaciones del Producto"),
                    })
                  }
                />
              ) : slot.doc === "code" ? (
                <CodeGenView
                  projectId={projectId}
                  projectName={project.name}
                  specId={slot.specId}
                  specName={slot.specName}
                  onGenerated={() =>
                    setGenerated((prev) => ({ ...prev, [docKey(slot.specId, "code")]: true }))
                  }
                  onOpenSettings={onOpenSettings}
                  onOpenAgents={onOpenAgents}
                  onOpenApiKeys={onOpenSettings}
                  onOpenRepository={onOpenRepository}
                />
              ) : slot.doc === "design" ? (
                <DesignPhaseView
                  key={`${currentKey}-${editorKey}`}
                  projectId={projectId}
                  specId={slot.specId}
                  specName={slot.specName}
                  chatOpen={chatOpen}
                  onToggleChat={onToggleChat}
                  outlineOpen={outlineOpen}
                  onToggleOutline={() => setOutlineOpen((v) => !v)}
                  onRegenerate={() => startGenerate(slot, "regenerate")}
                  isGenerated={isGenerated}
                  readOnly={
                    phaseOrderLocked || (lock.projectLocked && !lock.canWriteDoc(slot.specId))
                  }
                />
              ) : (
                <PhaseEditor
                  key={`${currentKey}-${editorKey}`}
                  projectId={projectId}
                  specId={slot.specId}
                  scopeKey={currentKey}
                  doc={slot.doc}
                  fileName={DOCS[slot.doc].file}
                  specName={slot.specName}
                  chatOpen={chatOpen}
                  onToggleChat={onToggleChat}
                  outlineOpen={outlineOpen}
                  onToggleOutline={() => setOutlineOpen((v) => !v)}
                  onRegenerate={() => startGenerate(slot, "regenerate")}
                  isGenerated={isGenerated}
                  readOnly={
                    phaseOrderLocked || (lock.projectLocked && !lock.canWriteDoc(slot.specId))
                  }
                />
              )}
            </div>
          </div>

          {/* Phase advance bar */}
          <div className="border-t border-border bg-white/80 backdrop-blur px-8 py-3 flex items-center justify-between">
            <div className="text-xs text-muted-foreground">
              <span className="text-slate-700 font-medium">
                {t(`workspace.${slot.doc}_sub`, DOCS[slot.doc].sub)}
                {slot.specName ? ` · ${slot.specName}` : ""}
              </span>
            </div>
            <div className="flex items-center gap-2">
              {/* Generate / Next buttons */}
              {!generatedLoaded ? (
                <button
                  disabled
                  className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3.5 py-1.5 text-xs font-semibold text-slate-400 cursor-not-allowed"
                >
                  {t("workspace.loadingState")}
                </button>
              ) : !agents.configured ? (
                <div className="flex items-center gap-2">
                  <div className="flex items-center gap-1.5 text-[11px] text-amber-700 bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-md font-medium">
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                    {t("workspace.configureAgents")}
                  </div>
                  <button
                    disabled
                    className="inline-flex items-center gap-1.5 rounded-md bg-indigo-300 px-3.5 py-1.5 text-xs font-semibold text-white cursor-not-allowed"
                  >
                    <Sparkles className="h-3.5 w-3.5" /> {t("workspace.generateWithAI")}
                  </button>
                </div>
              ) : isDiscovery ? (
                /* Discovery: Generar brief → Ir a Specs */
                !discoveryGenerated ? (
                  <button
                    onClick={() => startGenerate(slot, "generate")}
                    className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                  >
                    <Sparkles className="h-3.5 w-3.5" /> {t("workspace.generateDiscovery")}
                  </button>
                ) : (
                  <button
                    onClick={() => navigateTo(null, "roadmap")}
                    className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 transition-colors"
                  >
                    {t("workspace.goToRoadmap", "Ir a Hoja de Ruta")}{" "}
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                )
              ) : isRoadmap ? (
                /* Roadmap: Generar roadmap → Ir a Specs */
                !roadmapGenerated ? (
                  <button
                    onClick={() => startGenerate(slot, "generate")}
                    className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                  >
                    <Sparkles className="h-3.5 w-3.5" />{" "}
                    {t("workspace.generateRoadmap", "Generar Hoja de Ruta")}
                  </button>
                ) : (
                  <button
                    onClick={() => navigateTo(null, "specs")}
                    className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 transition-colors"
                  >
                    {t("workspace.goToSpecs")} <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                )
              ) : isSpecsView ? (
                /* Specs view: Generar specs → Ir al primer módulo */
                specs.length === 0 ? (
                  <button
                    onClick={() =>
                      setWorking({
                        specId: null,
                        doc: "brief",
                        mode: "generate-specs",
                        toLabel: t("workspace.productSpecs"),
                      })
                    }
                    className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                  >
                    <Sparkles className="h-3.5 w-3.5" /> {t("workspace.generateSpecsWithAI")}
                  </button>
                ) : (
                  <button
                    onClick={() => navigateTo(specs[0].id, "overview")}
                    className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 transition-colors"
                  >
                    {t("workspace.goToFirstModule")} <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                )
              ) : /* Spec phases */
              !isGenerated ? (
                <div className="flex items-center gap-2">
                  {phaseOrderLocked && (
                    <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-amber-700 bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-md">
                      <Lock className="h-3.5 w-3.5 text-amber-600" />
                      Termina primero la spec anterior
                    </span>
                  )}
                  <button
                    onClick={() => startGenerate(slot, "generate")}
                    disabled={phaseOrderLocked}
                    title={
                      phaseOrderLocked
                        ? "Las specs se trabajan en orden: termina primero la spec anterior"
                        : undefined
                    }
                    className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <Sparkles className="h-3.5 w-3.5" /> {t("workspace.generate")}{" "}
                    {t(`workspace.${slot.doc}_sub`, DOCS[slot.doc].sub)}
                  </button>
                </div>
              ) : (
                <>
                  <span className="text-xs text-slate-400 italic mr-2">
                    {t("workspace.useAiChatForMods")}
                  </span>
                  {next && (
                    <button
                      onClick={() => navigateTo(next.specId, next.doc)}
                      className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 transition-colors"
                    >
                      {t("workspace.nextPhase")} {t(`workspace.${next.doc}`, DOCS[next.doc].label)}{" "}
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  )}
                </>
              )}
            </div>
          </div>
        </div>

        {/* Chatbot */}
        {chatOpen && (
          <VibeChat
            key={`${projectId}-${slot.doc}-${slot.specId || "global"}`}
            projectId={projectId}
            docKey={slot.doc}
            specId={slot.specId}
            specName={slot.specName}
            currentContent={currentDocContent}
            onClose={onCloseChat}
            activeProposal={activeProposal}
            setActiveProposal={setActiveProposal}
            onOpenDiffModal={(prop) => setDiffModalProposal(prop)}
            onApplyProposal={handleApplyProposal}
            onOpenAuditModal={(alert) => setAuditModalAlert(alert)}
            proposalStatusUpdate={proposalStatusUpdate}
            applyDisabled={lock.projectLocked && !lock.canWriteDoc(slot.specId)}
          />
        )}
      </div>

      {/* Diff Viewer Modal */}
      {diffModalProposal && (
        <DiffViewerModal
          isOpen={!!diffModalProposal}
          onClose={() => setDiffModalProposal(null)}
          currentContent={currentDocContent}
          proposal={diffModalProposal}
          onApply={handleApplyProposal}
          onDiscard={handleDiscardProposal}
          specs={specs}
        />
      )}

      {/* Applying Changes Progress Modal */}
      <ApplyingProposalModal
        isOpen={applyingModalState.isOpen}
        steps={applyingModalState.steps}
        progress={applyingModalState.progress}
        isFinished={applyingModalState.isFinished}
        onClose={() => setApplyingModalState((prev) => ({ ...prev, isOpen: false }))}
      />

      {/* Architectural Audit Modal */}
      {auditModalAlert && (
        <ArchitecturalAuditModal alert={auditModalAlert} onClose={() => setAuditModalAlert(null)} />
      )}
      {working &&
        (() => {
          let isSSE = false;
          let sseProvider;
          let sseModel;
          let sseDocKey;

          if (working.mode === "generate-specs") {
            isSSE = true;
            sseProvider = agents.specs.creator.provider;
            sseModel = agents.specs.creator.model;
            sseDocKey = "specs";
          } else if (working.doc === "brief") {
            isSSE = true;
            sseProvider = agents.discovery.creator.provider;
            sseModel = agents.discovery.creator.model;
            sseDocKey = "brief";
          } else if (working.doc === "roadmap") {
            isSSE = true;
            sseProvider = agents.roadmap.creator.provider;
            sseModel = agents.roadmap.creator.model;
            sseDocKey = "roadmap";
          } else if (working.doc === "overview") {
            isSSE = true;
            sseProvider = agents.overview.creator.provider;
            sseModel = agents.overview.creator.model;
            sseDocKey = "overview";
          } else if (working.doc === "requirements") {
            isSSE = true;
            sseProvider = agents.requirements.creator.provider;
            sseModel = agents.requirements.creator.model;
            sseDocKey = "requirements";
          } else if (working.doc === "design") {
            isSSE = true;
            sseProvider = agents.design.creator.provider;
            sseModel = agents.design.creator.model;
            sseDocKey = "design";
          } else if (working.doc === "tasks") {
            isSSE = true;
            sseProvider = agents.tasks.creator.provider;
            sseModel = agents.tasks.creator.model;
            sseDocKey = "tasks";
          }

          return (
            <AgentWorkingModal
              mode={working.mode}
              toLabel={working.toLabel}
              sseToken={isSSE ? token : null}
              sseProjectId={isSSE ? projectId : undefined}
              sseProvider={isSSE ? sseProvider : undefined}
              sseModel={isSSE ? sseModel : undefined}
              sseDocKey={isSSE ? sseDocKey : undefined}
              sseSpecId={working.specId}
              onOpenAgents={onOpenAgents}
              onOpenApiKeys={onOpenSettings}
              onDone={async (content?: string) => {
                if (working.mode === "generate-specs") {
                  if (content) {
                    // Real SSE data: parse specs list
                    try {
                      const specsList = JSON.parse(content);
                      if (Array.isArray(specsList)) {
                        const specsWithIds = specsList.map((s, i) => ({
                          id: s.id || `spec-${projectId}-${Date.now()}-${i}`,
                          name: s.name || s.titulo || "Módulo Sin Nombre",
                          description: s.description || s.descripcion || "",
                          dependencies: s.dependencies || "Ninguna",
                          position: s.position ?? i,
                        }));
                        const key = `kosmo.mock.specs.${projectId}`;
                        localStorage.setItem(key, JSON.stringify(specsWithIds));
                        window.dispatchEvent(
                          new CustomEvent("kosmo:local", { detail: { key, value: specsWithIds } }),
                        );

                        // Mark specs as generated
                        setGenerated((prev) => ({ ...prev, specs: true }));
                        setEditorKey((k) => k + 1);
                      }
                    } catch {}
                  }
                } else {
                  const generatedKey = docKey(working.specId, working.doc);

                  // Si no hay contenido real (error o vacío), no marcar como generado.
                  if (content) {
                    setGenerated((prev) => ({ ...prev, [generatedKey]: true }));
                  }

                  // Persistir solo contenido real del SSE
                  if (
                    content &&
                    ["brief", "roadmap", "overview", "requirements", "tasks"].includes(working.doc)
                  ) {
                    const phaseStorageKey = `kosmo.phase.${projectId}.${generatedKey}`;
                    localStorage.setItem(phaseStorageKey, mdToHtml(content));
                    // Despachamos evento local para PhaseEditor por si no remonta
                    window.dispatchEvent(
                      new CustomEvent("kosmo:local", {
                        detail: { key: phaseStorageKey, value: mdToHtml(content) },
                      }),
                    );
                    setEditorKey((k) => k + 1);
                  } else if (working.doc === "design") {
                    const win = window as unknown as Record<string, unknown>;
                    const filesContent = (win.__kosmo_design_files as string | undefined) || "";
                    if (filesContent) {
                      const filesKey = `kosmo.phase.${projectId}.${docKey(working.specId, "design_files")}`;
                      localStorage.setItem(filesKey, filesContent);
                      window.dispatchEvent(
                        new CustomEvent("kosmo:local", {
                          detail: { key: filesKey, value: filesContent },
                        }),
                      );
                    }
                    delete win.__kosmo_design_routes;
                    delete win.__kosmo_design_api;
                    delete win.__kosmo_design_files;

                    const storageKey = `kosmo.apollon.${projectId}.${generatedKey}`;
                    if (content) {
                      try {
                        const { parseApollonDesign } = await import("@/lib/apollon-parser");
                        const parsed = parseApollonDesign(content);
                        const parsedStr = JSON.stringify(parsed);
                        localStorage.setItem(storageKey, parsedStr);
                        window.dispatchEvent(
                          new CustomEvent("kosmo:local", {
                            detail: { key: storageKey, value: parsedStr },
                          }),
                        );
                        // Overwrite the semantic JSON in the DB with the actual Apollon JSON
                        import("@/lib/api/client").then(({ apiClient }) => {
                          apiClient
                            .put(
                              `/projects/${projectId}/documents/design`,
                              { content: parsedStr, spec_id: working.specId || null },
                              token,
                            )
                            .catch(console.error);
                        });
                      } catch (err) {
                        console.error("Failed to parse AI design JSON", err);
                        localStorage.removeItem(storageKey);
                      }
                    }
                    setEditorKey((k) => k + 1);
                  }
                }

                if (working.navigateOnDone) navigateTo(working.specId, working.doc);
                setWorking(null);
              }}
              onCancel={() => setWorking(null)}
            />
          );
        })()}
      {gitOpen && (
        <GitPanelModal
          projectId={projectId}
          projectName={project.name}
          onClose={onToggleGit}
          onOpenSettings={onOpenSettings}
        />
      )}

      {/* ── Quality Gates Modals & Drawers ── */}
      <ChecklistPanel
        isOpen={checklistOpen}
        onClose={() => setChecklistOpen(false)}
        projectId={projectId}
        docKey={slot.doc}
        specId={slot.specId}
        specName={slot.specName}
        phaseLabel={t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc)}
        onApplyRemediations={handleApplyChecklistRemediations}
        applyDisabled={lock.projectLocked && !lock.canWriteDoc(slot.specId)}
        onDocumentUpdated={async () => {
          const currentKey = docKey(slot.specId, slot.doc);
          const storageKey = `kosmo.phase.${projectId}.${currentKey}`;
          try {
            if (token) {
              const { apiClient } = await import("@/lib/api/client");
              const res = await apiClient.get<{ content: string | null; generated: boolean }>(
                `/projects/${projectId}/documents/${slot.doc}${slot.specId ? `?spec_id=${slot.specId}` : ""}`,
                token,
              );
              if (res?.content) {
                const html = mdToHtml(res.content);
                setCurrentDocContent(html);
                localStorage.setItem(storageKey, html);
                window.dispatchEvent(
                  new CustomEvent("kosmo:local", {
                    detail: { key: storageKey, value: html },
                  }),
                );
              }
            }
          } catch (e) {
            console.error("Error refreshing document after checklist remediation:", e);
          }
          setEditorKey((k) => k + 1);
        }}
      />

      <ClarifyModal
        isOpen={clarifyOpen}
        onClose={() => setClarifyOpen(false)}
        projectId={projectId}
        docKey={slot.doc}
        specId={slot.specId}
        specName={slot.specName}
        phaseLabel={t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc)}
        onApplyBatch={handleApplyClarifyBatch}
        applyDisabled={lock.projectLocked && !lock.canWriteDoc(slot.specId)}
        onDocumentUpdated={(newMarkdownContent) => {
          const currentKey = docKey(slot.specId, slot.doc);
          const storageKey = `kosmo.phase.${projectId}.${currentKey}`;
          if (newMarkdownContent) {
            const html = mdToHtml(newMarkdownContent);
            setCurrentDocContent(html);
            try {
              localStorage.setItem(storageKey, html);
              window.dispatchEvent(
                new CustomEvent("kosmo:local", {
                  detail: { key: storageKey, value: html },
                }),
              );
            } catch {}
          }
          setEditorKey((k) => k + 1);
        }}
      />

      <AnalyzeReportModal
        isOpen={analyzeOpen}
        onClose={() => setAnalyzeOpen(false)}
        projectId={projectId}
        docKey={slot.doc}
        specId={slot.specId}
        specName={slot.specName}
        phaseLabel={t(`workspace.${slot.doc}`, DOCS[slot.doc]?.label || slot.doc)}
        onApplyRemediations={handleApplyAnalyzeRemediations}
        applyDisabled={lock.projectLocked && !lock.canWriteDoc(slot.specId)}
      />
    </div>
  );
}
