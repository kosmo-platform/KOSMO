import { useState, useEffect, useMemo } from "react";
import {
  Copy,
  Check,
  FileCode2,
  Eye,
  ShieldCheck,
  Lock,
  Cpu,
  Sparkles,
  Database,
  Layers,
} from "lucide-react";
import { Badge } from "@/components/kosmo/common";
import { useAuth } from "@/hooks/use-auth";
import { useCodegenSettings } from "@/hooks/use-codegen-settings";
import { getProjectDocumentContent } from "@/lib/api/api";
import { mdToHtml } from "@/lib/markdown";
import { useTranslation } from "react-i18next";

export function StandardsTab({ projectId }: { projectId?: string }) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const codegenSettings = useCodegenSettings();
  const defaultSteeringMarkdown = codegenSettings.default_steering_markdown ?? "";
  const technologyStack = codegenSettings.technology_stack;

  const [projectSteeringContent, setProjectSteeringContent] = useState<string | null>(null);
  const [rawMode, setRawMode] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);

  useEffect(() => {
    if (!projectId || !token) {
      setProjectSteeringContent(null);
      return;
    }
    const controller = new AbortController();
    getProjectDocumentContent(token, projectId, "steering", null, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted && data?.content && data.content.trim().length > 10) {
          setProjectSteeringContent(data.content);
        } else if (!controller.signal.aborted) {
          setProjectSteeringContent(null);
        }
      })
      .catch(() => {});

    return () => {
      controller.abort();
    };
  }, [projectId, token]);

  const content = projectSteeringContent ?? defaultSteeringMarkdown;

  const renderedHtml = useMemo(() => mdToHtml(content), [content]);

  const handleCopyMd = () => {
    navigator.clipboard?.writeText(content).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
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

          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/70 px-3 py-1 text-xs font-medium text-slate-600 dark:text-slate-300 self-end sm:self-auto">
            <Lock className="h-3.5 w-3.5 text-slate-400" />
            {t("constitution.readOnlyBadge", "Solo lectura (estándar oficial KOSMO)")}
          </span>
        </div>

        {/* Quick Tech Stack Ribbon (from backend SSOT) */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-1 text-xs">
          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Cpu className="h-4 w-4 text-sky-500 shrink-0" />
            <div className="min-w-0 truncate">
              <span className="text-[10px] text-slate-400 block font-medium">Frontend</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {technologyStack?.frontend_runtime || "React · Vite · Tailwind"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Sparkles className="h-4 w-4 text-emerald-500 shrink-0" />
            <div className="min-w-0 truncate">
              <span className="text-[10px] text-slate-400 block font-medium">Backend</span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {technologyStack?.backend_runtime || "FastAPI · Python"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Database className="h-4 w-4 text-amber-500 shrink-0" />
            <div className="min-w-0 truncate">
              <span className="text-[10px] text-slate-400 block font-medium">
                {t("constitution.database", "Database")}
              </span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {technologyStack?.database_runtime || "SQLite · SQLAlchemy · Alembic"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/80 dark:border-slate-700/80">
            <Layers className="h-4 w-4 text-violet-500 shrink-0" />
            <div className="min-w-0 truncate">
              <span className="text-[10px] text-slate-400 block font-medium">
                {t("constitution.architecture", "Architecture")}
              </span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {technologyStack?.display_name || "FastAPI + React"}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Read-Only Document Container */}
      <div className="w-full flex-1 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm flex flex-col overflow-hidden">
        <div className="flex items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/80 px-4 py-2.5 text-xs">
          <span className="text-slate-500 dark:text-slate-400 font-medium">
            {t("constitution.officialReference", "Referencia técnica en solo lectura")}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setRawMode((prev) => !prev)}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700/80 transition cursor-pointer shadow-2xs"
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
          </div>
        </div>

        <div className="w-full flex-1 overflow-y-auto p-8 bg-white dark:bg-slate-900">
          {rawMode ? (
            <pre className="whitespace-pre-wrap font-mono text-xs text-slate-800 dark:text-slate-200 leading-relaxed">
              {content}
            </pre>
          ) : (
            <div
              className="prose-kosmo markdown-body max-w-none text-slate-800 dark:text-slate-200 leading-relaxed"
              dangerouslySetInnerHTML={{ __html: renderedHtml }}
            />
          )}
        </div>
      </div>
    </div>
  );
}
