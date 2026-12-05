import { createFileRoute, useNavigate, Navigate } from "@tanstack/react-router";
import { useState, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import {
  Home,
  Briefcase,
  Settings,
  LogOut,
  User,
  Sparkles,
  Plus,
  MoreHorizontal,
  Sun,
  Moon,
  Info,
  ChevronDown,
  PanelLeftClose,
  PanelLeftOpen,
  Folder,
  CheckCircle2,
  Loader2,
} from "lucide-react";
import type { View } from "@/lib/types";
import { useCodeGen, resumeFromServer } from "@/hooks/use-codegen";
import { useCodegenSettings } from "@/hooks/use-codegen-settings";
import { useVisibleProjects } from "@/hooks/use-project";
import { useAuth } from "@/hooks/use-auth";
import { useLocal } from "@/hooks/use-local";
import { useProfile } from "@/hooks/use-profile";
import { useAgentPrefs } from "@/hooks/use-agents";
import { SidebarItem, SidebarProjectRow, MenuItem, ProjectTree } from "@/components/kosmo/common";
import {
  HomeView,
  MyWorkspaceView,
  NewProjectView,
  ProfileView,
  AboutView,
  GlobalSettings,
  ProjectSettings,
} from "@/components/kosmo/views";
import { Workspace } from "@/components/kosmo/workspace";
import { ProjectTranslationModal } from "@/components/kosmo/modals/ProjectTranslationModal";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "KOSMO" },
      {
        name: "description",
        content:
          "KOSMO is an AI-powered low-code platform for designing, specifying, and shipping software with AI agents.",
      },
      { property: "og:title", content: "KOSMO" },
      { property: "og:description", content: "Design, specify, and ship software with AI agents." },
    ],
  }),
  component: KosmoApp,
});

