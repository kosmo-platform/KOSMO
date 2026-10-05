import { useState, useEffect, useCallback, useRef } from "react";
import { useAuth } from "@/hooks/use-auth";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getGithubStatus,
  disconnectGithub,
  startGithubDeviceFlow,
  pollGithubDeviceFlow,
  cancelGithubDeviceFlow,
  type GithubDeviceAuthorization,
} from "@/lib/api/api";
import { ApiError } from "@/lib/api/transport";
import { useTranslation } from "react-i18next";

type ActiveFlow = {
  token: string;
  authorization?: GithubDeviceAuthorization;
  timer?: ReturnType<typeof setTimeout>;
};

export function useGithubOAuth() {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;
  const userId = session?.user?.id ?? null;
  const qc = useQueryClient();
  const active = useRef<ActiveFlow | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [authorization, setAuthorization] = useState<GithubDeviceAuthorization | null>(null);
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
    qc.invalidateQueries({ queryKey: ["project_github"] });
  }, [qc]);

  const stop = useCallback(() => {
    const flow = active.current;
    active.current = null;
    if (flow?.timer) clearTimeout(flow.timer);
    if (flow?.authorization) {
      // A completed, superseded or already cancelled session can return 404.
      void cancelGithubDeviceFlow(flow.token, flow.authorization.authorization_id).catch(() => {});
    }
  }, []);

  useEffect(() => {
    setAuthorization(null);
    setConnecting(false);
    setError(null);
    return stop;
  }, [userId, stop]);

  const cancel = useCallback(() => {
    stop();
    setAuthorization(null);
    setConnecting(false);
    setError(null);
  }, [stop]);

  const connect = useCallback(async () => {
    if (!token || active.current) return;
    setError(null);
    setConnecting(true);
    const flow: ActiveFlow = { token };
    active.current = flow;
    const finish = (message: string | null) => {
      if (active.current !== flow) return;
      stop();
      setAuthorization(null);
      setConnecting(false);
      setError(message);
    };
    try {
      const device = await startGithubDeviceFlow(token);
      flow.authorization = device;
      if (active.current !== flow) {
        void cancelGithubDeviceFlow(token, device.authorization_id).catch(() => {});
        return;
      }
      setAuthorization(device);
      const expiresAt = Date.now() + device.expires_in * 1000;
      let interval = device.interval;
      let failures = 0;
      const poll = async () => {
        if (active.current !== flow) return;
        if (Date.now() >= expiresAt) {
          finish(t("githubDevice.expired"));
          return;
        }
        try {
          const result = await pollGithubDeviceFlow(token, device.authorization_id);
          if (active.current !== flow) return;
          failures = 0;
          if (result.status === "authorized") {
            // The backend already consumed this authorization; no cancellation needed.
            active.current = null;
            setAuthorization(null);
            setConnecting(false);
            setError(null);
            invalidateAll();
            return;
          }
          if (result.status !== "pending") {
            finish(t(result.status === "denied" ? "githubDevice.denied" : "githubDevice.expired"));
            return;
          }
          interval = Math.max(5, result.interval);
        } catch (err: unknown) {
          if (active.current !== flow) return;
          if (err instanceof ApiError && err.status === 429) {
            interval = Math.max(interval, err.retryAfter ?? 30);
          } else if ((!(err instanceof ApiError) || err.status >= 500) && ++failures <= 3) {
            interval = Math.min(Math.max(interval * 2, 5), 60);
          } else {
            finish((err as Error).message || t("globalSettings.githubConnectError"));
            return;
          }
        }
        if (active.current === flow) flow.timer = setTimeout(() => void poll(), interval * 1000);
      };
      // No overlapping polls, including when the page is backgrounded.
      flow.timer = setTimeout(() => void poll(), interval * 1000);
    } catch (err: unknown) {
      const message = (err as Error).message || t("globalSettings.githubConnectError");
      finish(
        message.includes("github_oauth_not_configured")
          ? t("globalSettings.githubOauthNotConfigured")
          : message,
      );
    }
  }, [token, stop, invalidateAll, t]);

  const disconnect = useCallback(async () => {
    if (!token) return;
    cancel();
    setDisconnecting(true);
    try {
      await disconnectGithub(token);
      invalidateAll();
    } catch (err: unknown) {
      setError((err as Error).message || t("globalSettings.githubConnectError"));
    } finally {
      setDisconnecting(false);
    }
  }, [token, cancel, invalidateAll, t]);

  return {
    connect,
    cancel,
    disconnect,
    authorization,
    connecting,
    disconnecting,
    status,
    isConnected: !!status?.connected,
    isLoading,
    error,
    clearError: () => setError(null),
  };
}
