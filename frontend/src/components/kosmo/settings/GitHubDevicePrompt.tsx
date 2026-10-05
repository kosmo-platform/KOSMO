import { useState } from "react";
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
      <a
        id="github-device-open"
        href={authorization.verification_uri}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1 text-sm font-medium underline"
      >
        <ExternalLink className="h-3.5 w-3.5" />
        {t("githubDevice.open")}
      </a>
      <p className="mt-2 text-xs text-muted-foreground">
        {t("githubDevice.waiting", { minutes: Math.ceil(authorization.expires_in / 60) })}
      </p>
      <button id="github-device-cancel" onClick={onCancel} className="mt-3 text-xs underline">
        {t("githubDevice.cancel")}
      </button>
    </div>
  );
}
