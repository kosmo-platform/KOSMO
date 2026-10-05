import { Github, Loader2, CheckCircle2, AlertCircle, Unlink } from "lucide-react";
import { useGithubOAuth } from "@/hooks/use-github-oauth";
import { useTranslation } from "react-i18next";
import { GitHubDevicePrompt } from "./GitHubDevicePrompt";

export function GitHubOAuthCard() {
  const { t } = useTranslation();
  const {
    connect,
    cancel,
    authorization,
    disconnect,
    connecting,
    disconnecting,
    status,
    isConnected,
    isLoading,
    error,
  } = useGithubOAuth();

  return (
    <div className="rounded-xl border border-border bg-card p-5 shadow-sm transition">
      <div className="flex items-start justify-between gap-4 mb-4">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-lg bg-slate-900 text-white flex items-center justify-center">
            <Github className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h4 className="font-semibold text-foreground">GitHub</h4>
              {isConnected && (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 dark:bg-emerald-950/50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800">
                  <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                  {t("globalSettings.connected", "Conectado")}
                </span>
              )}
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              {t(
                "globalSettings.githubIntegrationSubtitle",
                "Integración OAuth 2.0 para repositorios y código generado.",
              )}
            </p>
          </div>
        </div>
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-xs text-muted-foreground py-2">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />
          {t("common.loading", "Comprobando estado de GitHub...")}
        </div>
      ) : isConnected ? (
        <div className="space-y-4">
          <div className="flex items-center justify-between rounded-lg bg-slate-50 dark:bg-slate-900/50 border border-border p-3">
            <div className="flex items-center gap-3">
              {status?.avatar_url ? (
                <img
                  src={status.avatar_url}
                  alt={status.username || "GitHub Avatar"}
                  className="h-9 w-9 rounded-full border border-border"
                />
              ) : (
                <div className="h-9 w-9 rounded-full bg-slate-200 dark:bg-slate-800 flex items-center justify-center">
                  <Github className="h-4 w-4 text-slate-500" />
                </div>
              )}
              <div>
                <p className="text-sm font-medium text-foreground">@{status?.username}</p>
                <p className="text-[11px] text-muted-foreground">
                  {t("globalSettings.oauthLinkedAccount", "Cuenta vinculada mediante OAuth")}
                </p>
              </div>
            </div>
            <button
              onClick={disconnect}
              disabled={disconnecting}
              className="inline-flex items-center gap-1.5 rounded-md border border-red-200 bg-red-50 dark:bg-red-950/30 px-3 py-1.5 text-xs font-medium text-red-600 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/50 disabled:opacity-50 transition"
            >
              {disconnecting ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Unlink className="h-3.5 w-3.5" />
              )}
              {t("globalSettings.disconnect", "Desconectar")}
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-xs text-muted-foreground leading-relaxed">
            {t(
              "globalSettings.githubOauthDescription",
              "Conecta GitHub, copia el código y autoriza KOSMO. Tus repositorios y el código generado se sincronizarán automáticamente.",
            )}
          </p>

          <div>
            <button
              id="github-settings-connect"
              onClick={connect}
              disabled={connecting}
              className="inline-flex items-center gap-2 rounded-md bg-slate-900 dark:bg-slate-100 px-4 py-2 text-xs font-semibold text-white dark:text-slate-900 shadow-sm hover:bg-slate-800 dark:hover:bg-white disabled:opacity-50 transition"
            >
              {connecting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  {t("globalSettings.authorizing", "Esperando autorización...")}
                </>
              ) : (
                <>
                  <Github className="h-3.5 w-3.5" />
                  {t("globalSettings.connectWithGithub", "Conectar con GitHub")}
                </>
              )}
            </button>
          </div>
          <GitHubDevicePrompt authorization={authorization} onCancel={cancel} />
        </div>
      )}

      {error && (
        <div className="mt-3 rounded-lg border border-red-200 bg-red-50 dark:bg-red-950/40 p-3 flex items-start gap-2">
          <AlertCircle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
          <p className="text-xs text-red-600 dark:text-red-400 flex-1">{error}</p>
        </div>
      )}
    </div>
  );
}
