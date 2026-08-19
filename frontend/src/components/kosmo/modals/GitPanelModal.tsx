import { useState, useEffect, useCallback } from "react";
import {
  GitBranch,
  GitCommit,
  Github,
  X,
  ArrowUpFromLine,
  ArrowDownToLine,
  Plus,
  Loader2,
  Link as LinkIcon,
  FileText,
  History,
  Settings2,
  ExternalLink,
  RefreshCw,
  Square,
  CheckSquare,
  Clock,
  CheckCircle2,
  AlertCircle,
  Rocket,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useLocal } from "@/hooks/use-local";
import { apiClient } from "@/lib/api/client";
import { mdToHtml } from "@/lib/markdown";

/* ─── Types ─── */
type ViewState =
  | "loading"
  | "connect_github"
  | "select_action"
  | "create_repo"
  | "link_existing"
  | "dashboard";
type TabKey = "changes" | "history" | "config";

type GitRepoInfo = {
  id: number;
  name: string;
  full_name: string;
  private: boolean;
  html_url: string;
  updated_at?: string;
};

type CommitInfo = {
  sha: string;
  message: string;
  author: string;
  date: string;
  avatar_url?: string | null;
  html_url: string;
};

type FileEntry = {
  path: string;
  content: string;
  isNew: boolean;
};

type LogEntry = {
  text: string;
  kind: "info" | "success" | "error" | "progress";
};

/* ─── Shared classes ─── */
const inputCls =
  "w-full rounded-md border border-border bg-card px-3 py-2 text-sm placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 focus:border-indigo-500";
const primaryBtn =
  "inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";
const secondaryBtn =
  "inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40 transition-colors";
const dangerBtn =
  "inline-flex items-center gap-1.5 rounded-md border border-red-200 bg-red-50 px-3.5 py-2 text-sm font-medium text-red-700 hover:bg-red-100 disabled:opacity-40 transition-colors";

/* ─── Helper ─── */
function timeAgo(dateStr: string): string {
  try {
    const d = new Date(dateStr);
    const diff = Math.floor((Date.now() - d.getTime()) / 1000);
    if (diff < 60) return "justo ahora";
    if (diff < 3600) return `hace ${Math.floor(diff / 60)}m`;
    if (diff < 86400) return `hace ${Math.floor(diff / 3600)}h`;
    return `hace ${Math.floor(diff / 86400)}d`;
  } catch {
    return "—";
  }
}

function hashString(str: string): string {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = (hash << 5) - hash + str.charCodeAt(i);
    hash |= 0;
  }
  return hash.toString(36);
}

