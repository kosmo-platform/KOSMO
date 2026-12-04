import { authenticatedFetch } from "@/lib/api/client";
import { useState, useEffect, useRef, useCallback, useImperativeHandle } from "react";
import type { ReactNode, Ref } from "react";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Link from "@tiptap/extension-link";
import Table from "@tiptap/extension-table";
import TableRow from "@tiptap/extension-table-row";
import TableCell from "@tiptap/extension-table-cell";
import TableHeader from "@tiptap/extension-table-header";
import TaskList from "@tiptap/extension-task-list";
import TaskItem from "@tiptap/extension-task-item";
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
  Heading3,
  Heading4,
  List,
  ListOrdered,
  ListTodo,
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
  Minimize2,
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
import { DOCS, SPEC_DOCS } from "@/lib/constants";
import { mdToHtml, htmlToMd, sanitizeHtml } from "@/lib/markdown";
import { useLocal } from "@/hooks/use-local";
import { useApiKeys } from "@/hooks/use-api-keys";
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api/client";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";
import {
  runDocumentAction,
  type DocumentAction,
  type MissingDocumentSection,
} from "@/lib/document-structure";
import { DocumentStructureModal } from "./DocumentStructureModal";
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
  Stat,
  KpiCard,
  Donut,
  fmtTokens,
  MissingKeyHint,
  IconBtn,
  ToolBtn,
  ToolDiv,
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
} from "@/components/kosmo/common";

/** Check if this is a project-level brief (doc=brief, no spec) with a valid projectId. */
function isProjectLevelBrief(doc: DocKey, projectId: string): boolean {
  return doc === "brief" && !!projectId;
}

export type PhaseEditorHandle = { prepareToLeave: () => Promise<boolean> };

