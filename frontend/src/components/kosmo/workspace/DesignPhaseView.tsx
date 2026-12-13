import { useState, useEffect, useMemo, useCallback } from "react";
import { useTranslation } from "react-i18next";
import {
  Layers,
  FileText,
  Compass,
  FolderTree,
  Loader2,
  Sparkles,
  Folder,
  FolderOpen,
  ChevronRight,
  ChevronDown,
  Search,
  FileCode2,
  CheckCircle2,
  PlusCircle,
  Edit3,
  Code2,
  Maximize2,
  Minimize2,
  Eye,
  ListTree,
  Terminal,
  File,
  Route,
} from "lucide-react";
import { ApollonDesignEditor } from "./ApollonDesignEditor";
import { PhaseEditor } from "./PhaseEditor";
import { DocOutline } from "./DocOutline";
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
  readOnly = false,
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
  readOnly?: boolean;
}) {
  const { t } = useTranslation();
  const [activeTab, setActiveTab] = useState<"structure" | "uml">("uml");
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const [designFilesContent, setDesignFilesContent] = useState<string>("");
  const [loadingDoc, setLoadingDoc] = useState<boolean>(false);

  const filesKey = `kosmo.phase.${projectId}.${specId ? `${specId}_design_files` : "design_files"}`;

  useEffect(() => {
    const cached = localStorage.getItem(filesKey);
    if (cached) {
      setDesignFilesContent(cached);
    }

    if (!token || !projectId) return;
    setLoadingDoc(!cached);
    const specQuery = specId ? `?spec_id=${specId}` : "";

    apiClient
      .get<{ content: string | null }>(
        `/projects/${projectId}/documents/design_files${specQuery}`,
        token,
      )
      .then((filesRes) => {
        if (filesRes?.content) setDesignFilesContent(filesRes.content);
      })
      .catch(() => {})
      .finally(() => setLoadingDoc(false));

    const handleLocal = (e: Event) => {
      const custom = e as CustomEvent<{ key: string; value: string }>;
      if (custom.detail?.key === filesKey && custom.detail?.value) {
        setDesignFilesContent(custom.detail.value);
      }
    };
    window.addEventListener("kosmo:local", handleLocal);
    return () => window.removeEventListener("kosmo:local", handleLocal);
  }, [token, projectId, specId, isGenerated, filesKey]);

  return (
    <div className="flex flex-col h-full min-h-0 w-full overflow-hidden bg-card text-card-foreground">
      {/* Header Tabs with full Light & Dark Mode support */}
      <div className="flex items-center justify-between px-3 py-2 bg-slate-100/90 dark:bg-slate-900/90 border-b border-slate-200 dark:border-slate-800 shrink-0 rounded-t-2xl">
        <div className="flex items-center gap-1.5 overflow-x-auto kosmo-scroll">
          <button
            onClick={() => setActiveTab("uml")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "uml"
                ? "bg-white dark:bg-slate-800 text-emerald-700 dark:text-emerald-300 shadow-xs border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800/60"
            }`}
          >
            <Layers className="h-3.5 w-3.5 text-emerald-500 dark:text-emerald-400" />
            <span>{t("design.classDiagram", "Diagrama de Clases")}</span>
          </button>

          <button
            onClick={() => setActiveTab("structure")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "structure"
                ? "bg-white dark:bg-slate-800 text-amber-700 dark:text-amber-300 shadow-xs border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800/60"
            }`}
          >
            <FolderTree className="h-3.5 w-3.5 text-amber-500 dark:text-amber-400" />
            <span>{t("design.directoryTree", "Árbol de Directorios")}</span>
          </button>
        </div>

        {onRegenerate && isGenerated && (
          <button
            onClick={onRegenerate}
            disabled={readOnly}
            title={
              readOnly
                ? t("chat.readOnlyDuringCodeGen")
                : t("design.regenerateTooltip", "Regenerate design diagram with AI")
            }
            className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50/90 dark:bg-indigo-950/80 text-indigo-700 dark:text-indigo-300 shadow-2xs hover:bg-indigo-100 dark:hover:bg-indigo-900 transition-all cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
            <span>{t("design.regenerateDesign", "Regenerate Design")}</span>
          </button>
        )}
      </div>

      {/* Main Tab Content */}
      <div className="flex-1 min-h-0 min-w-0 relative">
        {activeTab === "structure" && (
          <DirectoryTreeTab content={designFilesContent} loading={loadingDoc} />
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
            isGenerated={isGenerated}
            readOnly={readOnly}
          />
        )}
      </div>
    </div>
  );
}

