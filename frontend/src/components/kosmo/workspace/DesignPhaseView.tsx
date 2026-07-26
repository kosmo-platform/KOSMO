import { useState, useEffect } from "react";
import { Layers, FileText, Compass, FolderTree, Loader2 } from "lucide-react";
import { ApollonDesignEditor } from "./ApollonDesignEditor";
import { PhaseEditor } from "./PhaseEditor";
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api/client";

export function DesignPhaseView({
  projectId,
  specId,
  specName,
  chatOpen,
  onToggleChat,
  outlineOpen,
  onToggleOutline,
  onRegenerate,
  isGenerated,
}: {
  projectId: string;
  specId: string | null;
  specName: string | null;
  chatOpen: boolean;
  onToggleChat: () => void;
  outlineOpen: boolean;
  onToggleOutline: () => void;
  onRegenerate: () => void;
  isGenerated: boolean;
}) {
  const [activeTab, setActiveTab] = useState<"doc" | "tree" | "uml">("doc");
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const [designDocContent, setDesignDocContent] = useState<string>("");
  const [loadingDoc, setLoadingDoc] = useState<boolean>(false);

  useEffect(() => {
    if (!token || !projectId) return;
    setLoadingDoc(true);
    const specQuery = specId ? `?spec_id=${specId}` : "";
    apiClient
      .get<{ content: string | null }>(
        `/projects/${projectId}/documents/design_doc${specQuery}`,
        token,
      )
      .then((res) => {
        if (res?.content) {
          setDesignDocContent(res.content);
        }
      })
      .catch(() => {})
      .finally(() => setLoadingDoc(false));
  }, [token, projectId, specId]);

  return (
    <div className="flex flex-col h-full min-h-0 w-full overflow-hidden bg-card text-card-foreground">
      {/* Header Tabs with full Light & Dark Mode support */}
      <div className="flex items-center justify-start px-3 py-2 bg-slate-100/90 dark:bg-slate-900/90 border-b border-slate-200 dark:border-slate-800 shrink-0 rounded-t-2xl">
        <div className="flex items-center gap-1.5 overflow-x-auto kosmo-scroll">
          <button
            onClick={() => setActiveTab("doc")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "doc"
                ? "bg-white dark:bg-slate-800 text-indigo-700 dark:text-indigo-300 shadow-xs border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800/60"
            }`}
          >
            <FileText className="h-3.5 w-3.5 text-indigo-500 dark:text-indigo-400" />
            <span>Especificación Full-Stack (MD)</span>
          </button>

          <button
            onClick={() => setActiveTab("tree")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "tree"
                ? "bg-white dark:bg-slate-800 text-amber-700 dark:text-amber-300 shadow-xs border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800/60"
            }`}
          >
            <FolderTree className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
            <span>Estructura de Directorios</span>
          </button>

          <button
            onClick={() => setActiveTab("uml")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "uml"
                ? "bg-white dark:bg-slate-800 text-emerald-700 dark:text-emerald-300 shadow-xs border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800/60"
            }`}
          >
            <Layers className="h-3.5 w-3.5 text-emerald-500 dark:text-emerald-400" />
            <span>Diagrama UML (Apollon)</span>
          </button>
        </div>
      </div>

      {/* Main Tab Content */}
      <div className="flex-1 min-h-0 min-w-0 relative">
        {activeTab === "doc" && (
          <PhaseEditor
            projectId={projectId}
            specId={specId}
            scopeKey={specId ? `${specId}_design_doc` : "design_doc"}
            doc="design_doc"
            fileName="design.md"
            specName={specName}
            chatOpen={chatOpen}
            onToggleChat={onToggleChat}
            outlineOpen={outlineOpen}
            onToggleOutline={onToggleOutline}
            onRegenerate={onRegenerate}
            isGenerated={isGenerated}
          />
        )}

        {activeTab === "tree" && (
          <DirectoryTreeTab content={designDocContent} loading={loadingDoc} />
        )}

        {activeTab === "uml" && (
          <ApollonDesignEditor
            projectId={projectId}
            specId={specId}
            specName={specName}
            chatOpen={chatOpen}
            onToggleChat={onToggleChat}
            outlineOpen={outlineOpen}
            onToggleOutline={onToggleOutline}
            onRegenerate={onRegenerate}
            isGenerated={isGenerated}
          />
        )}
      </div>
    </div>
  );
}

function DirectoryTreeTab({ content, loading }: { content: string; loading: boolean }) {
  if (loading) {
    return (
      <div className="h-full grid place-items-center bg-card text-card-foreground">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="h-7 w-7 text-indigo-500 animate-spin" />
          <span className="text-sm font-medium text-slate-600 dark:text-slate-400">
            Cargando árbol de directorios…
          </span>
        </div>
      </div>
    );
  }

  let treeText = content;
  const match = content.match(/## Estructura de Directorios[\s\S]*?```[\w]*\n([\s\S]*?)```/);
  if (match) {
    treeText = match[1].trim();
  }

  const lines = treeText
    .split("\n")
    .map((l) => l.trimEnd())
    .filter((l) => l.trim().length > 0);

  if (!content || lines.length === 0) {
    return (
      <div className="h-full flex flex-col items-center justify-center p-6 text-center bg-card text-card-foreground">
        <FolderTree className="h-10 w-10 text-slate-300 dark:text-slate-600 mb-3" />
        <h3 className="text-base font-semibold text-slate-700 dark:text-slate-200">
          Sin estructura de directorios
        </h3>
        <p className="text-xs text-slate-500 dark:text-slate-400 max-w-sm mt-1">
          Genera el diseño del módulo para visualizar la jerarquía y responsabilidad de archivos del
          proyecto.
        </p>
      </div>
    );
  }

  return (
    <div className="p-6 h-full overflow-y-auto bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 font-mono text-xs rounded-b-2xl shadow-inner kosmo-scroll border-t border-slate-200 dark:border-slate-800">
      <div className="flex items-center gap-2 mb-4 text-indigo-600 dark:text-emerald-400 font-semibold text-sm border-b border-slate-200 dark:border-slate-800 pb-3">
        <FolderTree className="h-4 w-4" />
        <span>Estructura Visual de Directorios del Módulo</span>
      </div>
      <div className="space-y-1">
        {lines.map((line, idx) => {
          const parts = line.split("#");
          const pathPart = parts[0];
          const commentPart = parts[1];

          return (
            <div
              key={idx}
              className="flex items-center justify-between hover:bg-slate-200/70 dark:hover:bg-slate-800/70 px-2 py-1 rounded transition-colors group"
            >
              <span className="whitespace-pre text-slate-800 dark:text-slate-200">{pathPart}</span>
              {commentPart && (
                <span className="text-[11px] text-slate-500 dark:text-slate-400 font-sans italic pl-4 text-right">
                  # {commentPart.trim()}
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