/** Convert stored HTML → plain Markdown using the browser's DOMParser */
function htmlStoredToMd(raw: string): string {
  if (!raw) return "";
  try {
    const doc = new DOMParser().parseFromString(raw, "text/html");
    // Re-use the same logic as htmlToMd from @/lib/markdown but inline here
    // to avoid importing a module that uses HTMLElement (safe in browser)
    const inline = (el: Node): string => {
      let s = "";
      el.childNodes.forEach((n) => {
        if (n.nodeType === 3) {
          s += (n as Text).data;
          return;
        }
        if (n.nodeType !== 1) return;
        const e = n as HTMLElement;
        const t = e.tagName.toLowerCase();
        if (t === "strong" || t === "b") s += `**${inline(e)}**`;
        else if (t === "em" || t === "i") s += `*${inline(e)}*`;
        else if (t === "code") s += `\`${e.textContent ?? ""}\``;
        else if (t === "br") s += "\n";
        else s += inline(e);
      });
      return s;
    };
    const out: string[] = [];
    const walk = (nodes: NodeListOf<ChildNode> | ChildNode[]) => {
      nodes.forEach((n) => {
        if (n.nodeType === 3) {
          const t = (n as Text).data;
          if (t.trim()) {
            out.push(t.trim());
            out.push("");
          }
          return;
        }
        if (n.nodeType !== 1) return;
        const el = n as HTMLElement;
        const tag = el.tagName.toLowerCase();
        if (/^h[1-6]$/.test(tag)) {
          out.push("#".repeat(+tag[1]) + " " + inline(el));
          out.push("");
        } else if (tag === "p") {
          out.push(inline(el));
          out.push("");
        } else if (tag === "ul") {
          Array.from(el.children)
            .filter((c) => c.tagName === "LI")
            .forEach((li) => out.push("- " + inline(li as HTMLElement)));
          out.push("");
        } else if (tag === "ol") {
          let i = 1;
          Array.from(el.children)
            .filter((c) => c.tagName === "LI")
            .forEach((li) => out.push(`${i++}. ` + inline(li as HTMLElement)));
          out.push("");
        } else if (tag === "blockquote") {
          out.push("> " + inline(el));
          out.push("");
        } else if (tag === "pre") {
          out.push("```");
          out.push(el.textContent ?? "");
          out.push("```");
          out.push("");
        } else if (["div", "section", "article", "body"].includes(tag)) {
          walk(el.childNodes);
        } else {
          const t = inline(el);
          if (t.trim()) {
            out.push(t);
            out.push("");
          }
        }
      });
    };
    walk(doc.body.childNodes);
    return (
      out
        .join("\n")
        .replace(/\n{3,}/g, "\n\n")
        .trim() + "\n"
    );
  } catch {
    // If DOMParser not available or fails, strip tags naively
    return raw
      .replace(/<[^>]*>/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }
}

/* ─── Scan localStorage for generated docs ─── */
function buildFileList(projectId: string, syncedFiles: Record<string, string>): FileEntry[] {
  if (typeof window === "undefined") return [];
  const found: FileEntry[] = [];

  // Brief → kosmo.phase.{projectId}.brief
  const brief = localStorage.getItem(`kosmo.phase.${projectId}.brief`);
  if (brief && brief.trim()) {
    found.push({
      path: "SDD/brief.md",
      content: htmlStoredToMd(brief),
      isNew: !syncedFiles["SDD/brief.md"],
    });
  }

  // Roadmap → kosmo.phase.{projectId}.roadmap
  const roadmap = localStorage.getItem(`kosmo.phase.${projectId}.roadmap`);
  if (roadmap && roadmap.trim()) {
    found.push({
      path: "SDD/roadmap.md",
      content: htmlStoredToMd(roadmap),
      isNew: !syncedFiles["SDD/roadmap.md"],
    });
  }

  // Specs list (try both namespaces the app uses)
  const specsRaw =
    localStorage.getItem(`kosmo.mock.specs.${projectId}`) ??
    localStorage.getItem(`kosmo.project.${projectId}.specs`);

  if (specsRaw) {
    try {
      const specs = JSON.parse(specsRaw);
      for (const spec of specs) {
        const specSlug = spec.name.toLowerCase().replace(/[^a-z0-9]/g, "-");
        const specDir = `SDD/specs/${specSlug}`;
        // A spec is exportable only when its four design artifacts travel
        // together: routes/components, API contract, project structure and UML.
        for (const doc of [
          "overview",
          "requirements",
          "design_routes",
          "design_api",
          "design_files",
          "design",
          "tasks",
        ]) {
          let val = null;
          let docPath = "";
          let finalContent = "";

          if (doc === "design") {
            val = localStorage.getItem(`kosmo.apollon.${projectId}.${spec.id}_design`);
            if (val && val.trim()) {
              docPath = `${specDir}/design.json`;
              finalContent = val;
            }
          } else {
            val = localStorage.getItem(`kosmo.phase.${projectId}.${spec.id}.${doc}`);
            if (val && val.trim()) {
              docPath = `${specDir}/${doc}.md`;
              finalContent = htmlStoredToMd(val);
            }
          }

          if (val && val.trim()) {
            found.push({
              path: docPath,
              content: finalContent,
              isNew: !syncedFiles[docPath],
            });
          }
        }
      }
    } catch {}
  }

  // Always include src/README placeholder
  found.push({
    path: "src/README.md",
    content: "# Código fuente\nEsta carpeta contendrá el código generado.",
    isNew: !syncedFiles["src/README.md"],
  });
  return found;
}

/* ─── Main Component ─── */
export function GitPanelModal({
  projectId,
  projectName,
  onClose,
  onOpenSettings,
}: {
  projectId: string;
  projectName: string;
  onClose: () => void;
  onOpenSettings?: () => void;
}) {
  const { session } = useAuth();
  const [view, setView] = useState<ViewState>("loading");
  const [githubUsername, setGithubUsername] = useState("");

  const [linkedRepo, setLinkedRepo] = useLocal<GitRepoInfo | null>(
    `kosmo.project.${projectId}.git.repo`,
    null,
  );
  const [branch, setBranch] = useLocal<string>(`kosmo.project.${projectId}.git.branch`, "main");
  const [syncedFiles, setSyncedFiles] = useLocal<Record<string, string>>(
    `kosmo.project.${projectId}.git.synced`,
    {},
  );

  const [repos, setRepos] = useState<GitRepoInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [newRepoName, setNewRepoName] = useState(
    projectName.toLowerCase().replace(/[^a-z0-9-_]/g, "-"),
  );
  const [newRepoDesc, setNewRepoDesc] = useState("");
  const [newRepoPrivate, setNewRepoPrivate] = useState(true);

  const [activeTab, setActiveTab] = useState<TabKey>("changes");
  const [commitMessage, setCommitMessage] = useState("");
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [isPushing, setIsPushing] = useState(false);
  const [isPulling, setIsPulling] = useState(false);

  // Reactive file list — rebuilt from localStorage whenever something changes
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [selectedFiles, setSelectedFiles] = useState<Set<string>>(new Set());

  const [commits, setCommits] = useState<CommitInfo[]>([]);
  const [loadingCommits, setLoadingCommits] = useState(false);

  /* ─── Reactive file scanner ─── */
  const rescan = useCallback(() => {
    const allFound = buildFileList(projectId, syncedFiles);
    const changed = allFound.filter((f) => syncedFiles[f.path] !== hashString(f.content));
    setFiles(changed);
    // Keep existing selection but auto-select new entries
    setSelectedFiles((prev) => {
      const next = new Set(prev);
      changed.forEach((f) => {
        if (!next.has(f.path)) next.add(f.path);
      });
      return next;
    });
  }, [projectId, syncedFiles]);

  // Listen to storage events for real-time updates
  useEffect(() => {
    rescan();
    const onStorage = (e: StorageEvent | Event) => {
      const key = (e as StorageEvent).key ?? (e as CustomEvent<{ key: string }>).detail?.key;
      if (!key) {
        rescan();
        return;
      }
      if (
        key.startsWith(`kosmo.phase.${projectId}`) ||
        key.startsWith(`kosmo.mock.specs.${projectId}`) ||
        key.startsWith(`kosmo.project.${projectId}.specs`) ||
        key.startsWith(`kosmo.mock.generated.${projectId}`) ||
        key.startsWith(`kosmo.apollon.${projectId}`)
      ) {
        rescan();
      }
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener("kosmo:local", onStorage as EventListener);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("kosmo:local", onStorage as EventListener);
    };
  }, [projectId, rescan]);

  /* ─── Init GitHub status ─── */
  const checkGithubStatus = useCallback(async () => {
    if (!session) return;
    try {
      const res = await apiClient.get<{
        connected: boolean;
        username?: string;
        avatar_url?: string;
      }>("/github/status", session.access_token);
      if (res.connected) {
        setGithubUsername(res.username ?? "");
        setView(linkedRepo ? "dashboard" : "select_action");
      } else {
        setView("connect_github");
      }
    } catch (e: unknown) {
      setError((e as Error)?.message ?? "Error desconocido");
      setView("connect_github");
    }
  }, [session, linkedRepo]);

  useEffect(() => {
    checkGithubStatus();
  }, [checkGithubStatus]);

  /* ─── Fetch repos ─── */
  const fetchRepos = async () => {
    setLoading(true);
    try {
      const res = await apiClient.get<GitRepoInfo[]>("/github/repos", session?.access_token);
      setRepos(res);
    } catch {
      setError("Error cargando repositorios");
    } finally {
      setLoading(false);
    }
  };

  /* ─── Create repo ─── */
  const handleCreateRepo = async () => {
    if (!newRepoName) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.post<GitRepoInfo>(
        "/github/repos",
        {
          name: newRepoName,
          description: newRepoDesc,
          private: newRepoPrivate,
        },
        session?.access_token,
      );
      setLinkedRepo(res);
      setView("dashboard");
    } catch (e: unknown) {
      setError((e as Error)?.message || "Error creando repositorio");
    } finally {
      setLoading(false);
    }
  };

  /* ─── Push ─── */
  const doPush = async () => {
    if (!linkedRepo || !commitMessage.trim()) return;
    const pushFiles = files.filter((f) => selectedFiles.has(f.path));
    if (pushFiles.length === 0) return;
    setIsPushing(true);
    setLogs([{ text: `Preparando ${pushFiles.length} archivo(s)…`, kind: "info" }]);
    try {
      const res = await apiClient.post<{ commit_sha: string }>(
        "/github/push",
        {
          repo_name: linkedRepo.full_name,
          branch,
          message: commitMessage,
          files: pushFiles.map((f) => ({ path: f.path, content: f.content })),
        },
        session?.access_token,
      );
      setLogs((l) => [
        ...l,
        { text: `Subiendo a ${linkedRepo.full_name}…`, kind: "progress" as const },
        {
          text: `✓ Commit: ${res.commit_sha.substring(0, 7)} — "${commitMessage}"`,
          kind: "success" as const,
        },
      ]);
      setCommitMessage("");

      const newSynced = { ...syncedFiles };
      pushFiles.forEach((f) => {
        newSynced[f.path] = hashString(f.content);
      });
      setSyncedFiles(newSynced);
      localStorage.setItem(`kosmo.project.${projectId}.git.last_commit`, res.commit_sha);

      setTimeout(() => fetchCommits(), 1500);
    } catch (e: unknown) {
      setLogs((l) => [...l, { text: `✗ ${(e as Error)?.message}`, kind: "error" as const }]);
    } finally {
      setIsPushing(false);
    }
  };

  /* ─── Pull ─── */
  const doPull = async () => {
    if (!linkedRepo) return;
    setIsPulling(true);
    setLogs([{ text: `Comprobando actualizaciones en ${linkedRepo.full_name}…`, kind: "info" }]);
    try {
      // 1. Check if repo is already at the latest pulled/pushed commit
      const commitsRes = await apiClient
        .get<
          CommitInfo[]
        >(`/github/commits?repo_name=${encodeURIComponent(linkedRepo.full_name)}&branch=${encodeURIComponent(branch)}`, session?.access_token)
        .catch(() => []);

      const latestSha = commitsRes[0]?.sha;
      const lastPulledSha = localStorage.getItem(`kosmo.project.${projectId}.git.last_commit`);

      if (latestSha && latestSha === lastPulledSha) {
        setLogs((l) => [
          ...l,
          {
            text: `✓ El repositorio ya está al día. No hay cambios que descargar.`,
            kind: "success" as const,
          },
        ]);
        setIsPulling(false);
        return;
      }

      setLogs((l) => [...l, { text: `Descargando archivos…`, kind: "info" }]);
      const pulledFiles = await apiClient.post<{ path: string; content: string; sha: string }[]>(
        "/github/pull",
        {
          repo_name: linkedRepo.full_name,
          branch,
        },
        session?.access_token,
      );

      let saved = 0;
      const newSynced = { ...syncedFiles };

      const specsRaw =
        localStorage.getItem(`kosmo.mock.specs.${projectId}`) ??
        localStorage.getItem(`kosmo.project.${projectId}.specs`);
      const allSpecs = specsRaw ? JSON.parse(specsRaw) : [];

      for (const file of pulledFiles) {
        newSynced[file.path] = hashString(file.content);
        // Map GitHub path back to localStorage key. Markdown -> HTML
        if (file.path === "SDD/brief.md") {
          const htmlContent = mdToHtml(file.content);
          localStorage.setItem(`kosmo.phase.${projectId}.brief`, htmlContent);
          window.dispatchEvent(
            new CustomEvent("kosmo:local", {
              detail: { key: `kosmo.phase.${projectId}.brief`, value: htmlContent },
            }),
          );
          saved++;
        } else if (file.path === "SDD/roadmap.md") {
          const htmlContent = mdToHtml(file.content);
          localStorage.setItem(`kosmo.phase.${projectId}.roadmap`, htmlContent);
          window.dispatchEvent(
            new CustomEvent("kosmo:local", {
              detail: { key: `kosmo.phase.${projectId}.roadmap`, value: htmlContent },
            }),
          );
          saved++;
        } else if (file.path.startsWith("SDD/specs/")) {
          const match = file.path.match(/SDD\/specs\/([^/]+)\/(.+)$/);
          if (match) {
            const specSlug = match[1];
            const fileName = match[2];
            const spec = allSpecs.find(
              (s: { name: string; id: string }) =>
                s.name.toLowerCase().replace(/[^a-z0-9]/g, "-") === specSlug,
            );
            if (spec) {
              if (fileName === "design.json") {
                localStorage.setItem(`kosmo.apollon.${projectId}.${spec.id}_design`, file.content);
                window.dispatchEvent(
                  new CustomEvent("kosmo:local", {
                    detail: {
                      key: `kosmo.apollon.${projectId}.${spec.id}_design`,
                      value: file.content,
                    },
                  }),
                );
                saved++;
              } else if (fileName.endsWith(".md")) {
                const docType = fileName.replace(".md", "");
                const htmlContent = mdToHtml(file.content);
                localStorage.setItem(`kosmo.phase.${projectId}.${spec.id}.${docType}`, htmlContent);
                window.dispatchEvent(
                  new CustomEvent("kosmo:local", {
                    detail: {
                      key: `kosmo.phase.${projectId}.${spec.id}.${docType}`,
                      value: htmlContent,
                    },
                  }),
                );
                saved++;
              }
            }
          }
        }
      }
      setSyncedFiles(newSynced);
      if (latestSha) localStorage.setItem(`kosmo.project.${projectId}.git.last_commit`, latestSha);

      setLogs((l) => [
        ...l,
        {
          text: `✓ ${pulledFiles.length} archivo(s) descargados, ${saved} guardados en el workspace.`,
          kind: "success" as const,
        },
      ]);
      rescan();
    } catch (e: unknown) {
      setLogs((l) => [...l, { text: `✗ ${(e as Error)?.message}`, kind: "error" as const }]);
    } finally {
      setIsPulling(false);
    }
  };

  /* ─── Commits ─── */
  const fetchCommits = async () => {
    if (!linkedRepo) return;
    setLoadingCommits(true);
    try {
      const res = await apiClient.get<CommitInfo[]>(
        `/github/commits?repo_name=${encodeURIComponent(linkedRepo.full_name)}&branch=${encodeURIComponent(branch)}`,
        session?.access_token,
      );
      setCommits(res);
    } catch {
    } finally {
      setLoadingCommits(false);
    }
  };

  /* ─── File selection ─── */
  const toggleFile = (path: string) => {
    setSelectedFiles((prev) => {
      const n = new Set(prev);
      if (n.has(path)) {
        n.delete(path);
      } else {
        n.add(path);
      }
      return n;
    });
  };
  const toggleAll = () => {
    setSelectedFiles(
      selectedFiles.size === files.length ? new Set() : new Set(files.map((f) => f.path)),
    );
  };

  /* ─── Tab switch ─── */
  const switchTab = (tab: TabKey) => {
    setActiveTab(tab);
    if (tab === "history" && commits.length === 0) fetchCommits();
  };

  const TABS: { key: TabKey; icon: typeof FileText; label: string }[] = [
    { key: "changes", icon: FileText, label: "Cambios" },
    { key: "history", icon: History, label: "Historial" },
    { key: "config", icon: Settings2, label: "Repositorio" },
  ];

  const logColor = (k: LogEntry["kind"]) => {
    if (k === "success") return "text-emerald-400";
    if (k === "error") return "text-red-400";
    if (k === "progress") return "text-indigo-300";
    return "text-slate-400";
  };

  /* ─── RENDER ─── */
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm p-4">
      {/* Fixed-size container — never shifts with content */}
      <div className="w-full max-w-[640px] h-[640px] rounded-2xl bg-card shadow-2xl border border-border overflow-hidden flex flex-col">
        {/* ── Header ── */}
        <div className="flex items-center justify-between px-5 py-3 border-b border-border bg-card shrink-0">
          <div className="flex items-center gap-3">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-slate-900 text-white">
              <Github className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold leading-none">
                {linkedRepo ? linkedRepo.full_name : "GitHub Sync"}
              </div>
              {linkedRepo && (
                <div className="flex items-center gap-2 mt-1">
                  <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                    <GitBranch className="h-2.5 w-2.5" /> {branch}
                  </span>
                  <span className="inline-flex items-center gap-1 text-[10px] text-emerald-600">
                    <CheckCircle2 className="h-3 w-3" /> Vinculado
                  </span>
                  {githubUsername && (
                    <span className="text-[10px] text-slate-400">@{githubUsername}</span>
                  )}
                </div>
              )}
            </div>
          </div>
          <button
            onClick={onClose}
            className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground hover:bg-slate-100 hover:text-slate-800 transition-colors"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* ── Body — flex-1 so it fills the fixed height ── */}
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
          {/* Loading */}
          {view === "loading" && (
            <div className="flex flex-col items-center justify-center h-full text-slate-400">
              <Loader2 className="h-8 w-8 animate-spin mb-3" />
              <p className="text-sm">Conectando…</p>
            </div>
          )}

          {/* Connect GitHub */}
          {view === "connect_github" && (
            <div className="flex flex-col items-center justify-center h-full text-center px-8">
              <div className="h-16 w-16 bg-slate-100 rounded-full flex items-center justify-center mb-5">
                <Github className="h-8 w-8 text-slate-700" />
              </div>
              <h3 className="text-lg font-semibold mb-2">Conecta tu cuenta de GitHub</h3>
              {error ? (
                <div className="w-full max-w-sm mb-5 rounded-lg bg-red-50 border border-red-200 p-3 text-left">
                  <div className="flex items-center gap-1.5 text-red-700 text-xs font-medium mb-1">
                    <AlertCircle className="h-3.5 w-3.5" /> Error de conexión
                  </div>
                  <p className="text-xs text-red-600 font-mono break-all">{error}</p>
                  <button
                    onClick={() => {
                      setError(null);
                      checkGithubStatus();
                    }}
                    className="mt-2 text-xs text-red-700 underline"
                  >
                    Reintentar
                  </button>
                </div>
              ) : (
                <p className="text-sm text-muted-foreground mb-6 max-w-sm">
                  Configura tu Personal Access Token (PAT) en Ajustes para comenzar a sincronizar.
                </p>
              )}
              {!error && (
                <button
                  onClick={() => {
                    onClose();
                    onOpenSettings?.();
                  }}
                  className={primaryBtn}
                >
                  Ir a Configuración
                </button>
              )}
            </div>
          )}

          {/* Select Action */}
          {view === "select_action" && (
            <div className="flex flex-col items-center justify-center h-full text-center px-8">
              <div className="h-14 w-14 rounded-xl bg-indigo-50 border border-indigo-100 flex items-center justify-center mb-5">
                <LinkIcon className="h-7 w-7 text-indigo-500" />
              </div>
              <h3 className="text-lg font-semibold mb-1">Vincular un Repositorio</h3>
              <p className="text-sm text-muted-foreground mb-8 max-w-xs">
                Conecta este proyecto con un repositorio de GitHub para sincronizar tus
                especificaciones.
              </p>
              <div className="flex flex-col w-full max-w-xs gap-3">
                <button
                  onClick={() => {
                    fetchRepos();
                    setView("link_existing");
                  }}
                  className={secondaryBtn + " justify-center py-2.5"}
                >
                  <LinkIcon className="h-4 w-4" /> Vincular Existente
                </button>
                <button
                  onClick={() => setView("create_repo")}
                  className={primaryBtn + " justify-center py-2.5"}
                >
                  <Plus className="h-4 w-4" /> Crear Nuevo
                </button>
              </div>
            </div>
          )}

          {/* Create Repo */}
          {view === "create_repo" && (
            <div className="p-6 flex flex-col h-full overflow-y-auto">
              <h3 className="text-base font-semibold mb-1">Crear Repositorio</h3>
              <p className="text-sm text-muted-foreground mb-5">
                Crea un nuevo repositorio en GitHub para este proyecto.
              </p>
              <div className="space-y-4 flex-1">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1.5">
                    Nombre del Repositorio *
                  </label>
                  <input
                    type="text"
                    value={newRepoName}
                    onChange={(e) => setNewRepoName(e.target.value)}
                    className={inputCls}
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1.5">
                    Descripción
                  </label>
                  <textarea
                    value={newRepoDesc}
                    onChange={(e) => setNewRepoDesc(e.target.value)}
                    rows={2}
                    className={inputCls}
                  />
                </div>
                <label className="flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={newRepoPrivate}
                    onChange={(e) => setNewRepoPrivate(e.target.checked)}
                    className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                  />
                  <span className="text-sm text-slate-700">Repositorio Privado</span>
                </label>
                {error && (
                  <div className="text-xs text-red-600 bg-red-50 border border-red-200 p-2.5 rounded-md">
                    {error}
                  </div>
                )}
              </div>
              <div className="mt-6 flex justify-end gap-3 shrink-0">
                <button onClick={() => setView("select_action")} className={secondaryBtn}>
                  Cancelar
                </button>
                <button
                  onClick={handleCreateRepo}
                  disabled={loading || !newRepoName}
                  className={primaryBtn}
                >
                  {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Crear Repositorio"}
                </button>
              </div>
            </div>
          )}

          {/* Link Existing */}
          {view === "link_existing" && (
            <div className="p-6 flex flex-col h-full overflow-hidden">
              <h3 className="text-base font-semibold mb-1 shrink-0">Vincular Repositorio</h3>
              <p className="text-sm text-muted-foreground mb-4 shrink-0">
                Selecciona un repositorio existente.
              </p>
              {loading ? (
                <div className="flex-1 flex items-center justify-center">
                  <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
                </div>
              ) : (
                <div className="flex-1 overflow-y-auto border border-border rounded-lg bg-card divide-y divide-border min-h-0">
                  {repos.map((repo) => (
                    <button
                      key={repo.id}
                      onClick={() => {
                        setLinkedRepo(repo);
                        setView("dashboard");
                      }}
                      className="w-full p-3 hover:bg-slate-50 text-left flex items-center gap-3 transition-colors"
                    >
                      <div className="grid h-8 w-8 place-items-center rounded-md bg-slate-900 text-white shrink-0">
                        <Github className="h-3.5 w-3.5" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="text-sm font-medium truncate">{repo.full_name}</div>
                        <div className="text-[11px] text-slate-400">
                          {repo.updated_at ? timeAgo(repo.updated_at) : "—"}
                          {repo.private && <span className="ml-2">· privado</span>}
                        </div>
                      </div>
                    </button>
                  ))}
                  {repos.length === 0 && (
                    <div className="p-8 text-center text-sm text-muted-foreground">
                      No se encontraron repositorios.
                    </div>
                  )}
                </div>
              )}
              <div className="mt-4 flex justify-end shrink-0">
                <button onClick={() => setView("select_action")} className={secondaryBtn}>
                  Cancelar
                </button>
              </div>
            </div>
          )}

          {/* ── Dashboard ── */}
          {view === "dashboard" && linkedRepo && (
            <div className="flex flex-col h-full min-h-0">
              {/* Tabs bar */}
              <div className="flex items-center border-b border-border px-5 shrink-0 bg-card">
                {TABS.map((t) => (
                  <button
                    key={t.key}
                    onClick={() => switchTab(t.key)}
                    className={`flex items-center gap-1.5 px-3 py-2.5 text-xs font-medium border-b-2 transition-colors ${
                      activeTab === t.key
                        ? "border-indigo-600 text-indigo-700"
                        : "border-transparent text-slate-500 hover:text-slate-700"
                    }`}
                  >
                    <t.icon className="h-3.5 w-3.5" />
                    {t.label}
                    {t.key === "changes" && files.length > 0 && (
                      <span className="ml-1 bg-indigo-100 text-indigo-700 text-[10px] font-bold px-1.5 py-0.5 rounded-full">
                        {files.length}
                      </span>
                    )}
                  </button>
                ))}
                {/* Push/Pull/Deploy quick actions in tab bar */}
                <div className="ml-auto flex items-center gap-1.5 py-1.5">
                  {linkedRepo && (
                    <a
                      href={`https://render.com/deploy?repo=https://github.com/${linkedRepo.full_name}`}
                      target="_blank"
                      rel="noreferrer"
                      title="Desplegar en Render con 1-Click"
                      className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100 transition-colors"
                    >
                      <Rocket className="h-3 w-3 text-indigo-600" />
                      Render
                    </a>
                  )}
                  <button
                    onClick={doPull}
                    disabled={isPulling || isPushing}
                    title="Pull desde GitHub"
                    className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40 transition-colors"
                  >
                    {isPulling ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <ArrowDownToLine className="h-3 w-3" />
                    )}
                    Pull
                  </button>
                  <button
                    onClick={doPush}
                    disabled={
                      isPushing || isPulling || !commitMessage.trim() || selectedFiles.size === 0
                    }
                    title="Push a GitHub"
                    className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-700 disabled:opacity-40 transition-colors"
                  >
                    {isPushing ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <ArrowUpFromLine className="h-3 w-3" />
                    )}
                    Push
                  </button>
                </div>
              </div>

              {/* Tab content — fills remaining space */}
              <div className="flex-1 min-h-0 overflow-y-auto">
                {/* ── Tab: Changes ── */}
                {activeTab === "changes" && (
                  <div className="p-5 flex flex-col gap-4 h-full">
                    {/* File list */}
                    <div className="flex-1 min-h-0 flex flex-col">
                      <div className="flex items-center justify-between mb-2 shrink-0">
                        <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                          Archivos ({files.length})
                        </span>
                        <button
                          onClick={toggleAll}
                          className="text-[11px] text-indigo-600 hover:text-indigo-700 font-medium"
                        >
                          {selectedFiles.size === files.length ? "Ninguno" : "Todos"}
                        </button>
                      </div>
                      <div className="border border-border rounded-lg divide-y divide-border bg-card overflow-y-auto flex-1 min-h-0">
                        {files.map((f) => (
                          <button
                            key={f.path}
                            onClick={() => toggleFile(f.path)}
                            className={`w-full flex items-center gap-2.5 px-3 py-2 text-left transition-colors ${
                              selectedFiles.has(f.path) ? "bg-indigo-50/60" : "hover:bg-slate-50"
                            }`}
                          >
                            {selectedFiles.has(f.path) ? (
                              <CheckSquare className="h-4 w-4 text-indigo-600 shrink-0" />
                            ) : (
                              <Square className="h-4 w-4 text-slate-300 shrink-0" />
                            )}
                            <span className="font-mono text-xs text-slate-700 truncate flex-1">
                              {f.path}
                            </span>
                            {f.isNew ? (
                              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded shrink-0 bg-emerald-50 text-emerald-700">
                                N
                              </span>
                            ) : (
                              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded shrink-0 bg-amber-50 text-amber-700">
                                M
                              </span>
                            )}
                          </button>
                        ))}
                        {files.length === 0 && (
                          <div className="p-6 text-center text-xs text-muted-foreground">
                            No hay documentos generados aún. Genera contenido en el workspace para
                            verlo aquí.
                          </div>
                        )}
                      </div>
                    </div>

                    {/* Commit message */}
                    <div className="shrink-0">
                      <label className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1.5">
                        Mensaje del commit
                      </label>
                      <input
                        type="text"
                        value={commitMessage}
                        onChange={(e) => setCommitMessage(e.target.value)}
                        placeholder="chore: sync project specifications"
                        className={inputCls}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && commitMessage.trim()) doPush();
                        }}
                      />
                      <p className="mt-1 text-[11px] text-slate-400">
                        {selectedFiles.size} de {files.length} archivos · Presiona Enter o usa el
                        botón Push
                      </p>
                    </div>

                    {/* Terminal logs */}
                    {logs.length > 0 && (
                      <div className="rounded-lg overflow-hidden border border-slate-700 shrink-0">
                        <div className="flex items-center justify-between bg-slate-800 px-3 py-1.5">
                          <span className="text-[10px] font-mono text-slate-400 flex items-center gap-1.5">
                            <GitCommit className="h-3 w-3" /> output
                          </span>
                          <button
                            onClick={() => setLogs([])}
                            className="text-[10px] text-slate-500 hover:text-slate-300"
                          >
                            Limpiar
                          </button>
                        </div>
                        <div className="bg-slate-950 p-3 text-[11px] font-mono max-h-[80px] overflow-y-auto space-y-0.5">
                          {logs.map((l, i) => (
                            <div key={i} className={logColor(l.kind)}>
                              {l.text}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* ── Tab: History ── */}
                {activeTab === "history" && (
                  <div className="p-5 flex flex-col h-full">
                    <div className="flex items-center justify-between mb-3 shrink-0">
                      <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                        Commits recientes
                      </span>
                      <button
                        onClick={fetchCommits}
                        disabled={loadingCommits}
                        className="text-[11px] text-indigo-600 hover:text-indigo-700 font-medium flex items-center gap-1"
                      >
                        <RefreshCw className={`h-3 w-3 ${loadingCommits ? "animate-spin" : ""}`} />{" "}
                        Actualizar
                      </button>
                    </div>
                    {loadingCommits ? (
                      <div className="flex-1 flex items-center justify-center">
                        <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
                      </div>
                    ) : commits.length === 0 ? (
                      <div className="flex-1 flex flex-col items-center justify-center text-center">
                        <History className="h-12 w-12 text-slate-200 mb-3" />
                        <p className="text-sm font-medium text-slate-600">Sin historial</p>
                        <p className="text-xs text-slate-400 mt-1">
                          Haz tu primer push para ver los commits aquí.
                        </p>
                      </div>
                    ) : (
                      <div className="flex-1 min-h-0 overflow-y-auto border border-border rounded-lg divide-y divide-border bg-card">
                        {commits.map((c, i) => (
                          <div
                            key={c.sha}
                            className="flex items-start gap-3 px-3 py-2.5 hover:bg-slate-50/50 transition-colors"
                          >
                            <div className="flex flex-col items-center pt-1.5 shrink-0">
                              <div
                                className={`h-2 w-2 rounded-full ${i === 0 ? "bg-indigo-500" : "bg-slate-200"}`}
                              />
                              {i < commits.length - 1 && (
                                <div className="w-px h-full bg-slate-100 mt-1 min-h-[16px]" />
                              )}
                            </div>
                            <div className="flex-1 min-w-0">
                              <div className="text-sm text-slate-800 leading-snug truncate">
                                {c.message.split("\n")[0]}
                              </div>
                              <div className="flex items-center gap-2 mt-1 text-[11px] text-slate-400">
                                <code className="bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded font-mono">
                                  {c.sha.slice(0, 7)}
                                </code>
                                <span>{c.author}</span>
                                <span className="flex items-center gap-0.5">
                                  <Clock className="h-2.5 w-2.5" />
                                  {timeAgo(c.date)}
                                </span>
                              </div>
                            </div>
                            <a
                              href={c.html_url}
                              target="_blank"
                              rel="noreferrer"
                              className="grid h-6 w-6 place-items-center rounded text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 shrink-0 mt-0.5 transition-colors"
                            >
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* ── Tab: Config ── */}
                {activeTab === "config" && (
                  <div className="p-5 space-y-4 overflow-y-auto">
                    {/* Repo info */}
                    <div className="rounded-xl border border-border overflow-hidden">
                      <div className="flex items-center gap-3 p-4 bg-slate-50/50">
                        <div className="grid h-10 w-10 place-items-center rounded-lg bg-slate-900 text-white shrink-0">
                          <Github className="h-5 w-5" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="font-semibold text-sm truncate">
                            {linkedRepo.full_name}
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5 mt-0.5">
                            <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-500 bg-white border border-border px-1.5 py-0.5 rounded">
                              <GitBranch className="h-2.5 w-2.5" /> {branch}
                            </span>
                            {linkedRepo.private && (
                              <span className="text-[10px] text-slate-500 bg-white border border-border px-1.5 py-0.5 rounded">
                                Privado
                              </span>
                            )}
                          </div>
                        </div>
                        <a
                          href={linkedRepo.html_url}
                          target="_blank"
                          rel="noreferrer"
                          className="grid h-8 w-8 place-items-center rounded-md text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 transition-colors shrink-0"
                        >
                          <ExternalLink className="h-4 w-4" />
                        </a>
                      </div>
                    </div>

                    {/* Branch */}
                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1.5">
                        Rama activa
                      </label>
                      <select
                        value={branch}
                        onChange={(e) => setBranch(e.target.value)}
                        className={inputCls}
                      >
                        <option>main</option>
                        <option>develop</option>
                        <option>staging</option>
                      </select>
                    </div>

                    {/* Danger zone */}
                    <div className="rounded-lg border border-red-100 bg-red-50/30 p-4">
                      <h4 className="text-xs font-semibold text-red-600 uppercase tracking-wider mb-1.5">
                        Zona peligrosa
                      </h4>
                      <p className="text-xs text-slate-500 mb-3">
                        Desvincular no elimina datos en GitHub. Solo desconecta este proyecto de
                        KOSMO.
                      </p>
                      <button
                        onClick={() => {
                          setLinkedRepo(null);
                          setView("select_action");
                          setCommits([]);
                          setLogs([]);
                        }}
                        className={dangerBtn}
                      >
                        <X className="h-3.5 w-3.5" /> Desvincular Repositorio
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
