import { authenticatedFetch } from "@/lib/api/client";
import { useState, useEffect, useMemo, useRef, useCallback } from "react";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Link from "@tiptap/extension-link";
import Table from "@tiptap/extension-table";
import TableRow from "@tiptap/extension-table-row";
import TableHeader from "@tiptap/extension-table-header";
import TableCell from "@tiptap/extension-table-cell";
import TaskList from "@tiptap/extension-task-list";
import TaskItem from "@tiptap/extension-task-item";
import {
  Bold,
  Italic,
  Strikethrough,
  Code,
  Heading1,
  Heading2,
  Heading3,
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
  Check,
  Save,
  RotateCcw,
  CheckCircle2,
  FileCode2,
  Eye,
  ShieldCheck,
  Lock,
  Cpu,
  Sparkles,
  Database,
  Layers,
} from "lucide-react";
import { Badge, ToolBtn, ToolDiv } from "@/components/kosmo/common";
import { useLocal } from "@/hooks/use-local";
import { useAuth } from "@/hooks/use-auth";
import { useProjectLock } from "@/hooks/use-project-lock";
import { apiClient } from "@/lib/api/client";
import { mdToHtml, htmlToMd } from "@/lib/markdown";
import { useTranslation } from "react-i18next";

export const CANONICAL_CONSTITUTION = `# Constitución Técnica del Proyecto (Steering)

## 1. Visión y Estrategia de Arquitectura
- **Patrón Arquitectónico:** Monolito Modular (Modular Monolith) con descomposición por Rebanadas Verticales de Dominio (Vertical Slicing).
- **Aislamiento Funcional:** Cada módulo encapsula su propia lógica de negocio, contratos de API, esquemas Pydantic y persistencia, comunicándose mediante interfaces bien definidas.
- **Entorno de Ejecución:** Prototipo local (MVP) autónomo y ejecutable en máquina de desarrollo.

## 2. Convenciones de Stack Tecnológico

### Frontend
- **Framework:** React 18 con Vite 5
- **Lenguaje:** TypeScript estricto (Strict Mode)
- **Estilos:** TailwindCSS v3
- **Iconografía:** Lucide React (\`lucide-react\`)
- **Ruteo:** React Router (\`react-router-dom@6\`)
- **Estilo Visual:** \`rounded-2xl\`, sombras sutiles (\`shadow-sm\`), paleta pizarra (\`bg-slate-50\`), tipografía clara y transiciones fluidas.

### Backend
- **Framework:** FastAPI (Python 3.12+)
- **Validación y DTOs:** Pydantic v2 (\`BaseModel\`, \`Field\`)
- **ORM / Persistencia:** SQLAlchemy 2.0
- **Base de Datos:** PostgreSQL en Render y verificación mediante \`DATABASE_URL\`; SQLite solo en pruebas locales aisladas
- **Migraciones:** Alembic versionado; ejecutar \`alembic upgrade head\` antes de arrancar
- **Prohibido:** \`Base.metadata.create_all\` como estrategia de producción o modificar migraciones publicadas
- **Estructura de Capas:** Routers -> Services -> Repositories -> Models

### API & Seguridad
- **Estilo de API:** RESTful con respuestas JSON estructuradas y tipadas.
- **Autenticación & Autorización:** JWT con control de acceso basado en roles (RBAC) multi-tenant básico.
- **Documentación de API:** Swagger / OpenAPI interactivo en \`/docs\`.
- **CORS:** Middleware \`CORSMiddleware\` leyendo \`BACKEND_CORS_ORIGINS\` y compatible con dominios \`*.onrender.com\`.

### Entorno y Dependencias
- **Tipo:** Aplicación ejecutable localmente y desplegable en Render.
- **Regla:** PostgreSQL es el motor de producción y verificación; SQLite solo se usa en pruebas locales aisladas. Las migraciones viven en \`src/backend/migrations/versions/\`.

## 3. Principios y Reglas de Desarrollo
1. **Completitud y Cero Mocks Incompletos:** Todo endpoint y servicio debe implementar lógica real de persistencia y validación.
2. **Consistencia Cross-Artifact:** Los modelos y esquemas backend deben alinearse fielmente con los artefactos de Requisitos y Diseño.
3. **Manejo Robusto de Errores:** Respuestas de error estandarizadas con códigos HTTP semánticos (400, 401, 403, 404, 422, 500).
`;

