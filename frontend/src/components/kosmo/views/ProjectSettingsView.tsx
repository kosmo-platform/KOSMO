import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Github, Loader2, AlertTriangle, GitBranch } from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { useProjectGithub } from "@/hooks/use-project-github";
import { GitHubDevicePrompt } from "@/components/kosmo/settings/GitHubDevicePrompt";
import { useGithubOAuth } from "@/hooks/use-github-oauth";
import { useAgentPrefs, useProjectAgents } from "@/hooks/use-agents";
import { useProjectById } from "@/hooks/use-project";
import { Card, Badge, InnerSidebar, inputCls } from "@/components/kosmo/common";
import { useTranslation } from "react-i18next";
import { CodingAgentsTab, ProjectMonitoring } from "@/components/kosmo/agents";
import { ProjectGeneralTab } from "@/components/kosmo/settings/ProjectGeneralTab";
import { StandardsTab } from "@/components/kosmo/settings/StandardsTab";
import { ProjectDangerZone } from "@/components/kosmo/modals/ProjectDangerZone";

export function ProjectSettings({
  projectId,
  tab,
  onTab,
  onOpenApiKeys,
  onOpenIntegrations,
  onDeleted,
}: {
  projectId: string;
  tab: string;
  onTab: (t: string) => void;
  onOpenApiKeys: () => void;
  onOpenIntegrations?: () => void;
  onDeleted: (projectName: string) => void;
}) {
  const { t } = useTranslation();
  const tabKeys = [
    "General",
    "Constitution",
    "Repository",
    "Coding Agents",
    "Monitoring",
    "Danger Zone",
  ];
  const tabLabels: Record<string, string> = {
    General: t("projectSettings.tabGeneral", "General"),
    Constitution: t("projectSettings.tabConstitution", "Constitution"),
    Repository: t("projectSettings.tabRepository", "Repository"),
    "Coding Agents": t("projectSettings.tabCodingAgents", "Coding Agents"),
    Monitoring: t("projectSettings.tabMonitoring", "Monitoring"),
    "Danger Zone": t("projectSettings.tabDangerZone", "Danger Zone"),
  };
  const project = useProjectById(projectId);
  const [agents, setAgents] = useProjectAgents(projectId);
  return (
    <div className="flex h-full">
      <InnerSidebar
        title={`${project.name} · ${t("projectSettings.title", "Settings")}`}
        tabs={tabKeys}
        active={tab}
        onSelect={onTab}
        tabLabels={tabLabels}
      />
      <div className="flex-1 overflow-y-auto px-10 py-8">
        {tab !== "Coding Agents" && (
          <>
            <h1 className="text-2xl font-semibold tracking-tight">{tabLabels[tab] || tab}</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("projectSettings.subtitle", "Project-scoped configuration for {{name}}.", {
                name: project.name,
              })}
            </p>
          </>
        )}
        <div className={tab === "Coding Agents" ? "" : "mt-8"}>
          {tab === "General" && <ProjectGeneralTab projectId={projectId} />}
          {tab === "Constitution" && <StandardsTab projectId={projectId} />}
          {tab === "Repository" && (
            <RepositoryTab
              projectId={projectId}
              onOpenIntegrations={onOpenIntegrations || onOpenApiKeys}
            />
          )}
          {tab === "Coding Agents" && (
            <CodingAgentsTab
              agents={agents}
              setAgents={setAgents}
              scope="project"
              scopeId={projectId}
              onOpenApiKeys={onOpenApiKeys}
            />
          )}
          {tab === "Monitoring" && <ProjectMonitoring projectId={projectId} agents={agents} />}
          {tab === "Danger Zone" && (
            <ProjectDangerZone projectId={projectId} onDeleted={onDeleted} />
          )}
        </div>
      </div>
    </div>
  );
}

const REPO_NAME_REGEX = /^[A-Za-z0-9._-]+$/;