export function PhaseEditor({
  ref,
  projectId,
  specId,
  scopeKey,
  doc,
  fileName,
  specName,
  displaySpecName,
  chatOpen,
  onToggleChat,
  outlineOpen,
  onToggleOutline,
  onRegenerate,
  isGenerated,
  readOnly = false,
}: {
  ref?: Ref<PhaseEditorHandle>;
  projectId: string;
  specId?: string | null;
  scopeKey: string;
  doc: DocKey;
  fileName: string;
  specName: string | null;
  displaySpecName?: string | null;
  chatOpen: boolean;
  onToggleChat: () => void;
  outlineOpen: boolean;
  onToggleOutline: () => void;
  onRegenerate: () => void;
  isGenerated: boolean;
  readOnly?: boolean;
}) {
  const { session } = useAuth();
  const { t } = useTranslation();
  const token = session?.access_token ?? null;
  const seedRef = useRef<string>("");
  const [dirty, setDirty] = useState(false);
  const [focused, setFocused] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [showToast, setShowToast] = useState(false);
  const [toastMessage, setToastMessage] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [loadedFromBackend, setLoadedFromBackend] = useState(false);
  const [toastIsError, setToastIsError] = useState(false);
  const [structureWarning, setStructureWarning] = useState<{
    missing: MissingDocumentSection[];
    action: DocumentAction;
    changed: boolean;
  } | null>(null);
  const pendingWarning = useRef<{ resolve: (accepted: boolean) => void; html: string } | null>(
    null,
  );
  const actionPending = useRef(false);
  const storageKey = `kosmo.phase.${projectId}.${scopeKey}`;

  useEffect(() => {
    const check = (event: Event) => {
      const detail = (event as CustomEvent<{ projectId: string; blocked: boolean }>).detail;
      if (detail.projectId === projectId && (dirty || isSaving || actionPending.current))
        detail.blocked = true;
    };
    window.addEventListener("kosmo:translation-check", check);
    return () => window.removeEventListener("kosmo:translation-check", check);
  }, [projectId, dirty, isSaving]);

  const isContentReady = isGenerated || loadedFromBackend;

  const editor = useEditor({
    extensions: [
      StarterKit,
      Link.configure({ openOnClick: false }),
      Table.configure({ resizable: false }),
      TableRow,
      TableHeader,
      TableCell,
      TaskList,
      TaskItem.configure({ nested: true }),
    ],
    editorProps: {
      attributes: {
        class: `prose-kosmo markdown-body max-w-none px-8 py-7 flex-1 min-h-0 overflow-y-auto kosmo-scroll focus:outline-none text-slate-800 leading-relaxed`,
      },
      handleKeyDown: (view, event) => {
        if (event.key === "Tab") {
          event.preventDefault();
          if (editor) {
            if (event.shiftKey) {
              if (editor.can().liftListItem("listItem")) {
                editor.chain().focus().liftListItem("listItem").run();
              }
            } else {
              if (editor.can().sinkListItem("listItem")) {
                editor.chain().focus().sinkListItem("listItem").run();
              } else {
                editor.chain().focus().insertContent("  ").run();
              }
            }
          }
          return true;
        }
        return false;
      },
    },
    content: "",
    editable: isContentReady && !readOnly && !isSaving,
    onUpdate: ({ editor }) => {
      const html = editor.getHTML();
      if (html !== seedRef.current) {
        userEditedRef.current = true;
        setDirty(true);
      } else {
        setDirty(false);
      }
    },
    onFocus: ({ editor }) => {
      setFocused(true);
      if (!dirty) {
        seedRef.current = editor.getHTML();
      }
    },
    onBlur: () => {
      setFocused(false);
    },
  });

  useEffect(() => {
    // El lock puede activarse a mitad de sesión (arranca un run): reflejar en el editor.
    if (editor && editor.isEditable !== (isContentReady && !readOnly && !isSaving)) {
      editor.setEditable(isContentReady && !readOnly && !isSaving);
    }
  }, [editor, isContentReady, readOnly, isSaving]);

  // Re-seed editor whenever the active doc/scope changes. Load saved content
  // from localStorage (per project + scope) if any, else use the template.
  const [allSpecs] = useProjectSpecs(projectId);
  const userEditedRef = useRef(false);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  useEffect(() => {
    if (!editor) return;
    userEditedRef.current = false;
    const ctrl = new AbortController();
    let html = "";
    try {
      html = localStorage.getItem(storageKey) ?? "";
    } catch {}

    const setEditorContent = (content: string) => {
      if (editor.isDestroyed) return;
      editor.commands.setContent(content);
      setTimeout(() => {
        if (!editor.isDestroyed) {
          seedRef.current = editor.getHTML();
          setDirty(false);
        }
      }, 0);
    };

    // 1. Show cached localStorage optimistically while syncing from authoritative backend DB
    const cleanHtml = html.replace(/<[^>]*>?/gm, "").trim();
    const hasLocalPreview = Boolean(html && cleanHtml.length > 0);
    if (hasLocalPreview) {
      const contentToSet = html.trim().startsWith("<") ? sanitizeHtml(html) : mdToHtml(html);
      setEditorContent(contentToSet);
      setLoadedFromBackend(true);
    } else {
      setEditorContent("");
      setLoadedFromBackend(false);
    }

    // 2. Always fetch authoritative content from backend when authenticated
    if (token) {
      const backendUrl =
        (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
        "http://localhost:8000";
      let url = `${backendUrl}/api/v1/projects/${projectId}/documents/${doc}`;
      if (specId) url += `?spec_id=${specId}`;

      authenticatedFetch(url, {
        headers: { Authorization: `Bearer ${token}` },
        signal: ctrl.signal,
      })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (ctrl.signal.aborted || editor.isDestroyed || userEditedRef.current) return;
          if (data?.content) {
            const raw = String(data.content);
            const htmlContent = raw.trim().startsWith("<") ? sanitizeHtml(raw) : mdToHtml(raw);
            try {
              localStorage.setItem(storageKey, htmlContent);
            } catch {}
            // Also mark as generated so isGenerated becomes true
            if (data.generated) {
              try {
                const genKey = `kosmo.mock.generated.${projectId}`;
                const existing = JSON.parse(localStorage.getItem(genKey) || "{}");
                const currentDocKey = specId ? `${specId}_${doc}` : doc;
                localStorage.setItem(
                  genKey,
                  JSON.stringify({ ...existing, [currentDocKey]: true }),
                );
                window.dispatchEvent(
                  new CustomEvent("kosmo:local", {
                    detail: { key: genKey, value: { ...existing, [currentDocKey]: true } },
                  }),
                );
              } catch {}
            }
            const fetchCleanHtml = htmlContent.replace(/<[^>]*>?/gm, "").trim();
            if (fetchCleanHtml.length > 0) {
              setEditorContent(htmlContent);
              setLoadedFromBackend(true);
            } else if (!hasLocalPreview) {
              setEditorContent(isGenerated ? phaseInitialHtml(doc, specName) : "");
            }
          } else if (!hasLocalPreview) {
            setEditorContent(isGenerated ? phaseInitialHtml(doc, specName) : "");
          }
        })
        .catch((err) => {
          if (ctrl.signal.aborted) return;
          console.error("[PhaseEditor] Failed to load document from backend:", err);
          if (!editor.isDestroyed && !hasLocalPreview) {
            setEditorContent(isGenerated ? phaseInitialHtml(doc, specName) : "");
          }
        });
      return () => ctrl.abort();
    }

    // 3. No token: show template or empty synchronously when no cache exists
    if (!hasLocalPreview) {
      setEditorContent(isGenerated ? phaseInitialHtml(doc, specName) : "");
    }
    return () => ctrl.abort();
  }, [storageKey, doc, specName, isGenerated, projectId, token, specId, editor]);

  const persistDocument = useCallback(async (): Promise<boolean> => {
    if (isSaving || !editor || editor.isDestroyed || readOnly) return false;
    const html = editor.getHTML();
    const dummy = document.createElement("div");
    dummy.innerHTML = sanitizeHtml(html);
    const mdContent = htmlToMd(dummy).trim();
    setIsSaving(true);
    try {
      await apiClient.put(
        `/projects/${projectId}/documents/${doc}`,
        { content: mdContent || html, spec_id: specId || null },
        token,
      );
      // Only cache a version after the server has accepted that exact snapshot.
      try {
        localStorage.setItem(storageKey, html);
      } catch {}
      userEditedRef.current = false;
      seedRef.current = html;
      const unchanged = !editor.isDestroyed && editor.getHTML() === html;
      setDirty(!unchanged);
      setToastIsError(!unchanged);
      if (!unchanged) {
        setToastMessage(t("documentStructure.changedWhileSaving"));
        setShowToast(true);
        return false;
      }
      setToastMessage(t("common.saved", "Guardado exitosamente"));
      setShowToast(true);
      setTimeout(() => setShowToast(false), 2000);
      return true;
    } catch (err) {
      console.error("Error guardando documento:", err);
      // Keep dirty state so a translation cannot overwrite unsaved edits.
      setToastIsError(true);
      setToastMessage(t("documentStructure.saveFailed"));
      setShowToast(true);
      return false;
    } finally {
      setIsSaving(false);
    }
  }, [isSaving, projectId, doc, specId, token, storageKey, editor, t, readOnly]);

  const settleWarning = useCallback(
    (accepted: boolean) => {
      const pending = pendingWarning.current;
      pendingWarning.current = null;
      setStructureWarning(null);
      if (!pending) return;
      const unchanged = editor && !editor.isDestroyed && editor.getHTML() === pending.html;
      if (accepted && !unchanged) {
        setToastIsError(true);
        setToastMessage(t("documentStructure.changedWhileReviewing"));
        setShowToast(true);
      }
      pending.resolve(accepted && !!unchanged);
    },
    [editor, t],
  );
  const cancelWarning = useCallback(() => settleWarning(false), [settleWarning]);

  useEffect(
    () => () => {
      pendingWarning.current?.resolve(false);
      pendingWarning.current = null;
    },
    [],
  );

  const requestDocumentAction = useCallback(
    async (action: DocumentAction): Promise<boolean> => {
      if (actionPending.current || isSaving) return false;
      if (!editor || editor.isDestroyed || !isContentReady) return action === "continue";
      if (readOnly) return action === "continue" && !dirty;
      actionPending.current = true;
      const html = editor.getHTML();
      const changed = html !== seedRef.current;
      try {
        return await runDocumentAction({
          doc,
          document: editor.getJSON(),
          action,
          changed,
          confirm: (missing) =>
            new Promise<boolean>((resolve) => {
              pendingWarning.current = { resolve, html };
              setStructureWarning({ missing, action, changed });
            }),
          save: persistDocument,
        });
      } finally {
        actionPending.current = false;
      }
    },
    [isSaving, editor, isContentReady, readOnly, dirty, doc, persistDocument],
  );

  const onSave = useCallback(() => requestDocumentAction("save"), [requestDocumentAction]);
  useImperativeHandle(
    ref,
    () => ({
      prepareToLeave: () => requestDocumentAction("continue"),
    }),
    [requestDocumentAction],
  );

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (dirty && !isSaving) {
          onSave();
        }
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [dirty, isSaving, onSave]);

  useEffect(() => {
    const onLocalSync = (e: Event) => {
      const ce = e as CustomEvent<{ key: string; value: string }>;
      if (ce.detail?.key === storageKey && editor && !editor.isDestroyed) {
        editor.commands.setContent(ce.detail.value);
        seedRef.current = ce.detail.value;
        setDirty(false);
        setLoadedFromBackend(true);
      }
    };
    window.addEventListener("kosmo:local", onLocalSync as EventListener);
    return () => window.removeEventListener("kosmo:local", onLocalSync as EventListener);
  }, [storageKey, editor]);

  const onCopyMd = async () => {
    try {
      if (!editor) return;
      const dummy = document.createElement("div");
      dummy.innerHTML = editor.getHTML();
      const md = htmlToMd(dummy);
      await navigator.clipboard.writeText(md);
      setToastMessage(t("common.copied", "Copiado exitosamente"));
      setShowToast(true);
      setTimeout(() => setShowToast(false), 2000);
    } catch {}
  };

  const onDownloadMd = () => {
    try {
      if (!editor) return;
      const dummy = document.createElement("div");
      dummy.innerHTML = editor.getHTML();
      const md = htmlToMd(dummy);
      const blob = new Blob([md], { type: "text/markdown" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fileName;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch {}
  };

  return (
    <>
      {expanded && (
        <div
          className="fixed inset-0 z-40 bg-slate-900/40 backdrop-blur-sm"
          onClick={() => setExpanded(false)}
        />
      )}
      <div
        className={
          expanded
            ? "fixed inset-8 z-50 rounded-2xl border border-border bg-card shadow-2xl flex flex-col"
            : "rounded-2xl border border-border bg-card shadow-sm overflow-hidden flex flex-col h-full min-h-0"
        }
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-5 py-3 shrink-0">
          <div className="flex items-center gap-2">
            {(() => {
              const Icon = DOCS[doc]?.icon || FileText;
              return <Icon className="h-4 w-4 text-muted-foreground" />;
            })()}
            <span className="text-sm font-semibold text-slate-800">{fileName}</span>
            {(displaySpecName || specName) && (
              <span className="text-[11px] text-slate-400">· {displaySpecName || specName}</span>
            )}
            {dirty && (
              <div
                className="h-2.5 w-2.5 rounded-full bg-amber-500 flex-shrink-0"
                title={t("editor.unsavedChanges")}
              />
            )}
          </div>
          <div className="flex items-center gap-1">
            {!expanded && (
              <>
                <button
                  onClick={onToggleOutline}
                  title={outlineOpen ? t("common.close") : t("common.open")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium ${outlineOpen ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100"}`}
                >
                  <PanelLeft className="h-3.5 w-3.5" /> {t("workspace.outline")}
                </button>
                <button
                  onClick={onToggleChat}
                  title={chatOpen ? t("workspace.closeChat") : t("workspace.openChat")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium ${chatOpen ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100"}`}
                >
                  <MessageSquare className="h-3.5 w-3.5" /> {t("workspace.chat")}
                </button>
                <div className="mx-1 h-5 w-px bg-slate-200" />
              </>
            )}
            {onRegenerate && isContentReady && (
              <button
                onClick={onRegenerate}
                disabled={readOnly}
                title={
                  readOnly
                    ? t(
                        "workspace.readOnlyDuringCodeGen",
                        "Solo lectura durante la generación de código",
                      )
                    : t("workspace.regeneratePhaseTooltip", "Regenerate this phase with AI")
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/90 dark:bg-indigo-950/80 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 dark:text-indigo-300 shadow-2xs hover:bg-indigo-100 dark:hover:bg-indigo-900 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed mr-1"
              >
                <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
                <span>{t("workspace.regenerate", "Regenerate")}</span>
              </button>
            )}
            {readOnly && (
              <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 border border-amber-200 px-2 py-1 text-[10px] font-semibold text-amber-700 mr-1">
                <Lock className="h-3 w-3 text-amber-600" />{" "}
                {t("workspace.readOnly", "Solo lectura")}
              </span>
            )}
            <IconBtn title={t("common.copy")} onClick={onCopyMd}>
              <Copy className="h-4 w-4" />
            </IconBtn>
            <IconBtn title={t("common.download")} onClick={onDownloadMd}>
              <Download className="h-4 w-4" />
            </IconBtn>
            <IconBtn
              title={expanded ? t("common.restore") : t("common.expand")}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
            </IconBtn>
            {dirty && (
              <button
                onClick={onSave}
                disabled={isSaving}
                className="ml-1 inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
              >
                {isSaving ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                {t("common.save")}
              </button>
            )}
          </div>
        </div>

        {/* Toolbar */}
        <div className="flex items-center gap-0.5 border-b border-border bg-slate-50/60 px-3 py-1.5 overflow-x-auto shrink-0">
          <ToolBtn
            title={t("editor.undo", "Deshacer")}
            onClick={() => editor?.chain().focus().undo().run()}
            disabled={!editor?.can().undo()}
          >
            <Undo2 className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.redo", "Rehacer")}
            onClick={() => editor?.chain().focus().redo().run()}
            disabled={!editor?.can().redo()}
          >
            <Redo2 className="h-4 w-4" />
          </ToolBtn>
          <ToolDiv />
          <ToolBtn
            title={t("editor.bold", "Negrita")}
            onClick={() => editor?.chain().focus().toggleBold().run()}
            active={editor?.isActive("bold")}
          >
            <Bold className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.italic", "Itálica")}
            onClick={() => editor?.chain().focus().toggleItalic().run()}
            active={editor?.isActive("italic")}
          >
            <Italic className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.strike", "Tachado")}
            onClick={() => editor?.chain().focus().toggleStrike().run()}
            active={editor?.isActive("strike")}
          >
            <Strikethrough className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.code", "Código")}
            onClick={() => editor?.chain().focus().toggleCode().run()}
            active={editor?.isActive("code")}
          >
            <Code className="h-4 w-4" />
          </ToolBtn>
          <ToolDiv />
          <ToolBtn
            title={t("editor.heading1", "Título 1")}
            onClick={() => editor?.chain().focus().toggleHeading({ level: 1 }).run()}
            active={editor?.isActive("heading", { level: 1 })}
          >
            <Heading1 className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.heading2", "Título 2")}
            onClick={() => editor?.chain().focus().toggleHeading({ level: 2 }).run()}
            active={editor?.isActive("heading", { level: 2 })}
          >
            <Heading2 className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.heading3", "Título 3")}
            onClick={() => editor?.chain().focus().toggleHeading({ level: 3 }).run()}
            active={editor?.isActive("heading", { level: 3 })}
          >
            <Heading3 className="h-4 w-4" />
          </ToolBtn>
          <ToolDiv />
          <ToolBtn
            title={t("editor.bulletList", "Lista con viñetas")}
            onClick={() => editor?.chain().focus().toggleBulletList().run()}
            active={editor?.isActive("bulletList")}
          >
            <List className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.orderedList", "Lista numerada")}
            onClick={() => editor?.chain().focus().toggleOrderedList().run()}
            active={editor?.isActive("orderedList")}
          >
            <ListOrdered className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.taskList", "Lista de tareas")}
            onClick={() => editor?.chain().focus().toggleTaskList().run()}
            active={editor?.isActive("taskList")}
          >
            <ListTodo className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.blockquote", "Cita")}
            onClick={() => editor?.chain().focus().toggleBlockquote().run()}
            active={editor?.isActive("blockquote")}
          >
            <Quote className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.codeBlock", "Bloque de código")}
            onClick={() => editor?.chain().focus().toggleCodeBlock().run()}
            active={editor?.isActive("codeBlock")}
          >
            <Code2 className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.separator", "Separador")}
            onClick={() => editor?.chain().focus().setHorizontalRule().run()}
          >
            <Minus className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.table", "Tabla")}
            onClick={() =>
              editor?.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
            }
            active={editor?.isActive("table")}
          >
            <TableIcon className="h-4 w-4" />
          </ToolBtn>
          <ToolBtn
            title={t("editor.link", "Enlace")}
            onClick={() => {
              const url = prompt("URL");
              if (url) editor?.chain().focus().setLink({ href: url }).run();
            }}
            active={editor?.isActive("link")}
          >
            <LinkIcon className="h-4 w-4" />
          </ToolBtn>
        </div>

        {/* Editor surface */}
        <div className="flex-1 min-h-0 relative flex flex-col">
          {!isContentReady && (
            <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-card text-center p-6">
              <div className="h-16 w-16 rounded-2xl bg-slate-100 flex items-center justify-center mb-4">
                <FileText className="h-8 w-8 text-slate-300" />
              </div>
              <h3 className="text-lg font-medium text-slate-800">{t("workspace.emptyDocument")}</h3>
              <p className="mt-1 text-sm text-slate-500 max-w-sm">
                {t("workspace.emptyDocumentDesc")}
              </p>
            </div>
          )}
          <div
            data-editor-scope={scopeKey}
            className={`flex-1 min-h-0 flex flex-col ${focused ? "ring-1 ring-indigo-200/60 ring-inset" : ""}`}
          >
            <EditorContent editor={editor} className="flex-1 min-h-0 flex flex-col" />
          </div>
          {showToast && (
            <div className="absolute bottom-8 left-1/2 -translate-x-1/2 z-50 rounded-full bg-slate-800 text-white px-4 py-2 text-sm shadow-lg flex items-center gap-2 animate-in fade-in slide-in-from-bottom-4 duration-300">
              {toastIsError ? (
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
              ) : (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              )}{" "}
              {toastMessage}
            </div>
          )}
        </div>
      </div>
      {structureWarning && (
        <DocumentStructureModal
          doc={doc}
          {...structureWarning}
          onCancel={cancelWarning}
          onConfirm={() => settleWarning(true)}
        />
      )}
    </>
  );
}

export function phaseInitialHtml(doc: DocKey, specName?: string | null, _variantIdx = 0) {
  const pending = i18n.t("phaseInitial.pending");
  const spec = specName ?? i18n.t("phaseInitial.spec");
  if (doc === "brief") {
    return `
      <h1>${i18n.t("phaseInitial.productBrief")}</h1>
      <p><em>${pending}</em></p>
    `;
  }
  if (doc === "overview") {
    return `
      <h1>${i18n.t("workspace.overview")} · ${spec}</h1>
      <p><em>${pending}</em></p>
    `;
  }
  if (doc === "requirements") {
    return `
      <h1>${i18n.t("workspace.requirements")} · ${spec}</h1>
      <p><em>${pending}</em></p>
    `;
  }
  if (doc === "roadmap") {
    return `
      <h1>${i18n.t("workspace.roadmap")}</h1>
      <p><em>${pending}</em></p>
    `;
  }
  if (doc === "design" || doc === "design_doc") {
    return `
      <h1>${i18n.t("phaseInitial.fullStackDesign")} · ${spec}</h1>
      <p><em>${pending}</em></p>
    `;
  }
  if (doc === "design_research") {
    return `
      <h1>${i18n.t("phaseInitial.researchAndDecisions")}</h1>
      <p><em>${i18n.t("phaseInitial.noResearch", { spec })}</em></p>
    `;
  }
  if (doc === "design_json") {
    return `
      <h1>${i18n.t("phaseInitial.semanticArchitecture")}</h1>
      <p><em>${pending}</em></p>
    `;
  }
  return `
    <h1>${doc} · ${spec}</h1>
    <p><em>${pending}</em></p>
  `;
}

/* ============== CHAT ============== */