function KosmoApp() {
  const { user, loading, signOut } = useAuth();
  const { t } = useTranslation();
  const navigate = useNavigate();

  if (loading) {
    return (
      <div className="grid h-screen place-items-center text-sm text-muted-foreground">
        {t("common.loading")}
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/auth" />;
  }
  return (
    <KosmoAppInner
      onSignOut={async () => {
        await signOut();
        navigate({ to: "/auth" });
      }}
    />
  );
}

function KosmoAppInner({ onSignOut }: { onSignOut: () => void }) {
  const { t, i18n } = useTranslation();
  const [view, setView] = useState<View>({ kind: "home" });
  const [translationRevision, setTranslationRevision] = useState(0);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [profileOpen, setProfileOpen] = useState(false);
  const [langOpen, setLangOpen] = useState(false);
  const [theme, setTheme] = useLocal<"light" | "dark">("kosmo_theme", "light");
  const [chatOpen, setChatOpen] = useState(false);
  const [gitOpen, setGitOpen] = useState(false);
  const profileRef = useRef<HTMLDivElement>(null);
  const visibleProjects = useVisibleProjects();
  const [agents] = useAgentPrefs();
  const [profile] = useProfile();
  const codeGen = useCodeGen();
  const codegenSettings = useCodegenSettings();
  const isBlockingMode =
    codegenSettings.lock_mode !== "read-only" && codegenSettings.lock_mode !== "free";
  const openApiKeys = () => setView({ kind: "global-settings", tab: "API Keys" });
  const openIntegrations = () => setView({ kind: "global-settings", tab: "Integrations" });

  useEffect(() => {
    resumeFromServer();
  }, []);

  useEffect(() => {
    if (
      view.kind === "workspace" &&
      codeGen.runs.some((run) => run.projectId === view.projectId && run.isGenerating) &&
      isBlockingMode
    ) {
      triggerToast(t("codegen.projectAccessBlocked"));
      setView({ kind: "my-workspace" });
    }
  }, [view, codeGen.runs, isBlockingMode, t]);

  useEffect(() => {
    function onClick(e: MouseEvent) {
      if (profileRef.current && !profileRef.current.contains(e.target as Node))
        setProfileOpen(false);
    }
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  // Collapsible sidebar state
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem("kosmo_sidebar_collapsed") === "true";
    } catch {
      return false;
    }
  });

  const toggleSidebar = () => {
    setSidebarCollapsed((v) => {
      const next = !v;
      try {
        localStorage.setItem("kosmo_sidebar_collapsed", String(next));
      } catch {}
      return next;
    });
  };

  const [globalToast, setGlobalToast] = useState<string | null>(null);

  const triggerToast = (message: string) => {
    setGlobalToast(message);
    setTimeout(() => setGlobalToast(null), 3500);
  };

  const [hoveredProjectInfo, setHoveredProjectInfo] = useState<{ id: string; top: number } | null>(
    null,
  );
  const hoverTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleProjectMouseEnter = (id: string, e: React.MouseEvent) => {
    if (hoverTimeoutRef.current) clearTimeout(hoverTimeoutRef.current);
    const rect = e.currentTarget.getBoundingClientRect();
    setHoveredProjectInfo({ id, top: Math.max(16, rect.top - 8) });
  };

  const handleProjectMouseLeave = () => {
    if (hoverTimeoutRef.current) clearTimeout(hoverTimeoutRef.current);
    hoverTimeoutRef.current = setTimeout(() => {
      setHoveredProjectInfo(null);
    }, 220);
  };

  // Sync theme with Apollon (data-theme) and global root portals/toasters (.dark class)
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  // Auto-expand and smoothly scroll to active project in sidebar when opening a project workspace or settings
  const activeProjectId =
    view.kind === "workspace" || view.kind === "project-settings" ? view.projectId : null;

  useEffect(() => {
    if (!activeProjectId) return;

    // 1. Auto-expand project tree if not already expanded
    setExpanded((prev) => (prev[activeProjectId] ? prev : { ...prev, [activeProjectId]: true }));

    // 2. Smoothly scroll into view in the sidebar
    const timer = setTimeout(() => {
      const elementId = sidebarCollapsed
        ? `sidebar-project-collapsed-${activeProjectId}`
        : `sidebar-project-${activeProjectId}`;
      const el = document.getElementById(elementId);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }, 80);

    return () => clearTimeout(timer);
  }, [activeProjectId, sidebarCollapsed]);

  const toggleProject = (id: string) => setExpanded((p) => ({ ...p, [id]: !p[id] }));
  const toggleTheme = () => setTheme((t) => (t === "light" ? "dark" : "light"));

  const initials = (profile.name || "U")
    .split(" ")
    .map((n) => n[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();

  return (
    <div
      className={`${theme === "dark" ? "dark" : ""} flex h-screen w-full overflow-hidden bg-card text-foreground font-sans antialiased`}
    >
      <aside
        className={`relative z-30 flex shrink-0 flex-col border-r border-border bg-slate-50 transition-all duration-300 ${
          sidebarCollapsed ? "w-16" : "w-64"
        }`}
      >
        {/* Sidebar Header */}
        <div className="flex items-center px-3 py-3 border-b border-border min-h-[57px] shrink-0">
          {!sidebarCollapsed ? (
            <>
              <div className="flex items-center gap-2 min-w-0">
                <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm">
                  <Sparkles className="h-4.5 w-4.5" />
                </div>
                <div className="flex items-center gap-1.5 min-w-0">
                  <span className="font-bold tracking-tight text-slate-800 text-base">KOSMO</span>
                  <span className="text-[10px] font-semibold text-indigo-600 bg-indigo-50 border border-indigo-100 px-1.5 py-0.5 rounded dark:bg-indigo-950/50 dark:text-indigo-400 dark:border-indigo-800">
                    Low-Code
                  </span>
                </div>
              </div>
              <button
                onClick={toggleSidebar}
                className="ml-auto p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg transition-all"
                title={t("sidebar.collapse")}
              >
                <PanelLeftClose className="h-4 w-4" />
              </button>
            </>
          ) : (
            <button
              onClick={toggleSidebar}
              className="mx-auto group flex items-center justify-center p-1 rounded-xl hover:bg-indigo-50 transition"
              title={t("sidebar.expand")}
            >
              <div className="grid h-8 w-8 place-items-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm group-hover:scale-105 transition-transform">
                <PanelLeftOpen className="h-4.5 w-4.5" />
              </div>
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto kosmo-scroll px-2 py-3">
          <SidebarItem
            icon={Home}
            label={t("sidebar.home", "Inicio")}
            active={view.kind === "home"}
            collapsed={sidebarCollapsed}
            onClick={() => setView({ kind: "home" })}
          />
          <SidebarItem
            icon={Briefcase}
            label={t("sidebar.myWorkspace", "Mis Proyectos")}
            active={view.kind === "my-workspace"}
            collapsed={sidebarCollapsed}
            onClick={() => setView({ kind: "my-workspace" })}
          />

          {!sidebarCollapsed && (
            <div className="mt-5 mb-1 px-2 flex items-center justify-between">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                {t("sidebar.projects", "PROYECTOS")}
              </span>
              <button
                onClick={() => setView({ kind: "new-project" })}
                className="text-slate-400 hover:text-slate-700"
                title={t("common.newProject", "Nuevo proyecto")}
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {sidebarCollapsed ? (
            /* Collapsed Projects List */
            <div className="flex flex-col items-center space-y-2 mt-2">
              <button
                onClick={() => setView({ kind: "new-project" })}
                className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 border border-dashed border-slate-300 transition"
                title={t("common.newProject", "Nuevo proyecto")}
              >
                <Plus className="h-3.5 w-3.5" />
              </button>

              {visibleProjects.map((p) => {
                const isHovered = hoveredProjectInfo?.id === p.id;
                const isCurrentProject = view.kind === "workspace" && view.projectId === p.id;
                const isProjectGenerating =
                  isBlockingMode &&
                  codeGen.runs.some((run) => run.projectId === p.id && run.isGenerating);
                const pInitials = p.name ? p.name.substring(0, 2).toUpperCase() : "PR";

                return (
                  <div
                    key={p.id}
                    id={`sidebar-project-collapsed-${p.id}`}
                    className="relative group/proj flex items-center justify-center w-full scroll-mt-2"
                    onMouseEnter={(e) => !isProjectGenerating && handleProjectMouseEnter(p.id, e)}
                    onMouseLeave={handleProjectMouseLeave}
                  >
                    <button
                      onClick={() => {
                        if (isProjectGenerating) {
                          triggerToast(t("codegen.projectGeneratingFollowProgress"));
                          return;
                        }
                        setChatOpen(false);
                        setView({ kind: "workspace", projectId: p.id, specId: null, doc: "brief" });
                      }}
                      className={`grid h-8 w-8 place-items-center rounded-lg font-bold text-[11px] transition-all shadow-2xs ${
                        isProjectGenerating
                          ? "bg-amber-100 text-amber-800 border border-amber-300 ring-2 ring-amber-300 cursor-not-allowed animate-pulse"
                          : isCurrentProject
                            ? "bg-indigo-600 text-white shadow-indigo-200 ring-2 ring-indigo-300 ring-offset-1"
                            : isHovered
                              ? "bg-indigo-100 text-indigo-700 border border-indigo-200"
                              : "bg-white text-slate-700 border border-slate-200 hover:border-indigo-300 hover:text-indigo-600"
                      }`}
                      title={
                        isProjectGenerating
                          ? t("codegen.projectGenerating", { name: p.name })
                          : p.name
                      }
                    >
                      {isProjectGenerating ? (
                        <Loader2 className="h-4 w-4 animate-spin text-amber-600" />
                      ) : (
                        pInitials
                      )}
                    </button>

                    {/* Seamless Floating Flyout Menu */}
                    {isHovered && (
                      <div
                        onMouseEnter={(e) => handleProjectMouseEnter(p.id, e)}
                        onMouseLeave={handleProjectMouseLeave}
                        className="fixed left-14 z-[9999] pl-3.5 pointer-events-auto"
                        style={{ top: `${hoveredProjectInfo.top}px` }}
                      >
                        <div className="w-72 rounded-2xl border border-border bg-card p-3.5 shadow-2xl backdrop-blur-md animate-in fade-in slide-in-from-left-2 duration-150">
                          <div className="flex items-center justify-between border-b border-border pb-2.5 mb-2.5">
                            <div className="flex items-center gap-2 min-w-0">
                              <div className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-indigo-50 text-indigo-600">
                                <Folder className="h-4 w-4" />
                              </div>
                              <span className="font-semibold text-sm text-slate-800 truncate">
                                {p.name}
                              </span>
                            </div>
                            <button
                              onClick={() => {
                                setView({
                                  kind: "project-settings",
                                  projectId: p.id,
                                  tab: "General",
                                });
                                setHoveredProjectInfo(null);
                              }}
                              className="p-1 text-slate-400 hover:text-slate-700 rounded-md hover:bg-slate-100"
                              title={t("sidebar.settings", "Configuración")}
                            >
                              <Settings className="h-3.5 w-3.5" />
                            </button>
                          </div>

                          <div className="max-h-80 overflow-y-auto kosmo-scroll pr-1">
                            <ProjectTree
                              projectId={p.id}
                              view={view}
                              strictSpecOrder={codegenSettings.strict_spec_order}
                              onPick={(specId, doc) => {
                                setChatOpen(false);
                                setView({ kind: "workspace", projectId: p.id, specId, doc });
                                setHoveredProjectInfo(null);
                              }}
                              onSettings={() => {
                                setView({
                                  kind: "project-settings",
                                  projectId: p.id,
                                  tab: "General",
                                });
                                setHoveredProjectInfo(null);
                              }}
                            />
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            /* Normal Expanded Projects List */
            <>
              {visibleProjects.map((p) => {
                const isOpen = !!expanded[p.id];
                const isCurrent = activeProjectId === p.id;
                const isGenerating =
                  isBlockingMode &&
                  codeGen.runs.some((run) => run.projectId === p.id && run.isGenerating);
                return (
                  <div key={p.id} id={`sidebar-project-${p.id}`} className="mb-0.5 scroll-mt-2">
                    <SidebarProjectRow
                      project={p}
                      isOpen={isOpen}
                      isActive={isCurrent}
                      isGenerating={isGenerating}
                      onBlockedClick={() =>
                        triggerToast(t("codegen.projectGeneratingFollowProgress"))
                      }
                      onToggle={() => toggleProject(p.id)}
                    />
                    {isOpen && !isGenerating && (
                      <ProjectTree
                        projectId={p.id}
                        view={view}
                        strictSpecOrder={codegenSettings.strict_spec_order}
                        onPick={(specId, doc) => {
                          setChatOpen(false);
                          setView({ kind: "workspace", projectId: p.id, specId, doc });
                        }}
                        onSettings={() =>
                          setView({ kind: "project-settings", projectId: p.id, tab: "General" })
                        }
                      />
                    )}
                  </div>
                );
              })}
              {visibleProjects.length === 0 && (
                <div className="px-2 py-1.5 text-[11px] italic text-slate-400">
                  {t("sidebar.noProjects", "Ningún proyecto aún.")}
                </div>
              )}
            </>
          )}
        </div>

        <div ref={profileRef} className="relative border-t border-border p-2">
          {profileOpen && (
            <div
              className={`absolute bottom-full mb-2 rounded-lg border border-border bg-card p-1.5 shadow-lg z-50 ${
                sidebarCollapsed ? "left-14 w-48" : "left-2 right-2"
              }`}
            >
              <MenuItem
                icon={User}
                label={t("sidebar.profile", "Perfil")}
                onClick={() => {
                  setView({ kind: "profile" });
                  setProfileOpen(false);
                }}
              />
              <MenuItem
                icon={Settings}
                label={t("sidebar.settings", "Configuración")}
                onClick={() => {
                  setView({ kind: "global-settings", tab: "General" });
                  setProfileOpen(false);
                }}
              />
              <MenuItem
                icon={Info}
                label={t("sidebar.about", "Acerca de")}
                onClick={() => {
                  setView({ kind: "about" });
                  setProfileOpen(false);
                }}
              />
              <div className="my-1 h-px bg-slate-100" />
              <MenuItem
                icon={LogOut}
                label={t("sidebar.logout", "Cerrar sesión")}
                onClick={() => {
                  setProfileOpen(false);
                  onSignOut();
                }}
              />
            </div>
          )}
          <button
            onClick={() => setProfileOpen((v) => !v)}
            className={`flex items-center rounded-md p-2 hover:bg-white transition-all ${
              sidebarCollapsed ? "justify-center w-full" : "w-full gap-2.5"
            }`}
            title={profile.name || t("sidebar.defaultUser", "Usuario")}
          >
            <div className="grid h-8 w-8 place-items-center rounded-full bg-gradient-to-br from-violet-500 to-fuchsia-500 text-xs font-semibold text-white shrink-0">
              {initials}
            </div>
            {!sidebarCollapsed && (
              <>
                <div className="text-left min-w-0">
                  <div className="truncate text-sm font-medium">
                    {profile.name || t("sidebar.defaultUser", "Usuario")}
                  </div>
                </div>
                <MoreHorizontal className="ml-auto h-4 w-4 text-slate-400" />
              </>
            )}
          </button>
        </div>
      </aside>

      <main className="flex-1 min-w-0 overflow-hidden bg-card flex flex-col">
        <div className="relative z-10 flex items-center justify-end gap-1.5 border-b border-border bg-white/80 backdrop-blur px-4 h-11 shrink-0">
          <div className="relative">
            {langOpen && (
              <>
                <div className="fixed inset-0 z-40" onClick={() => setLangOpen(false)} />
                <div className="fixed right-4 top-12 w-48 rounded-lg border border-border bg-card p-1.5 shadow-lg z-50">
                  <button
                    onClick={() => {
                      i18n.changeLanguage("es");
                      localStorage.setItem("kosmo_lang", "es");
                      setLangOpen(false);
                    }}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-slate-100 ${i18n.language === "es" ? "bg-slate-50 font-medium text-slate-900" : "text-slate-600"}`}
                  >
                    <img
                      src="https://flagcdn.com/w20/es.png"
                      srcSet="https://flagcdn.com/w40/es.png 2x"
                      width="20"
                      alt="ES"
                      className="rounded-[2px] shadow-[0_0_2px_rgba(0,0,0,0.2)]"
                    />
                    <span>{t("common.spanish")}</span>
                  </button>
                  <button
                    onClick={() => {
                      i18n.changeLanguage("en");
                      localStorage.setItem("kosmo_lang", "en");
                      setLangOpen(false);
                    }}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-slate-100 ${i18n.language === "en" ? "bg-slate-50 font-medium text-slate-900" : "text-slate-600"}`}
                  >
                    <img
                      src="https://flagcdn.com/w20/us.png"
                      srcSet="https://flagcdn.com/w40/us.png 2x"
                      width="20"
                      alt="US"
                      className="rounded-[2px] shadow-[0_0_2px_rgba(0,0,0,0.2)]"
                    />
                    <span>{t("common.english")}</span>
                  </button>
                </div>
              </>
            )}
            <button
              onClick={() => setLangOpen((v) => !v)}
              title={
                i18n.language === "es"
                  ? t("sidebar.langTooltipEn", "Cambiar a Inglés")
                  : t("sidebar.langTooltipEs", "Change to Spanish")
              }
              className={`flex items-center justify-center gap-1 h-8 px-2 rounded-md border border-border text-xs shadow-sm transition ${langOpen ? "bg-slate-100 text-slate-900" : "bg-card text-slate-700 hover:bg-slate-50"}`}
            >
              <img
                src={
                  i18n.language === "es"
                    ? "https://flagcdn.com/w20/es.png"
                    : "https://flagcdn.com/w20/us.png"
                }
                srcSet={
                  i18n.language === "es"
                    ? "https://flagcdn.com/w40/es.png 2x"
                    : "https://flagcdn.com/w40/us.png 2x"
                }
                width="20"
                alt={i18n.language.toUpperCase()}
                className="rounded-[2px] shadow-[0_0_2px_rgba(0,0,0,0.2)]"
              />
              <ChevronDown className="h-3 w-3 text-slate-400" />
            </button>
          </div>
          <button
            onClick={toggleTheme}
            aria-label={theme === "light" ? t("common.dark_mode") : t("common.light_mode")}
            title={theme === "light" ? t("common.dark_mode") : t("common.light_mode")}
            className="grid h-8 w-8 place-items-center rounded-md text-slate-600 hover:bg-slate-100 transition"
          >
            {theme === "light" ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-hidden">
          {view.kind === "home" && (
            <HomeView
              onOpenProject={(id) => {
                setChatOpen(false);
                setView({ kind: "workspace", projectId: id, specId: null, doc: "brief" });
              }}
              onNew={() => setView({ kind: "new-project" })}
              onOpenWorkspace={() => setView({ kind: "my-workspace" })}
            />
          )}
          {view.kind === "my-workspace" && (
            <MyWorkspaceView
              onOpenProject={(id) => {
                setChatOpen(false);
                setView({ kind: "workspace", projectId: id, specId: null, doc: "brief" });
              }}
              onSettings={(id) =>
                setView({ kind: "project-settings", projectId: id, tab: "General" })
              }
              onNew={() => setView({ kind: "new-project" })}
              onConfigureAgents={(id) =>
                setView({ kind: "project-settings", projectId: id, tab: "Coding Agents" })
              }
            />
          )}
          {view.kind === "new-project" && (
            <NewProjectView onCreated={() => setView({ kind: "my-workspace" })} />
          )}
          {view.kind === "profile" && <ProfileView />}
          {view.kind === "about" && <AboutView />}
          {view.kind === "global-settings" && (
            <GlobalSettings
              tab={view.tab}
              onTab={(t) => setView({ kind: "global-settings", tab: t })}
              onOpenApiKeys={openApiKeys}
            />
          )}
          {view.kind === "project-settings" && (
            <ProjectSettings
              projectId={view.projectId}
              tab={view.tab}
              onTab={(t) =>
                setView({ kind: "project-settings", projectId: view.projectId, tab: t })
              }
              onOpenApiKeys={openApiKeys}
              onOpenIntegrations={openIntegrations}
              onDeleted={(projName) => {
                triggerToast(t("projectSettings.deleteSuccess", { name: projName }));
                setView({ kind: "home" });
              }}
            />
          )}
          {view.kind === "workspace" && (
            <Workspace
              key={`${view.projectId}:${translationRevision}`}
              projectId={view.projectId}
              specId={view.specId}
              doc={view.doc}
              autoStartBrief={!!view.autoStartBrief}
              onNav={(specId, doc) => {
                setChatOpen(false);
                setView({ kind: "workspace", projectId: view.projectId, specId, doc });
              }}
              onHome={() => setView({ kind: "home" })}
              chatOpen={chatOpen}
              onToggleChat={() => setChatOpen((v) => !v)}
              onCloseChat={() => setChatOpen(false)}
              gitOpen={gitOpen}
              onToggleGit={() => setGitOpen((v) => !v)}
              onOpenSettings={openApiKeys}
              onOpenAgents={() =>
                setView({
                  kind: "project-settings",
                  projectId: view.projectId,
                  tab: "Coding Agents",
                })
              }
              onOpenRepository={() =>
                setView({ kind: "project-settings", projectId: view.projectId, tab: "Repository" })
              }
            />
          )}
        </div>
      </main>

      {/* Floating Pill Toast Notification */}
      <ProjectTranslationModal
        activeProjectId={view.kind === "workspace" ? view.projectId : null}
        onTranslated={() => setTranslationRevision((revision) => revision + 1)}
        onConfigure={(projectId) =>
          setView({ kind: "project-settings", projectId, tab: "Coding Agents" })
        }
      />
      {globalToast && (
        <div className="fixed bottom-8 left-1/2 -translate-x-1/2 z-[9999] rounded-full bg-slate-900/90 backdrop-blur-md text-white px-5 py-2.5 text-sm font-medium shadow-2xl flex items-center gap-2.5 animate-in fade-in slide-in-from-bottom-4 duration-300 border border-slate-700/50">
          <CheckCircle2 className="h-4.5 w-4.5 text-emerald-400 shrink-0" />
          <span>{globalToast}</span>
        </div>
      )}
    </div>
  );
}
