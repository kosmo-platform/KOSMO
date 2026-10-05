import { useEffect, useRef, useState } from "react";
import { Copy, ExternalLink } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { GithubDeviceAuthorization } from "@/lib/api/api";

export function GitHubDevicePrompt({
  authorization,
  onCancel,
}: {
  authorization: GithubDeviceAuthorization | null;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const [blockedAuthorizationId, setBlockedAuthorizationId] = useState<string | null>(null);
  const popup = useRef<Window | null>(null);
  const authorizationId = authorization?.authorization_id;

  useEffect(() => {
    return () => {
      popup.current?.close();
      popup.current = null;
    };
  }, [authorizationId]);

  const openGithub = () => {
    if (!authorization) return;
    setBlockedAuthorizationId(null);
    if (popup.current && !popup.current.closed) {
      popup.current.focus();
      return;
    }
    const width = Math.min(620, window.screen.availWidth);
    const height = Math.min(760, window.screen.availHeight);
    const left = Math.round(window.screenX + Math.max(0, (window.outerWidth - width) / 2));
    const top = Math.round(window.screenY + Math.max(0, (window.outerHeight - height) / 2));
    // Open synchronously from the click, before any asynchronous work.
    const opened = window.open(
      "about:blank",
      "_blank",
      `popup=yes,width=${width},height=${height},left=${left},top=${top},resizable=yes,scrollbars=yes`,
    );
    if (!opened) {
      setBlockedAuthorizationId(authorization.authorization_id);
      return;
    }
    // Sever opener access before navigating to GitHub. Device Flow still uses polling.
    opened.opener = null;
    opened.location.replace(authorization.verification_uri);
    popup.current = opened;
    opened.focus();
  };

  if (!authorization) return null;
  return (
    <div
      className="mt-3 w-full rounded-lg border border-border bg-muted/40 p-4 text-left"
      aria-live="polite"
    >
      <p className="text-sm font-medium">{t("githubDevice.title")}</p>
      <p className="mt-1 text-xs text-muted-foreground">{t("githubDevice.instructions")}</p>
      <div className="my-3 flex flex-wrap items-center gap-3">
        <code className="select-all text-xl font-bold tracking-widest">
          {authorization.user_code}
        </code>
        <button
          id="github-device-copy"
          type="button"
          className="inline-flex items-center gap-1 text-xs underline"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(authorization.user_code);
              setCopied(true);
            } catch {
              setCopied(false);
            }
          }}
        >
          <Copy className="h-3 w-3" />
          {t(copied ? "githubDevice.copied" : "githubDevice.copy")}
        </button>
      </div>
      <button
        id="github-device-open"
        type="button"
        onClick={openGithub}
        className="inline-flex items-center gap-2 rounded-md bg-slate-900 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
      >
        <ExternalLink className="h-3.5 w-3.5" />
        {t("githubDevice.open")}
      </button>
      {blockedAuthorizationId === authorization.authorization_id && (
        <p role="alert" className="mt-2 text-xs text-destructive">
          {t("githubDevice.popupBlocked")}
        </p>
      )}
      <p className="mt-2 text-xs text-muted-foreground">
        {t("githubDevice.waiting", { minutes: Math.ceil(authorization.expires_in / 60) })}
      </p>
      <button
        id="github-device-cancel"
        type="button"
        onClick={onCancel}
        className="mt-3 text-xs underline"
      >
        {t("githubDevice.cancel")}
      </button>
    </div>
  );
}