export interface FileTreeNode {
  id: string;
  name: string;
  isFolder: boolean;
  comment?: string;
  status?: "existing" | "new" | "modified";
  children: FileTreeNode[];
  path: string;
  extension?: string;
}

export function parseDirectoryTree(treeText: string): {
  nodes: FileTreeNode[];
  stats: { totalFiles: number; totalFolders: number; existingCount: number; newCount: number };
} {
  const lines = treeText
    .split("\n")
    .map((l) => l.trimEnd())
    .filter((l) => l.trim().length > 0);

  const rootNodes: FileTreeNode[] = [];
  const stack: { node: FileTreeNode; depth: number }[] = [];

  let totalFiles = 0;
  let totalFolders = 0;
  let existingCount = 0;
  let newCount = 0;

  lines.forEach((rawLine, idx) => {
    const parts = rawLine.split("#");
    const structurePart = parts[0];
    const commentPart = parts[1]?.trim() || "";

    let status: "existing" | "new" | "modified" | undefined = undefined;
    let cleanComment = commentPart;

    if (
      /\[(existente|pre-existente|original)\]/i.test(commentPart) ||
      /\[existente\]/i.test(structurePart)
    ) {
      status = "existing";
      existingCount++;
      cleanComment = cleanComment.replace(/\[.*?\]/g, "").trim();
    } else if (
      /\[(nuevo|modificado|adicionado|creado)\]/i.test(commentPart) ||
      /\[nuevo\]/i.test(structurePart)
    ) {
      status = /modificado/i.test(commentPart) ? "modified" : "new";
      newCount++;
      cleanComment = cleanComment.replace(/\[.*?\]/g, "").trim();
    }

    let depth = 0;
    let cleanName = structurePart;

    const matchBranch = structurePart.match(/^(?:[│\s]{4}|[│\s]{3}\s|[\s]{2,4})*(?:├──|└──)?\s*/);
    if (matchBranch) {
      const prefix = matchBranch[0];
      cleanName = structurePart.slice(prefix.length).trim();
      const indentMatches = prefix.match(/(?:│\s\s\s|\s\s\s\s|├──\s|└──\s|│\s| {2})/g);
      depth = indentMatches ? indentMatches.length : Math.floor(prefix.length / 4);
    }

    cleanName = cleanName.replace(/^[├└──│\s-]+/, "").trim();
    // Status markers describe the node; they are not part of its filesystem
    // name. Keeping "[Nuevo]" here turns `database.py [Nuevo]` into an
    // unknown extension and prevents the intended Python icon from rendering.
    cleanName = cleanName
      .replace(
        /\s*\[(?:existente|pre-existente|original|nuevo|modificado|adicionado|creado)\]/gi,
        "",
      )
      .trim();
    if (!cleanName) return;

    const isFolder = cleanName.endsWith("/") || !cleanName.includes(".");
    cleanName = cleanName.replace(/\/$/, "");

    if (isFolder) {
      totalFolders++;
    } else {
      totalFiles++;
    }

    const ext =
      !isFolder && cleanName.includes(".") ? cleanName.split(".").pop()?.toLowerCase() : undefined;

    const node: FileTreeNode = {
      id: `node-${idx}-${cleanName}`,
      name: cleanName,
      isFolder,
      comment: cleanComment,
      status,
      children: [],
      path: cleanName,
      extension: ext,
    };

    while (stack.length > 0 && stack[stack.length - 1].depth >= depth) {
      stack.pop();
    }

    if (stack.length === 0) {
      node.path = cleanName;
      rootNodes.push(node);
    } else {
      const parent = stack[stack.length - 1].node;
      parent.isFolder = true;
      node.path = `${parent.path}/${cleanName}`;
      parent.children.push(node);
    }

    stack.push({ node, depth });
  });

  return {
    nodes: rootNodes,
    stats: { totalFiles, totalFolders, existingCount, newCount },
  };
}

