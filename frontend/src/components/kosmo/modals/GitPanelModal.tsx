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
import { useGithubOAuth } from "@/hooks/use-github-oauth";
import { GitHubDevicePrompt } from "@/components/kosmo/settings/GitHubDevicePrompt";
import { useProjectGithub } from "@/hooks/use-project-github";
import { useDeployment } from "@/hooks/use-deployment";
import { useProjectLock } from "@/hooks/use-project-lock";
import { useTranslation } from "react-i18next";
import i18n from "@/i18n";
import { useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { docKey as storageDocKey } from "@/lib/storage";
import {
  fetchDocuments,
  fetchSpecs,
  getGithubStatus,
  listGithubRepos,
  listGithubCommits,
  pushToGithub,
  pullFromGithub,
} from "@/lib/api/api";
import type { DocumentItem, GitRepoInfo } from "@/lib/api/api";
import type { SpecRef } from "@/lib/types";

/* ─── Types ─── */
type ViewState =
  | "loading"
  | "connect_github"
  | "select_action"
  | "create_repo"
  | "link_existing"
  | "dashboard";
type TabKey = "changes" | "history" | "config";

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
    if (diff < 60) return i18n.t("git.justNow");
    if (diff < 3600) return i18n.t("git.minutesAgo", { count: Math.floor(diff / 60) });
    if (diff < 86400) return i18n.t("git.hoursAgo", { count: Math.floor(diff / 3600) });
    return i18n.t("git.daysAgo", { count: Math.floor(diff / 86400) });
  } catch {
    return "—";
  }
}

/* ─── Unified repo layout mapping (BD documents ↔ GitHub paths) ─── */
const PROJECT_DOCS: Record<string, string> = {
  brief: "specs/project/brief.md",
  roadmap: "specs/project/roadmap.md",
  steering: "specs/project/steering.md",
};

const SPEC_DOC_FILES: Record<string, string> = {
  overview: "overview.md",
  requirements: "requirements.md",
  design: "design.json",
  design_files: "design_files.md",
  tasks: "tasks.md",
  design_doc: "design_doc.md",
  design_research: "design_research.md",
  design_review: "design_review.md",
};

const FILE_DOC_KEYS: Record<string, string> = {
  "overview.md": "overview",
  "requirements.md": "requirements",
  "design.json": "design",
  "design_files.md": "design_files",
  "tasks.md": "tasks",
  "design_doc.md": "design_doc",
  "design_research.md": "design_research",
  "design_review.md": "design_review",
};

function buildFileList(documents: DocumentItem[], specs: SpecRef[]): FileEntry[] {
  const found: FileEntry[] = [];

  for (const doc of documents) {
    const content = doc.content;
    if (!content || !content.trim()) continue;

    if (doc.spec_id == null) {
      const file = PROJECT_DOCS[doc.doc_key];
      if (file) found.push({ path: file, content });
      continue;
    }

    const file = SPEC_DOC_FILES[doc.doc_key];
    if (file) found.push({ path: `specs/${doc.spec_id}/${file}`, content });
  }

  if (specs.length > 0) {
    const implementedIds = new Set(
      documents
        .filter((d) => d.doc_key === "code" && d.generated && d.spec_id)
        .map((d) => d.spec_id as string),
    );
    const manifest = {
      specs: specs.map((s, index) => ({
        id: s.id,
        name: s.name,
        position: index,
        dependencies: s.dependencies ?? [],
        implemented: implementedIds.has(s.id),
      })),
    };
    found.push({
      path: "specs/project/manifest.json",
      content: JSON.stringify(manifest, null, 2),
    });
  }

  return found.sort((a, b) => a.path.localeCompare(b.path));
}

