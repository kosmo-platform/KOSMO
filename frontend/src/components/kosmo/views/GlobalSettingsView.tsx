import { useAgentPrefs } from "@/hooks/use-agents";

import { InnerSidebar } from "@/components/kosmo/common";
import { useTranslation } from "react-i18next";

import { CodingAgentsTab } from "@/components/kosmo/agents";
import { GlobalMonitoringTab } from "@/components/kosmo/agents/GlobalMonitoringTab";
import { ApiKeysTab } from "@/components/kosmo/settings/ApiKeysTab";
import { GitHubOAuthCard } from "@/components/kosmo/settings/GitHubOAuthCard";
import { RenderConnectionCard } from "@/components/kosmo/settings/RenderConnectionCard";
import { WorkspaceGeneralTab } from "@/components/kosmo/settings/WorkspaceGeneralTab";

export function GlobalSettings({
  tab,
  onTab,
  onOpenApiKeys,
}: {
  tab: string;
  onTab: (t: string) => void;
  onOpenApiKeys: () => void;
}) {
  const { t } = useTranslation();
  const tabKeys = ["General", "API Keys", "Coding Agents", "Integrations", "Global Monitoring"];
  const tabLabels: Record<string, string> = {
    General: t("globalSettings.tabGeneral", "General"),
    "API Keys": t("globalSettings.tabApiKeys", "API Keys"),
    "Coding Agents": t("globalSettings.tabCodingAgents", "Coding Agents"),
    Integrations: t("globalSettings.tabIntegrations", "Integrations"),
    "Global Monitoring": t("globalSettings.tabMonitoring", "Global Monitoring"),
  };
  const activeTab = tabKeys.includes(tab) ? tab : "General";
  const [prefs, setPrefs] = useAgentPrefs();
  return (
    <div className="flex h-full">
      <InnerSidebar
        title={t("globalSettings.title", "Workspace Settings")}
        tabs={tabKeys}
        active={activeTab}
        onSelect={onTab}
        tabLabels={tabLabels}
      />
      <div className="flex-1 overflow-y-auto px-10 py-8">
        {activeTab !== "Coding Agents" && (
          <>
            <h1 className="text-2xl font-semibold tracking-tight">
              {tabLabels[activeTab] || activeTab}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("globalSettings.subtitle", "Manage settings across your entire KOSMO workspace.")}
            </p>
          </>
        )}
        <div className={activeTab === "Coding Agents" ? "" : "mt-8"}>
          {activeTab === "Global Monitoring" && <GlobalMonitoringTab />}
          {activeTab === "Integrations" && <Integrations />}
          {activeTab === "API Keys" && <ApiKeysTab />}
          {activeTab === "Coding Agents" && (
            <CodingAgentsTab
              agents={prefs}
              setAgents={setPrefs}
              scope="global"
              scopeId="global"
              onOpenApiKeys={onOpenApiKeys}
            />
          )}
          {activeTab === "General" && <WorkspaceGeneralTab />}
        </div>
      </div>
    </div>
  );
}

function Integrations() {
  return (
    <div className="max-w-2xl space-y-4">
      <GitHubOAuthCard />
      <RenderConnectionCard />
    </div>
  );
}

/* ============== PROJECT SETTINGS ============== */
