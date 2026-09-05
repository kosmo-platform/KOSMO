import { useState, useEffect, useCallback } from "react";
import { useAuth } from "@/hooks/use-auth";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getGithubStatus, getGithubOAuthUrl, disconnectGithub } from "@/lib/api/api";
import { useTranslation } from "react-i18next";

export function useGithubOAuth(projectId?: string) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const qc = useQueryClient();

  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: status, isLoading } = useQuery({
    queryKey: ["github_status"],
    enabled: !!token,
    staleTime: 30_000,
    queryFn: () => getGithubStatus(token!),
  });

  const invalidateAll = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["github_status"] });
    qc.invalidateQueries({ queryKey: ["api_keys"] });
    if (projectId) {
      qc.invalidateQueries({ queryKey: ["project_github", projectId] });
    }
  }, [qc, projectId]);

  // Listen to postMessage from the OAuth callback popup
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (event.data?.type === "KOSMO_GITHUB_OAUTH_SUCCESS") {
        setConnecting(false);
        setError(null);
        invalidateAll();
      } else if (event.data?.type === "KOSMO_GITHUB_OAUTH_ERROR") {
        setConnecting(false);
        setError(
          event.data.error ||
            t("globalSettings.githubConnectError", "Error al conectar con GitHub"),
        );
      }
    };

    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [invalidateAll, t]);

  const connect = useCallback(async () => {
    if (!token) return;
    setError(null);
    setConnecting(true);

    try {
      const res = await getGithubOAuthUrl(token);
      const width = 600;
      const height = 700;
      const left = window.screenX + (window.outerWidth - width) / 2;
      const top = window.screenY + (window.outerHeight - height) / 2;

      const popup = window.open(
        res.url,
        "github_oauth",
        `width=${width},height=${height},left=${left},top=${top},scrollbars=yes,status=yes`,
      );

      if (!popup) {
        setConnecting(false);
        setError(
          t(
            "globalSettings.popupBlocked",
            "El navegador bloqueó la ventana emergente. Por favor permítela.",
          ),
        );
        return;
      }

      // Check if popup was closed manually
      const timer = setInterval(() => {
        if (popup.closed) {
          clearInterval(timer);
          setConnecting(false);
          invalidateAll();
        }
      }, 800);
    } catch (err: unknown) {
      setConnecting(false);
      const msg = (err as Error)?.message || "Error obteniendo URL de autorización";
      if (msg.includes("github_oauth_not_configured")) {
        setError(
          t(
            "globalSettings.githubOauthNotConfigured",
            "GitHub OAuth no está configurado en el servidor. Configura GITHUB_CLIENT_ID y GITHUB_CLIENT_SECRET en backend/.env.",
          ),
        );
      } else {
        setError(msg);
      }
    }
  }, [token, invalidateAll, t]);

  const disconnect = useCallback(async () => {
    if (!token) return;
    setDisconnecting(true);
    setError(null);
    try {
      await disconnectGithub(token);
      invalidateAll();
    } catch (err: unknown) {
      setError((err as Error)?.message || "Error al desconectar GitHub");
    } finally {
      setDisconnecting(false);
    }
  }, [token, invalidateAll]);

  return {
    connect,
    disconnect,
    connecting,
    disconnecting,
    status,
    isConnected: !!status?.connected,
    isLoading,
    error,
    clearError: () => setError(null),
  };
}