function pathToDoc(path: string): { docKey: string; specId: string | null } | null {
  const projectMatch = path.match(/^specs\/project\/(.+)\.md$/);
  if (projectMatch) {
    const docKey = Object.entries(PROJECT_DOCS).find(([, p]) => p === path)?.[0];
    if (docKey) return { docKey, specId: null };
    return null; // manifest.json or unknown project file
  }

  const specMatch = path.match(/^specs\/([^/]+)\/(.+)\.(md|json)$/);
  if (specMatch) {
    const specId = specMatch[1];
    const fileName = `${specMatch[2]}.${specMatch[3]}`;
    const docKey = FILE_DOC_KEYS[fileName];
    if (docKey) return { docKey, specId };
  }
  return null;
}

function statusErrorToMessage(error: string | null | undefined): string {
  switch (error) {
    case "not_configured":
      return i18n.t("git.accountNotLinked");
    case "pat_invalid":
      return i18n.t("git.connectionExpired");
    case "network_error":
      return i18n.t("git.connectionFailedCheckNetwork");
    default:
      return error || i18n.t("git.connectionFailed");
  }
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
  const { t } = useTranslation();
  const { session, user } = useAuth();
  const qc = useQueryClient();
  const { linked, repoName, branch, linkRepo, setBranch, unlinkRepo, createAndLinkRepo } =
    useProjectGithub(projectId);
  const {
    deployment,
    deployUrl,
    openDeploy,
    isOpening,
    renderConnected,
    startRender,
    renderError,
  } = useDeployment(projectId);
  const { projectLocked } = useProjectLock(projectId, []);
  const [view, setView] = useState<ViewState>("loading");
  const [githubUsername, setGithubUsername] = useState("");
  const {
    connect: handleConnectOAuth,
    cancel: cancelOAuth,
    authorization,
    connecting: connectingOAuth,
    error: oauthError,
    isConnected: oauthConnected,
  } = useGithubOAuth();

  const [repos, setRepos] = useState<GitRepoInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [newRepoName, setNewRepoName] = useState(
    projectName.toLowerCase().replace(/[^a-z0-9-_]/g, "-"),
  );
  const [newRepoDesc, setNewRepoDesc] = useState("");

  const [activeTab, setActiveTab] = useState<TabKey>("changes");
  const [commitMessage, setCommitMessage] = useState("");
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [isPushing, setIsPushing] = useState(false);
  const [isPulling, setIsPulling] = useState(false);

  const [files, setFiles] = useState<FileEntry[]>([]);
  const [selectedFiles, setSelectedFiles] = useState<Set<string>>(new Set());

  const [commits, setCommits] = useState<CommitInfo[]>([]);
  const [loadingCommits, setLoadingCommits] = useState(false);

  /* ─── Load exportable files from the DB ─── */
  const loadFiles = useCallback(async () => {
    if (!session) return;
    try {
      const [documents, specs] = await Promise.all([
        fetchDocuments(session.access_token, projectId),
        fetchSpecs(session.access_token, projectId).catch(() => [] as SpecRef[]),
      ]);
      const list = buildFileList(documents, specs);
      setFiles(list);
      setSelectedFiles(new Set(list.map((f) => f.path)));
    } catch {
      setFiles([]);
    }
  }, [session, projectId]);

  /* ─── Init GitHub status ─── */
  const checkGithubStatus = useCallback(async () => {
    if (!session) return;
    try {
      const res = await getGithubStatus(session.access_token);
      if (res.connected) {
        setGithubUsername(res.username ?? "");
        setView(linked ? "dashboard" : "select_action");
      } else {
        setError(statusErrorToMessage(res.error));
        setView("connect_github");
      }
    } catch (e: unknown) {
      setError((e as Error)?.message ?? t("git.unknownError"));
      setView("connect_github");
    }
  }, [session, linked, t]);

  useEffect(() => {
    checkGithubStatus();
  }, [checkGithubStatus]);

  useEffect(() => {
    if (oauthConnected) void checkGithubStatus();
  }, [oauthConnected, checkGithubStatus]);

  /* ─── Fetch repos ─── */
  const fetchRepos = async () => {
    if (!session) return;
    setLoading(true);
    try {
      setRepos(await listGithubRepos(session.access_token));
    } catch {
      setError(t("projectSettings.errorLoadingRepos"));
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
      await createAndLinkRepo({
        name: newRepoName,
        description: newRepoDesc,
      });
      setView("dashboard");
    } catch (e: unknown) {
      setError((e as Error)?.message || t("projectSettings.errorCreatingRepo"));
    } finally {
      setLoading(false);
    }
  };

  /* ─── Link existing ─── */
  const handleLink = async (fullName: string) => {
    setError(null);
    try {
      await linkRepo(fullName);
      setView("dashboard");
    } catch (e: unknown) {
      setError((e as Error)?.message || t("projectSettings.errorLinkingRepo"));
    }
  };

  /* ─── Push ─── */
  const doPush = async () => {
    if (!linked || !repoName || !commitMessage.trim()) return;
    const pushFiles = files.filter((f) => selectedFiles.has(f.path));
    if (pushFiles.length === 0) return;
    setIsPushing(true);
    setLogs([{ text: t("git.preparingFiles", { count: pushFiles.length }), kind: "info" }]);
    try {
      const res = await pushToGithub(session!.access_token, {
        repo_name: repoName,
        branch,
        message: commitMessage,
        files: pushFiles.map((f) => ({ path: f.path, content: f.content })),
      });
      setLogs((l) => [
        ...l,
        { text: t("git.pushingTo", { name: repoName }), kind: "progress" as const },
        {
          text: t("git.commitCreated", {
            commit: res.commit_sha.substring(0, 7),
            message: commitMessage,
          }),
          kind: "success" as const,
        },
      ]);
      setCommitMessage("");
      setTimeout(() => fetchCommits(), 1500);
    } catch (e: unknown) {
      setLogs((l) => [...l, { text: `✗ ${(e as Error)?.message}`, kind: "error" as const }]);
    } finally {
      setIsPushing(false);
    }
  };

  /* ─── Pull ─── */
  const doPull = async () => {
    if (!linked || !repoName) return;
    setIsPulling(true);
    setLogs([{ text: t("git.pullingFrom", { name: repoName }), kind: "info" }]);
    try {
      const pulledFiles = await pullFromGithub(session!.access_token, repoName, branch);
      let saved = 0;
      for (const file of pulledFiles) {
        const target = pathToDoc(file.path);
        if (!target) continue;
        await apiClient.put(
          `/projects/${projectId}/documents/${target.docKey}`,
          { content: file.content, spec_id: target.specId },
          session!.access_token,
        );
        try {
          const key = storageDocKey(
            target.specId,
            target.docKey as Parameters<typeof storageDocKey>[1],
          );
          localStorage.removeItem(`kosmo.phase.${projectId}.${key}`);
        } catch {}
        saved++;
      }
      setLogs((l) => [
        ...l,
        {
          text: t("git.pullCompleted", { downloaded: pulledFiles.length, saved }),
          kind: "success" as const,
        },
      ]);
      if (user?.id) qc.invalidateQueries({ queryKey: ["projects", user.id] });
      await loadFiles();
    } catch (e: unknown) {
      setLogs((l) => [...l, { text: `✗ ${(e as Error)?.message}`, kind: "error" as const }]);
    } finally {
      setIsPulling(false);
    }
  };

  /* ─── Commits ─── */
  const fetchCommits = async () => {
    if (!linked || !repoName) return;
    setLoadingCommits(true);
    try {
      setCommits(await listGithubCommits(session!.access_token, repoName, branch));
    } catch {
      /* ignore */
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
    if (tab === "changes") loadFiles();
  };

  const tabs: { key: TabKey; icon: typeof FileText; label: string }[] = [
    { key: "changes", icon: FileText, label: t("git.changes") },
    { key: "history", icon: History, label: t("git.history") },
    { key: "config", icon: Settings2, label: t("git.repository") },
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
                {linked ? repoName : t("git.syncTitle")}
              </div>
              {linked && (
                <div className="flex items-center gap-2 mt-1">
                  <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                    <GitBranch className="h-2.5 w-2.5" /> {branch}
                  </span>
                  <span className="inline-flex items-center gap-1 text-[10px] text-emerald-600">
                    <CheckCircle2 className="h-3 w-3" /> {t("projectSettings.linked")}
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
            title={t("common.close")}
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
              <p className="text-sm">{t("git.connecting")}</p>
            </div>
          )}

          {/* Connect GitHub */}
          {view === "connect_github" && (
            <div className="flex flex-col items-center justify-center h-full text-center px-8">
              <div className="h-16 w-16 bg-slate-100 rounded-full flex items-center justify-center mb-5">
                <Github className="h-8 w-8 text-slate-700" />
              </div>
              <h3 className="text-lg font-semibold mb-2">{t("git.connectAccount")}</h3>
              {error || oauthError ? (
                <div className="w-full max-w-sm mb-5 rounded-lg bg-red-50 border border-red-200 p-3 text-left">
                  <div className="flex items-center gap-1.5 text-red-700 text-xs font-medium mb-1">
                    <AlertCircle className="h-3.5 w-3.5" /> {t("git.connectionError")}
                  </div>
                  <p className="text-xs text-red-600">{oauthError || error}</p>
                  <button
                    onClick={() => {
                      setError(null);
                      checkGithubStatus();
                    }}
                    className="mt-2 text-xs text-red-700 underline"
                  >
                    {t("git.retry")}
                  </button>
                </div>
              ) : (
                <p className="text-sm text-muted-foreground mb-6 max-w-sm">
                  {t("git.connectDescription")}
                </p>
              )}
              <div className="flex flex-col items-center gap-3">
                <button
                  id="github-git-panel-connect"
                  onClick={handleConnectOAuth}
                  disabled={connectingOAuth}
                  className="flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-slate-900 text-white font-medium text-sm hover:bg-slate-800 disabled:opacity-50 transition-colors shadow-sm"
                >
                  {connectingOAuth ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      <span>{t("git.connectingGithub")}</span>
                    </>
                  ) : (
                    <>
                      <Github className="h-4 w-4" />
                      <span>{t("globalSettings.connectWithGithub")}</span>
                    </>
                  )}
                </button>
                <GitHubDevicePrompt authorization={authorization} onCancel={cancelOAuth} />
                {onOpenSettings && (
                  <button
                    onClick={() => {
                      onClose();
                      onOpenSettings();
                    }}
                    className="text-xs text-slate-500 hover:text-slate-800 underline transition-colors"
                  >
                    {t("git.viewSettings")}
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Select Action */}
          {view === "select_action" && (
            <div className="flex flex-col items-center justify-center h-full text-center px-8">
              <div className="h-14 w-14 rounded-xl bg-indigo-50 border border-indigo-100 flex items-center justify-center mb-5">
                <LinkIcon className="h-7 w-7 text-indigo-500" />
              </div>
              <h3 className="text-lg font-semibold mb-1">{t("git.linkRepositoryTitle")}</h3>
              <p className="text-sm text-muted-foreground mb-8 max-w-xs">
                {t("git.linkRepositoryDescription")}
              </p>
              <div className="flex flex-col w-full max-w-xs gap-3">
                <button
                  onClick={() => {
                    fetchRepos();
                    setView("link_existing");
                  }}
                  className={secondaryBtn + " justify-center py-2.5"}
                >
                  <LinkIcon className="h-4 w-4" /> {t("git.linkExisting")}
                </button>
                <button
                  onClick={() => setView("create_repo")}
                  className={primaryBtn + " justify-center py-2.5"}
                >
                  <Plus className="h-4 w-4" /> {t("git.createNew")}
                </button>
              </div>
            </div>
          )}

          {/* Create Repo */}
          {view === "create_repo" && (
            <div className="p-6 flex flex-col h-full overflow-y-auto">
              <h3 className="text-base font-semibold mb-1">{t("projectSettings.repoCreate")}</h3>
              <p className="text-sm text-muted-foreground mb-5">
                {t("git.createRepositoryDescription")}
              </p>
              <div className="space-y-4 flex-1">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1.5">
                    {t("projectSettings.repoName")} *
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
                    {t("projectSettings.description")}
                  </label>
                  <textarea
                    value={newRepoDesc}
                    onChange={(e) => setNewRepoDesc(e.target.value)}
                    rows={2}
                    className={inputCls}
                  />
                </div>
                {error && (
                  <div className="text-xs text-red-600 bg-red-50 border border-red-200 p-2.5 rounded-md">
                    {error}
                  </div>
                )}
              </div>
              <div className="mt-6 flex justify-end gap-3 shrink-0">
                <button onClick={() => setView("select_action")} className={secondaryBtn}>
                  {t("common.cancel")}
                </button>
                <button
                  onClick={handleCreateRepo}
                  disabled={loading || !newRepoName}
                  className={primaryBtn}
                >
                  {loading ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    t("projectSettings.repoCreate")
                  )}
                </button>
              </div>
            </div>
          )}

          {/* Link Existing */}
          {view === "link_existing" && (
            <div className="p-6 flex flex-col h-full overflow-hidden">
              <h3 className="text-base font-semibold mb-1 shrink-0">
                {t("projectSettings.linkRepository")}
              </h3>
              <p className="text-sm text-muted-foreground mb-4 shrink-0">
                {t("git.selectExistingRepository")}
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
                      onClick={() => handleLink(repo.full_name)}
                      className="w-full p-3 hover:bg-slate-50 text-left flex items-center gap-3 transition-colors"
                    >
                      <div className="grid h-8 w-8 place-items-center rounded-md bg-slate-900 text-white shrink-0">
                        <Github className="h-3.5 w-3.5" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="text-sm font-medium truncate">{repo.full_name}</div>
                        <div className="text-[11px] text-slate-400">
                          {repo.updated_at ? timeAgo(repo.updated_at) : "—"}
                          {repo.private && (
                            <span className="ml-2">· {t("projectSettings.private")}</span>
                          )}
                        </div>
                      </div>
                    </button>
                  ))}
                  {repos.length === 0 && (
                    <div className="p-8 text-center text-sm text-muted-foreground">
                      {t("git.noRepositories")}
                    </div>
                  )}
                </div>
              )}
              {error && (
                <div className="mt-3 text-xs text-red-600 bg-red-50 border border-red-200 p-2.5 rounded-md">
                  {error}
                </div>
              )}
              <div className="mt-4 flex justify-end shrink-0">
                <button onClick={() => setView("select_action")} className={secondaryBtn}>
                  {t("common.cancel")}
                </button>
              </div>
            </div>
          )}

          {/* ── Dashboard ── */}
          {view === "dashboard" && linked && (
            <div className="flex flex-col h-full min-h-0">
              {/* Tabs bar */}
              <div className="flex items-center border-b border-border px-5 shrink-0 bg-card">
                {tabs.map((tab) => (
                  <button
                    key={tab.key}
                    onClick={() => switchTab(tab.key)}
                    className={`flex items-center gap-1.5 px-3 py-2.5 text-xs font-medium border-b-2 transition-colors ${
                      activeTab === tab.key
                        ? "border-indigo-600 text-indigo-700"
                        : "border-transparent text-slate-500 hover:text-slate-700"
                    }`}
                  >
                    <tab.icon className="h-3.5 w-3.5" />
                    {tab.label}
                    {tab.key === "changes" && files.length > 0 && (
                      <span className="ml-1 bg-indigo-100 text-indigo-700 text-[10px] font-bold px-1.5 py-0.5 rounded-full">
                        {files.length}
                      </span>
                    )}
                  </button>
                ))}
                {/* Push/Pull/Deploy quick actions in tab bar */}
                <div className="ml-auto flex items-center gap-1.5 py-1.5">
                  {linked &&
                    (deployment?.status === "live" && deployment.urls?.web ? (
                      <a
                        href={deployment.urls.web}
                        target="_blank"
                        rel="noreferrer"
                        title={t("codegen.openDeployedApp")}
                        className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100 transition-colors"
                      >
                        <Rocket className="h-3 w-3 text-emerald-600" />
                        App
                      </a>
                    ) : deployment?.status === "deploying" ? (
                      <span className="inline-flex items-center gap-1.5">
                        {deployment.urls?.web && (
                          <a
                            href={deployment.urls.web}
                            target="_blank"
                            rel="noreferrer"
                            title={t("renderDeployment.openPrevious")}
                            className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-100 transition-colors"
                          >
                            <Rocket className="h-3 w-3 text-emerald-600" />
                            App
                          </a>
                        )}
                        <span role="status" className="px-2 py-1 text-xs text-violet-600">
                          {t("renderDeployment.deploying")}
                        </span>
                      </span>
                    ) : deployment?.dashboard_url &&
                      deployment.status !== "failed" &&
                      deployment.error !== "render_approval_pending" ? (
                      <a
                        href={deployment.dashboard_url}
                        target="_blank"
                        rel="noreferrer"
                        className="px-2 py-1 text-xs text-violet-600"
                      >
                        {t("renderDeployment.dashboard")}
                      </a>
                    ) : deployment?.status === "awaiting_blueprint" ? (
                      <button
                        disabled
                        title={t("git.renderWizardPending")}
                        className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-700 opacity-70"
                      >
                        <Rocket className="h-3 w-3 text-amber-600" />
                        {t("codegen.renderPendingShort")}
                      </button>
                    ) : (
                      <button
                        onClick={() => {
                          if (renderConnected) {
                            startRender();
                            return;
                          }
                          void openDeploy().catch(() => {});
                          if (deployUrl) {
                            window.open(deployUrl, "_blank", "noopener,noreferrer");
                          }
                        }}
                        disabled={isOpening}
                        title={t("git.deployOnRenderTooltip")}
                        className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 transition-colors"
                      >
                        {isOpening ? (
                          <Loader2 className="h-3 w-3 animate-spin text-indigo-600" />
                        ) : (
                          <Rocket className="h-3 w-3 text-indigo-600" />
                        )}
                        Render
                      </button>
                    ))}
                  <button
                    onClick={doPull}
                    disabled={isPulling || isPushing || projectLocked}
                    title={
                      projectLocked ? t("codegen.readOnlyWhileGenerating") : t("git.pullFromGithub")
                    }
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
                    title={t("git.pushToGithub")}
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

              {/* Despliegue pendiente en Render: instrucción corta (el wizard es 1-Click) */}
              {deployment?.status === "awaiting_blueprint" && (
                <div className="flex items-start gap-2 border-b border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 px-5 py-2.5">
                  <AlertCircle className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                  <p className="text-[11px] text-amber-800 dark:text-amber-300 break-words">
                    {t("git.renderWizardInstructions")}{" "}
                    {deployUrl && (
                      <a
                        href={deployUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="font-semibold underline underline-offset-2 hover:text-amber-900"
                      >
                        {t("git.openWizardAgain")}
                      </a>
                    )}
                  </p>
                </div>
              )}
              {renderError instanceof Error && (
                <p role="alert" className="px-5 py-2 text-xs text-destructive">
                  {renderError.message}
                </p>
              )}

              {/* Tab content — fills remaining space */}
              <div className="flex-1 min-h-0 overflow-y-auto">
                {/* ── Tab: Changes ── */}
                {activeTab === "changes" && (
                  <div className="p-5 flex flex-col gap-4 h-full">
                    {/* File list */}
                    <div className="flex-1 min-h-0 flex flex-col">
                      <div className="flex items-center justify-between mb-2 shrink-0">
                        <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                          {t("git.files", { count: files.length })}
                        </span>
                        <button
                          onClick={toggleAll}
                          className="text-[11px] text-indigo-600 hover:text-indigo-700 font-medium"
                        >
                          {selectedFiles.size === files.length ? t("git.none") : t("git.all")}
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
                          </button>
                        ))}
                        {files.length === 0 && (
                          <div className="p-6 text-center text-xs text-muted-foreground">
                            {t("git.noGeneratedDocuments")}
                          </div>
                        )}
                      </div>
                    </div>

                    {/* Commit message */}
                    <div className="shrink-0">
                      <label className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1.5">
                        {t("git.commitMessage")}
                      </label>
                      <input
                        type="text"
                        value={commitMessage}
                        onChange={(e) => setCommitMessage(e.target.value)}
                        placeholder={t(
                          "git.commitPlaceholder",
                          "chore: sync project specifications",
                        )}
                        className={inputCls}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && commitMessage.trim()) doPush();
                        }}
                      />
                      <p className="mt-1 text-[11px] text-slate-400">
                        {t("git.selectedFilesHint", {
                          selected: selectedFiles.size,
                          total: files.length,
                        })}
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
                            {t("codegen.clear")}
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
                        {t("git.recentCommits")}
                      </span>
                      <button
                        onClick={fetchCommits}
                        disabled={loadingCommits}
                        className="text-[11px] text-indigo-600 hover:text-indigo-700 font-medium flex items-center gap-1"
                      >
                        <RefreshCw className={`h-3 w-3 ${loadingCommits ? "animate-spin" : ""}`} />{" "}
                        {t("git.refresh")}
                      </button>
                    </div>
                    {loadingCommits ? (
                      <div className="flex-1 flex items-center justify-center">
                        <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
                      </div>
                    ) : commits.length === 0 ? (
                      <div className="flex-1 flex flex-col items-center justify-center text-center">
                        <History className="h-12 w-12 text-slate-200 mb-3" />
                        <p className="text-sm font-medium text-slate-600">{t("git.noHistory")}</p>
                        <p className="text-xs text-slate-400 mt-1">
                          {t("git.noHistoryDescription")}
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
                          <div className="font-semibold text-sm truncate">{repoName}</div>
                          <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-500 bg-white border border-border px-1.5 py-0.5 rounded mt-0.5">
                            <GitBranch className="h-2.5 w-2.5" /> {branch}
                          </span>
                        </div>
                        <a
                          href={`https://github.com/${repoName}`}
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
                        {t("git.activeBranch")}
                      </label>
                      <select
                        value={branch}
                        onChange={(e) => setBranch(e.target.value)}
                        className={inputCls}
                      >
                        <option>main</option>
                      </select>
                    </div>

                    {/* Danger zone */}
                    <div className="rounded-lg border border-red-100 bg-red-50/30 p-4">
                      <h4 className="text-xs font-semibold text-red-600 uppercase tracking-wider mb-1.5">
                        {t("projectSettings.dangerZone")}
                      </h4>
                      <p className="text-xs text-slate-500 mb-3">{t("git.unlinkDescription")}</p>
                      <button
                        onClick={() => {
                          unlinkRepo()
                            .then(() => {
                              setCommits([]);
                              setLogs([]);
                              setView("select_action");
                            })
                            .catch((e) => setError((e as Error)?.message));
                        }}
                        className={dangerBtn}
                      >
                        <X className="h-3.5 w-3.5" /> {t("projectSettings.unlinkRepository")}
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