export function RepositoryTab({
  projectId,
  onOpenIntegrations,
}: {
  projectId: string;
  onOpenIntegrations: () => void;
}) {
  useQueryClient();
  const { t } = useTranslation();
  const {
    linked,
    repoName,
    branch,
    githubConnected,
    githubUsername,
    unlinkRepo,
    setBranch,
    createAndLinkRepo,
  } = useProjectGithub(projectId);
  const {
    connect: connectGithub,
    cancel: cancelGithubConnection,
    authorization: githubAuthorization,
    connecting: connectingGithub,
    error: oauthError,
  } = useGithubOAuth();
  const projectName = useProjectById(projectId).name;
  const [error, setError] = useState<string | null>(null);
  const [newRepoName, setNewRepoName] = useState("");
  const [newRepoDesc, setNewRepoDesc] = useState("");
  const [creating, setCreating] = useState(false);

  const trimmedRepoName = newRepoName.trim();
  const invalidRepoName = trimmedRepoName.length > 0 && !REPO_NAME_REGEX.test(trimmedRepoName);

  const handleCreate = async () => {
    if (!trimmedRepoName || invalidRepoName || creating) return;
    setCreating(true);
    setError(null);
    try {
      await createAndLinkRepo({ name: trimmedRepoName, description: newRepoDesc.trim() });
      setNewRepoName("");
      setNewRepoDesc("");
    } catch (e) {
      setError(
        (e as Error)?.message ||
          t("projectSettings.errorCreatingRepo", "Error creating repository"),
      );
    } finally {
      setCreating(false);
    }
  };

  if (!githubConnected) {
    return (
      <Card>
        <div className="flex items-center gap-2">
          <GitBranch className="h-4 w-4 text-muted-foreground" />
          <h3 className="font-semibold">
            {t("projectSettings.projectRepoTitle", "Repositorio de Código del Proyecto")}
          </h3>
        </div>
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/40 p-4">
          <div className="flex items-center gap-1.5 text-amber-800 dark:text-amber-200 text-sm font-medium">
            <AlertTriangle className="h-4 w-4" />
            {t("projectSettings.githubAuthRequired", "Conexión con GitHub requerida")}
          </div>
          <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
            {t(
              "projectSettings.githubAuthRequiredDesc",
              "Para asignar o crear un repositorio para este proyecto, primero debes autorizar tu cuenta de GitHub en KOSMO.",
            )}
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button
              id="github-project-connect"
              onClick={connectGithub}
              disabled={connectingGithub}
              className="inline-flex items-center gap-2 rounded-md bg-slate-900 dark:bg-slate-100 px-3.5 py-2 text-sm font-semibold text-white dark:text-slate-900 shadow-sm hover:bg-slate-800 dark:hover:bg-white disabled:opacity-50 transition"
            >
              {connectingGithub ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>{t("globalSettings.authorizing")}</span>
                </>
              ) : (
                <>
                  <Github className="h-4 w-4" />
                  <span>
                    {t("projectSettings.authorizeGithubAccount", "Autorizar cuenta de GitHub")}
                  </span>
                </>
              )}
            </button>
            <button
              onClick={onOpenIntegrations}
              className="text-xs text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200 underline"
            >
              {t("projectSettings.goToApiKeys", "Ir a Integraciones")}
            </button>
          </div>
          <GitHubDevicePrompt
            authorization={githubAuthorization}
            onCancel={cancelGithubConnection}
          />
          {oauthError && (
            <p className="mt-2 text-xs text-red-600 dark:text-red-400">{oauthError}</p>
          )}
        </div>
      </Card>
    );
  }

  return (
    <Card>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <GitBranch className="h-4 w-4 text-muted-foreground" />
          <h3 className="font-semibold">
            {t("projectSettings.projectRepoTitle", "Repositorio de Código del Proyecto")}
          </h3>
        </div>
        {linked ? (
          <Badge tone="green">{t("projectSettings.repoAssigned", "Repositorio Asignado")}</Badge>
        ) : (
          <Badge tone="slate">
            {t("projectSettings.noRepoAssigned", "Sin repositorio asignado")}
          </Badge>
        )}
      </div>

      {/* Account indicator badge/pill */}
      <div className="mt-3.5 inline-flex items-center gap-2 rounded-md bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/60 px-2.5 py-1 text-xs text-emerald-800 dark:text-emerald-300">
        <span className="relative flex h-2 w-2">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
          <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
        </span>
        <Github className="h-3.5 w-3.5" />
        <span className="font-medium">
          {githubUsername
            ? t("projectSettings.connectedAccount", {
                username: githubUsername,
                defaultValue: `Cuenta de GitHub activa: @${githubUsername}`,
              })
            : t("projectSettings.connectedAccountGeneric", "Cuenta de GitHub activa y autorizada")}
        </span>
      </div>

      {linked ? (
        <div className="mt-4">
          <div className="flex items-center gap-3 rounded-lg border border-border bg-slate-50 p-3">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-slate-900 text-white">
              <Github className="h-4 w-4" />
            </div>
            <div className="flex-1">
              <div className="text-sm font-medium">{repoName}</div>
              <span className="text-[11px] font-mono text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                {branch}
              </span>
            </div>
            <a
              href={`https://github.com/${repoName}`}
              target="_blank"
              rel="noreferrer"
              className="text-xs text-indigo-600 hover:text-indigo-700 font-medium"
            >
              {t("common.open", "Open")}
            </a>
          </div>
          <div className="mt-4">
            <label className="text-xs font-medium text-slate-600">
              {t("projectSettings.defaultBranch", "Default branch")}
            </label>
            <select
              value={branch}
              onChange={(e) => setBranch(e.target.value)}
              className="mt-1 w-full rounded-md border border-border px-3 py-2 text-sm bg-card"
            >
              <option>main</option>
            </select>
          </div>
          <div className="mt-5 flex justify-end">
            <button
              onClick={() => unlinkRepo().catch((e) => setError((e as Error)?.message))}
              className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2 text-sm font-medium text-red-700 hover:bg-red-100"
            >
              {t("projectSettings.unlinkRepository", "Unlink repository")}
            </button>
          </div>
        </div>
      ) : (
        <>
          <p className="mt-2 text-sm text-muted-foreground leading-relaxed">
            {t(
              "projectSettings.createRepoIntro",
              "Tu cuenta de GitHub está conectada. Crea un repositorio privado nuevo para sincronizar el código y las especificaciones de este proyecto.",
            )}
          </p>

          <div className="mt-5 space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1.5">
                {t("projectSettings.repoName", "Repository name")} *
              </label>
              <input
                type="text"
                value={newRepoName}
                onChange={(e) => {
                  setNewRepoName(e.target.value);
                  setError(null);
                }}
                placeholder={projectName.toLowerCase().replace(/[^a-z0-9-_]/g, "-")}
                className={inputCls}
              />
              {invalidRepoName && (
                <p className="mt-1 text-xs text-rose-600">
                  {t(
                    "projectSettings.invalidRepoName",
                    "Solo se permiten letras, números, puntos, guiones y guiones bajos (sin espacios ni '/').",
                  )}
                </p>
              )}
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1.5">
                {t("projectSettings.repoCreateDesc", "Description")}
              </label>
              <textarea
                value={newRepoDesc}
                onChange={(e) => setNewRepoDesc(e.target.value)}
                rows={2}
                className={inputCls}
              />
            </div>
            <p className="text-xs text-slate-400">
              {t("projectSettings.privateRepository", "The repository will be created as private.")}
            </p>
            <div className="flex justify-end">
              <button
                onClick={handleCreate}
                disabled={creating || !trimmedRepoName || invalidRepoName}
                className="rounded-md bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {creating
                  ? t("projectSettings.creatingRepository", "Creating...")
                  : t("projectSettings.createRepoOnGithub", "Crear un nuevo repositorio en GitHub")}
              </button>
            </div>
          </div>
        </>
      )}

      {error && (
        <p className="mt-3 text-xs text-red-600 bg-red-50 border border-red-200 p-2.5 rounded-md">
          {error}
        </p>
      )}
    </Card>
  );
}