export function DirectoryTreeTab({ content, loading }: { content: string; loading?: boolean }) {
  const { t } = useTranslation();
  const [searchQuery, setSearchQuery] = useState("");
  const [expandedPaths, setExpandedPaths] = useState<Set<string>>(new Set());
  const [selectedNode, setSelectedNode] = useState<FileTreeNode | null>(null);
  const [rawView, setRawView] = useState(false);

  // Only feed the directory tree to the tree parser. Older designs also put a
  // Markdown file-plan table in this document; parsing that table as a tree
  // produced fake folders named "Ruta | Acción | ...". Prefer a fenced block
  // that actually contains tree branches, independently of the heading text.
  const fencedBlocks = [...content.matchAll(/```[^\n]*\n([\s\S]*?)```/g)].map((match) =>
    match[1].trim(),
  );
  const treeText =
    fencedBlocks.find((block) => /(?:├──|└──|│\s{2,}|^\s{2,}\S)/m.test(block)) ||
    content.match(/##\s*(?:Estructura|Árbol|Arbol)[^\n]*\n([\s\S]*)/i)?.[1]?.trim() ||
    content;

  const { nodes, stats } = useMemo(() => parseDirectoryTree(treeText), [treeText]);

  // Expand all folders by default on load
  useEffect(() => {
    const allPaths = new Set<string>();
    const collectPaths = (n: FileTreeNode) => {
      if (n.isFolder) {
        allPaths.add(n.path);
        n.children.forEach(collectPaths);
      }
    };
    nodes.forEach(collectPaths);
    setExpandedPaths(allPaths);
  }, [nodes]);

  const toggleExpand = useCallback((path: string) => {
    setExpandedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(path)) {
        next.delete(path);
      } else {
        next.add(path);
      }
      return next;
    });
  }, []);

  const expandAll = useCallback(() => {
    const allPaths = new Set<string>();
    const collectPaths = (n: FileTreeNode) => {
      if (n.isFolder) {
        allPaths.add(n.path);
        n.children.forEach(collectPaths);
      }
    };
    nodes.forEach(collectPaths);
    setExpandedPaths(allPaths);
  }, [nodes]);

  const collapseAll = useCallback(() => {
    setExpandedPaths(new Set());
  }, []);

  if (loading) {
    return (
      <div className="h-full grid place-items-center bg-card text-card-foreground">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="h-7 w-7 text-indigo-500 animate-spin" />
          <span className="text-sm font-medium text-slate-600 dark:text-slate-400">
            {t("common.loading", "Cargando...")}
          </span>
        </div>
      </div>
    );
  }

  if (!content || nodes.length === 0) {
    return (
      <div className="h-full flex flex-col items-center justify-center p-6 text-center bg-card text-card-foreground">
        <FolderTree className="h-10 w-10 text-slate-300 dark:text-slate-600 mb-3" />
        <h3 className="text-base font-semibold text-slate-700 dark:text-slate-200">
          {t("design.emptyTree", "Sin estructura de directorios")}
        </h3>
        <p className="text-xs text-slate-500 dark:text-slate-400 max-w-sm mt-1">
          {t(
            "design.emptyTreeDesc",
            "Genera el diseño del módulo para visualizar la jerarquía y responsabilidad de archivos del proyecto.",
          )}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full overflow-hidden bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 rounded-b-2xl border-t border-slate-200 dark:border-slate-800">
      {/* Header Toolbar & Controls */}
      <div className="px-5 py-3 border-b border-slate-200 dark:border-slate-800 bg-white/80 dark:bg-slate-900/80 backdrop-blur shrink-0 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="p-1.5 rounded-lg bg-indigo-50 dark:bg-indigo-950/80 text-indigo-600 dark:text-indigo-400 border border-indigo-200 dark:border-indigo-800">
            <FolderTree className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-xs font-bold text-slate-800 dark:text-slate-100">
              {t("design.directoryTree", "Estructura de Directorios")}
            </h3>
            <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
              <span>
                {stats.totalFolders} {t("design.folders", "carpetas")}
              </span>
              <span>·</span>
              <span>
                {stats.totalFiles} {t("design.files", "archivos")}
              </span>
              {stats.existingCount > 0 && (
                <>
                  <span>·</span>
                  <span className="text-slate-600 dark:text-slate-300 font-medium">
                    {stats.existingCount} {t("design.existing", "existentes")}
                  </span>
                </>
              )}
              {stats.newCount > 0 && (
                <>
                  <span>·</span>
                  <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                    {stats.newCount} {t("design.newFiles", "nuevos")}
                  </span>
                </>
              )}
            </div>
          </div>
        </div>

        {/* Filter Input & Controls */}
        <div className="flex items-center gap-2">
          {!rawView && (
            <div className="relative">
              <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={t("design.searchPlaceholder", "Buscar archivo...")}
                className="pl-8 pr-3 py-1 text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-100/60 dark:bg-slate-800/60 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-indigo-500 w-44 md:w-56"
              />
            </div>
          )}

          {!rawView && (
            <div className="flex items-center gap-1 bg-slate-100 dark:bg-slate-800 p-0.5 rounded-lg border border-slate-200 dark:border-slate-700">
              <button
                onClick={expandAll}
                className="px-2 py-1 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:text-indigo-600 dark:hover:text-indigo-400 rounded transition-colors"
                title={t("design.expandAll", "Expandir todo")}
              >
                {t("design.expandAll", "Expandir Todo")}
              </button>
              <button
                onClick={collapseAll}
                className="px-2 py-1 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:text-indigo-600 dark:hover:text-indigo-400 rounded transition-colors"
                title={t("design.collapseAll", "Colapsar todo")}
              >
                {t("design.collapseAll", "Colapsar")}
              </button>
            </div>
          )}

          <button
            onClick={() => setRawView(!rawView)}
            className={`flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium rounded-lg border transition-all ${
              rawView
                ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800"
                : "bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-100"
            }`}
            title={
              rawView
                ? t("design.interactiveTree", "Árbol Interactivo")
                : t("design.rawAscii", "Raw ASCII")
            }
          >
            {rawView ? <ListTree className="h-3.5 w-3.5" /> : <Terminal className="h-3.5 w-3.5" />}
            <span>
              {rawView
                ? t("design.interactiveTree", "Árbol Interactivo")
                : t("design.rawAscii", "Raw ASCII")}
            </span>
          </button>
        </div>
      </div>

      {/* Main Tree Container */}
      <div className="flex-1 min-h-0 flex flex-col md:flex-row overflow-hidden">
        {rawView ? (
          <div className="flex-1 overflow-y-auto p-5 font-mono text-xs space-y-1 kosmo-scroll bg-slate-900 text-slate-100">
            {treeText.split("\n").map((line, idx) => (
              <div key={idx} className="hover:bg-slate-800 px-2 py-0.5 rounded whitespace-pre">
                {line}
              </div>
            ))}
          </div>
        ) : (
          <div className="flex-1 overflow-y-auto p-4 kosmo-scroll space-y-1">
            {nodes.map((node) => (
              <TreeNodeRow
                key={node.id}
                node={node}
                depth={0}
                expandedPaths={expandedPaths}
                toggleExpand={toggleExpand}
                selectedId={selectedNode?.id || null}
                onSelect={setSelectedNode}
                searchQuery={searchQuery}
              />
            ))}
          </div>
        )}

        {/* Selected Item Detail Inspector */}
        {!rawView && selectedNode && (
          <div className="w-full md:w-80 border-t md:border-t-0 md:border-l border-slate-200 dark:border-slate-800 bg-white/70 dark:bg-slate-900/70 p-4 flex flex-col justify-between shrink-0 space-y-4">
            <div>
              <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-2 mb-3">
                <div className="flex items-center gap-2">
                  {selectedNode.isFolder ? (
                    <Folder className="h-4 w-4 text-amber-500" />
                  ) : (
                    <FileCode2 className="h-4 w-4 text-indigo-500" />
                  )}
                  <span className="text-xs font-bold text-slate-800 dark:text-slate-100 truncate">
                    {selectedNode.name}
                  </span>
                </div>
                {selectedNode.status === "existing" && (
                  <span className="px-2 py-0.5 text-[10px] font-medium rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
                    {t("design.existing")}
                  </span>
                )}
                {selectedNode.status === "new" && (
                  <span className="px-2 py-0.5 text-[10px] font-semibold rounded-full bg-emerald-50 dark:bg-emerald-950 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                    {t("design.new")}
                  </span>
                )}
                {selectedNode.status === "modified" && (
                  <span className="px-2 py-0.5 text-[10px] font-semibold rounded-full bg-amber-50 dark:bg-amber-950 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
                    {t("design.modified")}
                  </span>
                )}
              </div>

              <div className="space-y-2 text-xs">
                <div>
                  <span className="text-[10px] uppercase font-bold text-slate-400 block">
                    {t("design.colRelativePath")}
                  </span>
                  <code className="text-[11px] font-mono text-indigo-600 dark:text-indigo-400 break-all bg-slate-100 dark:bg-slate-800/80 px-2 py-1 rounded block mt-0.5">
                    {selectedNode.path}
                  </code>
                </div>

                <div>
                  <span className="text-[10px] uppercase font-bold text-slate-400 block mt-3">
                    {t("design.colType")}
                  </span>
                  <span className="text-slate-700 dark:text-slate-300 font-medium">
                    {selectedNode.isFolder
                      ? t("design.typeFolder")
                      : `${t("design.typeFile")} (${selectedNode.extension?.toUpperCase() || t("design.unknownExtension")})`}
                  </span>
                </div>

                {selectedNode.comment && (
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400 block mt-3">
                      {t("design.colResponsibility")}
                    </span>
                    <p className="text-slate-600 dark:text-slate-300 text-xs leading-relaxed italic bg-slate-50 dark:bg-slate-950 p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 mt-1">
                      "{selectedNode.comment}"
                    </p>
                  </div>
                )}
              </div>
            </div>

            <div className="text-[10px] text-slate-400 border-t border-slate-200 dark:border-slate-800 pt-2 text-right">
              {t("design.visualizerTitle")}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function TreeNodeRow({
  node,
  depth,
  expandedPaths,
  toggleExpand,
  selectedId,
  onSelect,
  searchQuery,
}: {
  node: FileTreeNode;
  depth: number;
  expandedPaths: Set<string>;
  toggleExpand: (path: string) => void;
  selectedId: string | null;
  onSelect: (node: FileTreeNode) => void;
  searchQuery: string;
}) {
  const isExpanded = expandedPaths.has(node.path);
  const isSelected = selectedId === node.id;

  const hasMatchingChild = useMemo(() => {
    if (!searchQuery) return true;
    const matches = (n: FileTreeNode): boolean => {
      if (
        n.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
        n.comment?.toLowerCase().includes(searchQuery.toLowerCase())
      ) {
        return true;
      }
      return n.children.some(matches);
    };
    return matches(node);
  }, [node, searchQuery]);

  if (searchQuery && !hasMatchingChild) {
    return null;
  }

  const getFileIcon = (ext?: string) => {
    switch (ext) {
      case "tsx":
      case "jsx":
        return <FileCode2 className="h-4 w-4 text-cyan-500 shrink-0" />;
      case "ts":
      case "js":
        return <FileCode2 className="h-4 w-4 text-blue-500 shrink-0" />;
      case "py":
        return <Code2 className="h-4 w-4 text-emerald-500 shrink-0" />;
      case "css":
      case "scss":
        return <FileText className="h-4 w-4 text-pink-500 shrink-0" />;
      case "json":
      case "yaml":
      case "yml":
        return <FileText className="h-4 w-4 text-amber-500 shrink-0" />;
      case "md":
        return <FileText className="h-4 w-4 text-indigo-400 shrink-0" />;
      default:
        return <FileText className="h-4 w-4 text-slate-400 shrink-0" />;
    }
  };

  return (
    <div className="select-none">
      <div
        onClick={() => {
          onSelect(node);
          if (node.isFolder) toggleExpand(node.path);
        }}
        style={{ paddingLeft: `${depth * 18 + 8}px` }}
        className={`group flex items-center justify-between py-1.5 pr-3 rounded-lg text-xs font-sans transition-all cursor-pointer ${
          isSelected
            ? "bg-indigo-100/80 dark:bg-indigo-950/80 text-indigo-900 dark:text-indigo-200 font-medium border border-indigo-200 dark:border-indigo-800"
            : "hover:bg-slate-200/60 dark:hover:bg-slate-800/60 text-slate-700 dark:text-slate-200"
        }`}
      >
        <div className="flex items-center gap-2 min-w-0 flex-1">
          {node.isFolder ? (
            <button
              onClick={(e) => {
                e.stopPropagation();
                toggleExpand(node.path);
              }}
              className="p-0.5 hover:bg-slate-300/60 dark:hover:bg-slate-700/60 rounded text-slate-500 shrink-0 transition-transform"
            >
              {isExpanded ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
            </button>
          ) : (
            <span className="w-4 shrink-0" />
          )}

          {node.isFolder ? (
            isExpanded ? (
              <FolderOpen className="h-4 w-4 text-amber-500 shrink-0" />
            ) : (
              <Folder className="h-4 w-4 text-amber-500 shrink-0" />
            )
          ) : (
            getFileIcon(node.extension)
          )}

          <span
            className={`truncate ${node.isFolder ? "font-semibold text-slate-800 dark:text-slate-100" : ""}`}
          >
            {node.name}
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0 ml-2">
          {node.status === "existing" && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-medium rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
              <CheckCircle2 className="h-2.5 w-2.5 text-slate-400" />
              Existente
            </span>
          )}
          {node.status === "new" && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-semibold rounded-full bg-emerald-50 dark:bg-emerald-950/80 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
              <PlusCircle className="h-2.5 w-2.5 text-emerald-500" />
              Nuevo
            </span>
          )}
          {node.status === "modified" && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 text-[10px] font-semibold rounded-full bg-amber-50 dark:bg-amber-950/80 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
              <Edit3 className="h-2.5 w-2.5 text-amber-500" />
              Modificado
            </span>
          )}
          {node.comment && (
            <span className="hidden md:inline text-[11px] text-slate-400 italic max-w-[240px] truncate">
              # {node.comment}
            </span>
          )}
        </div>
      </div>

      {node.isFolder && (isExpanded || searchQuery) && node.children.length > 0 && (
        <div className="border-l border-slate-200/80 dark:border-slate-800/80 ml-4 my-0.5">
          {node.children.map((child) => (
            <TreeNodeRow
              key={child.id}
              node={child}
              depth={depth + 1}
              expandedPaths={expandedPaths}
              toggleExpand={toggleExpand}
              selectedId={selectedId}
              onSelect={onSelect}
              searchQuery={searchQuery}
            />
          ))}
        </div>
      )}
    </div>
  );
}
