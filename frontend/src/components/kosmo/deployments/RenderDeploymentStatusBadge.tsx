import { Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { DeploymentStatus } from "@/lib/api/api";

interface RenderDeploymentStatusBadgeProps {
  deployment: DeploymentStatus | null | undefined;
  showCreated?: boolean;
}

/**
 * Shared Render deployment status badge covering all backend-effective states:
 * `created`, `awaiting_blueprint`, `deploying`, `live`, and `failed`.
 */
export function RenderDeploymentStatusBadge({
  deployment,
  showCreated = false,
}: RenderDeploymentStatusBadgeProps) {
  const { t } = useTranslation();

  if (!deployment) return null;

  switch (deployment.status) {
    case "live":
      return (
        <span className="rounded-full bg-emerald-100 dark:bg-emerald-950/60 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
          {deployment.commit_sha ? t("renderDeployment.live") : t("renderDeployment.savedUrl")}
        </span>
      );
    case "awaiting_blueprint":
      return (
        <span className="rounded-full bg-amber-100 dark:bg-amber-950/60 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:text-amber-300">
          {t("codegen.renderPendingShort")}
        </span>
      );
    case "deploying":
      return (
        <span role="status" className="inline-flex items-center gap-1 text-xs text-violet-600">
          <Loader2 className="h-3 w-3 animate-spin" />
          {t("renderDeployment.deploying")}
        </span>
      );
    case "failed":
      return (
        <span className="rounded-full bg-rose-100 dark:bg-rose-950/60 px-2 py-0.5 text-[10px] font-bold text-rose-700 dark:text-rose-300">
          {t("renderDeployment.failed")}
        </span>
      );
    case "created":
      if (!showCreated) return null;
      return (
        <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:text-slate-300">
          {t("renderDeployment.created")}
        </span>
      );
  }
}