export function StandardsTab({ projectId }: { projectId?: string }) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const { projectLocked } = useProjectLock(projectId ?? "", []);

  const storageKey = projectId ? `kosmo.project.${projectId}.steering` : "kosmo.workspace.steering";

  const [localStored, setLocalStored] = useLocal<string>(storageKey, CANONICAL_CONSTITUTION);

  const [rawMode, setRawMode] = useState<boolean>(false);
  const [rawText, setRawText] = useState<string>(localStored || CANONICAL_CONSTITUTION);
  const [dirty, setDirty] = useState<boolean>(false);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);
  const [showToast, setShowToast] = useState<boolean>(false);
  const [toastMessage, setToastMessage] = useState<string>("");
  const seedRef = useRef<string>("");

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
        class:
          "prose-kosmo markdown-body max-w-none px-8 py-7 flex-1 min-h-[500px] overflow-y-auto kosmo-scroll focus:outline-none text-slate-800 dark:text-slate-200 leading-relaxed",
      },
    },
    content: "",
    onUpdate: ({ editor }) => {
      const html = editor.getHTML();
      if (html !== seedRef.current) {
        setDirty(true);
      } else {
        setDirty(false);
      }
    },
  });

  // Seed editor from local storage or backend
  const loadInitialContent = useCallback(
    (mdContent: string) => {
      if (!editor || editor.isDestroyed) return;
      const html = mdToHtml(mdContent);
      editor.commands.setContent(html);
      seedRef.current = html;
      setRawText(mdContent);
      setDirty(false);
    },
    [editor],
  );

  // Initial load
  useEffect(() => {
    if (!editor) return;

    // 1. Initial seed with stored content
    loadInitialContent(localStored || CANONICAL_CONSTITUTION);

    // 2. Fetch from backend if project scope
    if (projectId && token) {
      const backendUrl =
        (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
        "http://localhost:8000";

      authenticatedFetch(`${backendUrl}/api/v1/projects/${projectId}/documents/steering`, {
        headers: { Authorization: `Bearer ${token}` },
      })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data?.content && data.content.trim().length > 10 && !editor.isDestroyed) {
            loadInitialContent(data.content);
            setLocalStored(data.content);
          }
        })
        .catch((err) => console.log("Notice: using local steering defaults", err));
    }
  }, [editor, projectId, token, localStored, loadInitialContent, setLocalStored]);

  // Switch between Visual and Raw Markdown mode
  const handleToggleRawMode = () => {
    if (!rawMode) {
      // Switching to RAW: extract MD from editor
      if (editor) {
        const dummy = document.createElement("div");
        dummy.innerHTML = editor.getHTML();
        const md = htmlToMd(dummy);
        setRawText(md);
      }
      setRawMode(true);
    } else {
      // Switching to VISUAL: set MD to editor
      if (editor) {
        const html = mdToHtml(rawText);
        editor.commands.setContent(html);
        seedRef.current = html;
      }
      setRawMode(false);
    }
  };

  // Copy Markdown
  const handleCopyMd = async () => {
    try {
      let md = rawText;
      if (!rawMode && editor) {
        const dummy = document.createElement("div");
        dummy.innerHTML = editor.getHTML();
        md = htmlToMd(dummy);
      }
      await navigator.clipboard.writeText(md);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {}
  };

  // Restore Canonical Constitution
  const handleRestoreDefault = () => {
    if (
      window.confirm(
        t(
          "constitution.restoreConfirm",
          "Restore the Technical Constitution to the recommended canonical template?",
        ),
      )
    ) {
      if (rawMode) {
        setRawText(CANONICAL_CONSTITUTION);
        setDirty(true);
      } else if (editor) {
        const html = mdToHtml(CANONICAL_CONSTITUTION);
        editor.commands.setContent(html);
        setDirty(true);
      }
    }
  };

  // Save changes
  const handleSave = async () => {
    if (isSaving || projectLocked) return;

    let finalMd = rawText;
    let finalHtml = "";
    if (!rawMode && editor) {
      finalHtml = editor.getHTML();
      const dummy = document.createElement("div");
      dummy.innerHTML = finalHtml;
      finalMd = htmlToMd(dummy);
    } else {
      finalHtml = mdToHtml(rawText);
    }

    setIsSaving(true);
    try {
      setLocalStored(finalMd);
      if (editor) {
        seedRef.current = finalHtml;
      }
      setDirty(false);

      if (projectId && token) {
        await apiClient.put(
          `/projects/${projectId}/documents/steering`,
          { content: finalMd },
          token,
        );
      }

      setToastMessage(t("constitution.saved", "Technical Constitution saved successfully!"));
      setShowToast(true);
      setTimeout(() => setShowToast(false), 2500);
    } catch (err) {
      console.error("Error saving steering document:", err);
      setToastMessage(t("constitution.savedLocally", "Saved locally"));
      setShowToast(true);
      setTimeout(() => setShowToast(false), 2500);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="w-full flex-1 flex flex-col space-y-5">
      {/* Top Header Card */}
      <div className="w-full rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div className="grid h-11 w-11 place-items-center rounded-xl bg-violet-100 dark:bg-violet-950/60 text-violet-600 dark:text-violet-400 shadow-xs">
              <ShieldCheck className="h-6 w-6" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">
                  {projectId
                    ? t("constitution.projectTitle", "Project Technical Constitution (Steering)")
                    : t("constitution.globalTitle", "Global Technical Constitution (Steering)")}
                </h2>
                <Badge tone="indigo">Markdown</Badge>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {t(
                  "constitution.description",
                  "Technology conventions, architecture guidelines, and design patterns that guide LLM agents and Quality Gates.",
                )}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 self-end sm:self-auto">
            {projectLocked && (
              <span className="text-xs font-semibold text-amber-700 dark:text-amber-300 flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900">
                <Lock className="h-3 w-3" /> Solo lectura durante la generación de código
              </span>
            )}
            {dirty && (
              <span className="text-xs font-semibold text-amber-600 dark:text-amber-400 flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900">
                <span className="h-2 w-2 rounded-full bg-amber-500 animate-pulse" />
                {t("constitution.pendingChanges", "Pending changes")}
              </span>
            )}
          </div>
        </div>

        {/* Quick Tech Stack Ribbon */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-1 text-xs">
          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Cpu className="h-4 w-4 text-sky-500 shrink-0" />
            <div className="truncate">
              <span className="text-[10px] text-slate-400 block font-medium">Frontend</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                React 18 · Vite 5 · Tailwind 3
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Sparkles className="h-4 w-4 text-emerald-500 shrink-0" />
            <div className="truncate">
              <span className="text-[10px] text-slate-400 block font-medium">Backend</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                FastAPI · Pydantic v2
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Database className="h-4 w-4 text-amber-500 shrink-0" />
            <div className="truncate">
              <span className="text-[10px] text-slate-400 block font-medium">
                {t("constitution.database", "Database")}
              </span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                PostgreSQL (producción/verificación) · SQLite (pruebas)
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Layers className="h-4 w-4 text-violet-500 shrink-0" />
            <div className="truncate">
              <span className="text-[10px] text-slate-400 block font-medium">
                {t("constitution.architecture", "Architecture")}
              </span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                Monolito Modular · RBAC
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Editor Container with KOSMO Standard Toolbar & TipTap Surface */}
      <div className="w-full flex-1 min-h-[580px] rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm flex flex-col overflow-hidden">
        {/* Editor Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/80 px-4 py-2 text-xs">
          {/* Rich text formatting tools (only in visual mode) */}
          <div className="flex items-center gap-0.5 flex-wrap">
            {!rawMode ? (
              <>
                <ToolBtn
                  title={t("constitution.undo", "Undo (Ctrl+Z)")}
                  onClick={() => editor?.chain().focus().undo().run()}
                  disabled={!editor?.can().undo()}
                >
                  <Undo2 className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.redo", "Redo (Ctrl+Y)")}
                  onClick={() => editor?.chain().focus().redo().run()}
                  disabled={!editor?.can().redo()}
                >
                  <Redo2 className="h-4 w-4" />
                </ToolBtn>

                <ToolDiv />

                <ToolBtn
                  title={t("constitution.heading1", "Heading 1")}
                  onClick={() => editor?.chain().focus().toggleHeading({ level: 1 }).run()}
                  active={editor?.isActive("heading", { level: 1 })}
                >
                  <Heading1 className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.heading2", "Heading 2")}
                  onClick={() => editor?.chain().focus().toggleHeading({ level: 2 }).run()}
                  active={editor?.isActive("heading", { level: 2 })}
                >
                  <Heading2 className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.heading3", "Heading 3")}
                  onClick={() => editor?.chain().focus().toggleHeading({ level: 3 }).run()}
                  active={editor?.isActive("heading", { level: 3 })}
                >
                  <Heading3 className="h-4 w-4" />
                </ToolBtn>

                <ToolDiv />

                <ToolBtn
                  title={t("constitution.bold", "Bold")}
                  onClick={() => editor?.chain().focus().toggleBold().run()}
                  active={editor?.isActive("bold")}
                >
                  <Bold className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.italic", "Italic")}
                  onClick={() => editor?.chain().focus().toggleItalic().run()}
                  active={editor?.isActive("italic")}
                >
                  <Italic className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.strikethrough", "Strikethrough")}
                  onClick={() => editor?.chain().focus().toggleStrike().run()}
                  active={editor?.isActive("strike")}
                >
                  <Strikethrough className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.inlineCode", "Inline code")}
                  onClick={() => editor?.chain().focus().toggleCode().run()}
                  active={editor?.isActive("code")}
                >
                  <Code className="h-4 w-4" />
                </ToolBtn>

                <ToolDiv />

                <ToolBtn
                  title={t("constitution.bulletList", "Bulleted list")}
                  onClick={() => editor?.chain().focus().toggleBulletList().run()}
                  active={editor?.isActive("bulletList")}
                >
                  <List className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.orderedList", "Numbered list")}
                  onClick={() => editor?.chain().focus().toggleOrderedList().run()}
                  active={editor?.isActive("orderedList")}
                >
                  <ListOrdered className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.quote", "Quote")}
                  onClick={() => editor?.chain().focus().toggleBlockquote().run()}
                  active={editor?.isActive("blockquote")}
                >
                  <Quote className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.codeBlock", "Code block")}
                  onClick={() => editor?.chain().focus().toggleCodeBlock().run()}
                  active={editor?.isActive("codeBlock")}
                >
                  <Code2 className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.horizontalRule", "Horizontal rule")}
                  onClick={() => editor?.chain().focus().setHorizontalRule().run()}
                >
                  <Minus className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.insertTable", "Insert table")}
                  onClick={() =>
                    editor
                      ?.chain()
                      .focus()
                      .insertTable({ rows: 3, cols: 3, withHeaderRow: true })
                      .run()
                  }
                  active={editor?.isActive("table")}
                >
                  <TableIcon className="h-4 w-4" />
                </ToolBtn>
                <ToolBtn
                  title={t("constitution.link", "Link")}
                  onClick={() => {
                    const url = prompt(t("constitution.enterUrl", "Enter URL:"));
                    if (url) editor?.chain().focus().setLink({ href: url }).run();
                  }}
                  active={editor?.isActive("link")}
                >
                  <LinkIcon className="h-4 w-4" />
                </ToolBtn>
              </>
            ) : (
              <span className="text-xs font-mono text-slate-500 py-1 px-2">
                {t("constitution.rawModeActive", "Raw Markdown editor mode active")}
              </span>
            )}
          </div>

          {/* Right actions */}
          <div className="flex items-center gap-2">
            {/* Raw / Visual toggle */}
            <button
              type="button"
              onClick={handleToggleRawMode}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700/80 transition cursor-pointer shadow-2xs"
              title={t(
                "constitution.toggleRawMode",
                "Toggle between visual Markdown editing and .md source code",
              )}
            >
              {rawMode ? (
                <>
                  <Eye className="h-3.5 w-3.5 text-violet-500" />
                  <span>{t("constitution.visualMode", "Visual mode")}</span>
                </>
              ) : (
                <>
                  <FileCode2 className="h-3.5 w-3.5 text-slate-500" />
                  <span>{t("constitution.markdownSource", "Source .md")}</span>
                </>
              )}
            </button>

            {/* Copy button */}
            <button
              type="button"
              onClick={handleCopyMd}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700/80 transition cursor-pointer shadow-2xs"
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-500" />
                  <span className="text-emerald-600 dark:text-emerald-400">
                    {t("constitution.copied", "Copiado")}
                  </span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5 text-slate-400" />
                  <span>{t("constitution.copyMarkdown", "Copy .md")}</span>
                </>
              )}
            </button>

            {/* Restore Canonical */}
            <button
              type="button"
              onClick={handleRestoreDefault}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700/80 transition cursor-pointer shadow-2xs"
              title={t("constitution.restoreTitle", "Restore the official Technical Constitution")}
            >
              <RotateCcw className="h-3.5 w-3.5 text-slate-400" />
              <span>{t("common.restore", "Restore")}</span>
            </button>

            {/* Save Button */}
            <button
              type="button"
              onClick={handleSave}
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-700 text-xs font-semibold text-white shadow-xs transition cursor-pointer disabled:opacity-50"
            >
              <Save className={`h-3.5 w-3.5 ${isSaving ? "animate-spin" : ""}`} />
              <span>{isSaving ? t("common.saving", "Saving...") : t("common.save", "Save")}</span>
            </button>
          </div>
        </div>

        {/* Editor Body Surface */}
        <div className="w-full flex-1 flex flex-col min-h-[500px] relative bg-white dark:bg-slate-900">
          {rawMode ? (
            <textarea
              value={rawText}
              onChange={(e) => {
                setRawText(e.target.value);
                setDirty(true);
              }}
              rows={26}
              className="w-full flex-1 p-8 font-mono text-xs text-slate-800 dark:text-slate-200 bg-transparent border-0 focus:outline-none focus:ring-0 resize-y leading-relaxed"
              placeholder={t(
                "constitution.placeholder",
                "Write the Technical Constitution in Markdown...",
              )}
            />
          ) : (
            <div className="w-full flex-1 flex flex-col">
              <EditorContent editor={editor} className="w-full flex-1 flex flex-col" />
            </div>
          )}
        </div>
      </div>

      {/* Floating Toast Notification */}
      {showToast && (
        <div className="fixed bottom-8 left-1/2 -translate-x-1/2 z-50 rounded-full bg-slate-900 dark:bg-slate-100 text-white dark:text-slate-900 px-5 py-2.5 text-xs font-semibold shadow-2xl flex items-center gap-2 animate-in fade-in slide-in-from-bottom-4 duration-300">
          <CheckCircle2 className="h-4 w-4 text-emerald-400 dark:text-emerald-600" />
          <span>{toastMessage}</span>
        </div>
      )}
    </div>
  );
}
