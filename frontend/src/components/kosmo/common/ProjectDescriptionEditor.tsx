import { useEffect, useRef, useState } from "react";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Bold, Italic, List, ListOrdered, Code, FileCode2, Eye } from "lucide-react";
import { useTranslation } from "react-i18next";
import { htmlToMd, mdToHtml } from "@/lib/markdown";

interface ProjectDescriptionEditorProps {
  value: string;
  onChange: (markdown: string) => void;
  placeholder?: string;
  disabled?: boolean;
  maxLength?: number;
  resetKey?: string;
}

export function ProjectDescriptionEditor({
  value,
  onChange,
  placeholder,
  disabled = false,
  maxLength = 2000,
  resetKey = "",
}: ProjectDescriptionEditorProps) {
  const { t } = useTranslation();
  const [rawMode, setRawMode] = useState(false);
  const lastEmittedRef = useRef<string>(value);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  const editor = useEditor({
    extensions: [StarterKit],
    editable: !disabled,
    content: mdToHtml(value || ""),
    editorProps: {
      attributes: {
        class:
          "project-desc-prose markdown-body max-w-none px-3 py-2.5 min-h-[120px] max-h-[260px] overflow-y-auto focus:outline-none text-sm text-foreground leading-relaxed",
      },
    },
    onUpdate: ({ editor: ed }) => {
      const container = document.createElement("div");
      container.innerHTML = ed.getHTML();
      const md = htmlToMd(container).trim();
      lastEmittedRef.current = md;
      onChangeRef.current(md);
    },
  });

  useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    editor.setEditable(!disabled);
  }, [editor, disabled]);

  useEffect(() => {
    if (!editor || editor.isDestroyed) return;
    if (value === lastEmittedRef.current) return;
    lastEmittedRef.current = value;
    editor.commands.setContent(mdToHtml(value || ""));
  }, [editor, value, resetKey]);

  const trimmedLength = value.trim().length;
  const tooLong = trimmedLength > maxLength;

  return (
    <div className="mt-1">
      <div
        className={`rounded-md border bg-card transition-colors overflow-hidden ${
          tooLong
            ? "border-rose-400 ring-1 ring-rose-500/30"
            : disabled
              ? "border-border/70 bg-muted/40 opacity-80 cursor-not-allowed"
              : "border-border focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20"
        }`}
      >
        <div className="flex items-center justify-between gap-2 border-b border-border/70 bg-slate-50/70 dark:bg-slate-900/40 px-2.5 py-1.5">
          <div className="flex items-center gap-0.5">
            {!rawMode && (
              <>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => editor?.chain().focus().toggleBold().run()}
                  title={t("editor.bold", "Negrita")}
                  className={`rounded p-1 text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer ${
                    editor?.isActive("bold") ? "bg-indigo-100 text-indigo-700" : ""
                  }`}
                >
                  <Bold className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => editor?.chain().focus().toggleItalic().run()}
                  title={t("editor.italic", "Cursiva")}
                  className={`rounded p-1 text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer ${
                    editor?.isActive("italic") ? "bg-indigo-100 text-indigo-700" : ""
                  }`}
                >
                  <Italic className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => editor?.chain().focus().toggleBulletList().run()}
                  title={t("editor.bulletList", "Lista")}
                  className={`rounded p-1 text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer ${
                    editor?.isActive("bulletList") ? "bg-indigo-100 text-indigo-700" : ""
                  }`}
                >
                  <List className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => editor?.chain().focus().toggleOrderedList().run()}
                  title={t("editor.orderedList", "Lista numerada")}
                  className={`rounded p-1 text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer ${
                    editor?.isActive("orderedList") ? "bg-indigo-100 text-indigo-700" : ""
                  }`}
                >
                  <ListOrdered className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => editor?.chain().focus().toggleCode().run()}
                  title={t("editor.inlineCode", "Código")}
                  className={`rounded p-1 text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer ${
                    editor?.isActive("code") ? "bg-indigo-100 text-indigo-700" : ""
                  }`}
                >
                  <Code className="h-3.5 w-3.5" />
                </button>
              </>
            )}
          </div>
          <button
            type="button"
            onClick={() => {
              if (rawMode && editor && !editor.isDestroyed) {
                lastEmittedRef.current = value;
                editor.commands.setContent(mdToHtml(value || ""));
              }
              setRawMode((prev) => !prev);
            }}
            className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 cursor-pointer"
          >
            {rawMode ? <Eye className="h-3 w-3" /> : <FileCode2 className="h-3 w-3" />}
            <span>{rawMode ? t("editor.visual", "Visual") : "Markdown"}</span>
          </button>
        </div>

        {rawMode ? (
          <textarea
            value={value}
            disabled={disabled}
            onChange={(e) => {
              const next = e.target.value;
              lastEmittedRef.current = next;
              onChange(next);
            }}
            placeholder={placeholder}
            rows={5}
            className="w-full px-3 py-2.5 font-mono text-xs bg-transparent focus:outline-none disabled:cursor-not-allowed resize-y"
          />
        ) : (
          <div
            className={
              disabled
                ? "relative cursor-not-allowed [&_.ProseMirror]:cursor-not-allowed"
                : "relative"
            }
          >
            {!value && (editor?.isEmpty ?? true) && placeholder && (
              <span className="pointer-events-none absolute top-2.5 left-3 right-3 text-sm leading-relaxed text-slate-400 select-none">
                {placeholder}
              </span>
            )}
            <EditorContent editor={editor} />
          </div>
        )}
      </div>

      <div className="mt-1 flex items-center justify-between gap-2">
        <span className="text-[11px] text-muted-foreground">
          {t("common.markdownSupported", "Soporta Markdown")}
        </span>
        <span
          className={`text-[11px] tabular-nums ${
            tooLong ? "text-rose-600 dark:text-rose-400 font-medium" : "text-muted-foreground"
          }`}
        >
          {trimmedLength} / {maxLength}
        </span>
      </div>
    </div>
  );
}
