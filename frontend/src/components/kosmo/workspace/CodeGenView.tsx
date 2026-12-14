import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import {
  CheckCircle2,
  Terminal,
  Rocket,
  FileWarning,
  Loader2,
  ExternalLink,
  Sparkles,
  Cpu,
  ChevronDown,
  RefreshCw,
  Lock,
} from "lucide-react";
import { useCodeGen } from "@/hooks/use-codegen";
import { useCodegenSettings } from "@/hooks/use-codegen-settings";
import { useProjectGithub } from "@/hooks/use-project-github";
import { useDeployment } from "@/hooks/use-deployment";
import { useCodegenResult } from "@/hooks/use-codegen-result";
import { useAuth } from "@/hooks/use-auth";
import type { SpecCodegenEligibility } from "@/lib/api/api";
import { RenderDeploymentStatusBadge } from "@/components/kosmo/deployments/RenderDeploymentStatusBadge";

function summarizeCitizenWarnings(warnings: string[], t: TFunction): string[] {
  const summaries: string[] = [];
  for (const raw of warnings) {
    const text = String(raw || "");
    const lower = text.toLowerCase();
    let summary: string;
    if (
      lower.includes("e2e frontend") ||
      lower.includes("e2e failed") ||
      lower.includes("playwright") ||
      lower.includes("runner.mjs")
    ) {
      const flowMatch = text.match(/(?:Flujo|Flow)\s+'([^']+)'/i);
      const flow = flowMatch?.[1]?.trim();
      summary = flow
        ? t("codegen.warningSummary.e2eFlow", { flow })
        : t("codegen.warningSummary.e2eGeneric");
    } else if (
      lower.includes("pytest") ||
      lower.includes("ruff") ||
      lower.includes("import app") ||
      lower.includes("smoke backend")
    ) {
      summary = t("codegen.warningSummary.backend");
    } else if (
      lower.includes("test frontend") ||
      lower.includes("tsc frontend") ||
      lower.includes("eslint frontend") ||
      lower.includes("build frontend") ||
      lower.includes("prepare frontend")
    ) {
      summary = t("codegen.warningSummary.frontend");
    } else if (lower.includes("migrations ") || lower.includes("alembic")) {
      summary = t("codegen.warningSummary.database");
    } else if (
      lower.includes("trazabilidad") ||
      lower.includes("auditoria") ||
      lower.includes("req-")
    ) {
      summary = t("codegen.warningSummary.requirements");
    } else {
      summary = t("codegen.warningSummary.generic");
    }
    if (!summaries.includes(summary)) {
      summaries.push(summary);
    }
  }
  return summaries;
}

export function CodeGenView({
  projectId,
  specId,
  specName,
  displaySpecName,
  projectName,
  specEligibility,
  onRegenerateCode,
  onRetryGenerate,
  onNavigateToSpec,
  onGenerated,
  onOpenSettings,
  onOpenAgents,
  onOpenApiKeys,
  onOpenRepository,
}: {
  projectId: string;
  specId: string | null;
  specName: string | null;
  displaySpecName?: string | null;
  projectName?: string;
  specEligibility?: SpecCodegenEligibility | null;
  onRegenerateCode?: () => void;
  onRetryGenerate?: () => void;
  onNavigateToSpec?: (specId: string) => void;
  onGenerated?: () => void;
  onOpenSettings?: () => void;
  onOpenAgents?: () => void;
  onOpenApiKeys?: () => void;
  onOpenRepository?: () => void;
}) {
  const { t } = useTranslation();
  const {
    isGenerating,
    activeStepTitle,
    steps,
    currentStepIndex,
    status,
    repoUrl: runRepoUrl,
    commitSha: runCommitSha,
    warnings: runWarnings,
    lastError,
    lastErrorCode,
    openWidget,
    openDetailModal,
    resetState,
    projectId: runProjectId,
    specId: runSpecId,
    startGeneration,
    runs,
    selectedKey,
    selectRun,
  } = useCodeGen();

  // El registro es multi-run. Al ENTRAR a otro proyecto/spec seleccionamos su run;
  // no reaccionamos a cambios de `runs` para no anular el selector global del widget.
  useEffect(() => {
    const matches = runs.filter(
      (run) => run.projectId === projectId && (specId ? run.specId === specId : !run.specId),
    );
    const match = matches.find((run) => run.isGenerating) ?? matches[matches.length - 1];
    if (match && match.key !== selectedKey) selectRun(match.key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, specId]);
  const isThisProject = !runProjectId || runProjectId === projectId;
  const isThisSpec = runProjectId === projectId && (runSpecId ?? null) === (specId ?? null);
  const { user, session } = useAuth();
  const { data: storedResult } = useCodegenResult(
    projectId,
    specId,
    !(isGenerating && isThisProject),
    isThisSpec ? status : "idle",
  );
  const isPushFailed =
    (status === "error" && isThisSpec && lastErrorCode === "github_push_failed") ||
    storedResult?.status === "push_failed";
  const completed =
    !(isGenerating && isThisSpec) && (!!storedResult || (status === "completed" && isThisSpec));
  const commitSha = isThisSpec && status === "completed" ? runCommitSha : storedResult?.commit_sha;
  const repoUrl = isThisSpec && status === "completed" ? runRepoUrl : storedResult?.repo_url;
  const deliveryWarnings =
    (isThisSpec && runWarnings?.length ? runWarnings : null) ?? storedResult?.warnings ?? [];
  const activeStep = steps[currentStepIndex];
  const activeStepLabel = activeStep
    ? t(`codegen.stepLabels.${activeStep.id}`, activeStep.label)
    : activeStepTitle;

  const settings = useCodegenSettings();
  const {
    linked,
    patConfigured,
    isLoading: githubLoading,
    keysLoading,
  } = useProjectGithub(projectId);
  const {
    deployment,
    deployUrl,
    expectedUrls,
    openDeploy,
    confirmUrls,
    isOpening,
    isConfirming,
    confirmError,
    renderConnected,
    startRender,
    renderError,
  } = useDeployment(projectId);
  const [deployUrlInput, setDeployUrlInput] = useState("");

  useEffect(() => {
    if (expectedUrls.web && !deployUrlInput) {
      setDeployUrlInput(expectedUrls.web);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expectedUrls.web]);

  // GitHub es obligatorio según la política del sistema (CODEGEN_SYNC_GITHUB=true o retention=delete).
  // El banner SOLO se muestra cuando el vínculo y las keys ya se cargaron:
  // evita el flash de "no vinculado" mientras el front re-hidrata tras recargar.
  const githubRequired = settings.sync_github || settings.retention === "delete";
  const githubChecked = !githubLoading && !keysLoading;
  const githubMissing = githubRequired && githubChecked && (!patConfigured || !linked);

  const handleOpenDeploy = async () => {
    const knownUrl = deployUrl;
    try {
      const res = await openDeploy();
      const targetUrl = res?.deploy_url || knownUrl;
      if (targetUrl) {
        window.open(targetUrl, "_blank", "noopener,noreferrer");
      }
    } catch {
      if (knownUrl) {
        window.open(knownUrl, "_blank", "noopener,noreferrer");
      }
    }
  };

  const handleConfirmDeploy = () => {
    const web = deployUrlInput.trim();
    if (!web) return;
    const derivedApi =
      expectedUrls.api || (web.includes("-web.") ? web.replace("-web.", "-api.") : "");
    confirmUrls({ web, api: derivedApi });
  };

  const triggerGenerateFallback = (mode: "generate" | "regenerate") =>
    startGeneration({
      projectId,
      projectName: projectName ?? "",
      specId,
      specName,
      mode,
      userId: user?.id,
      token: session?.access_token,
      onDone: onGenerated,
    });

  const handleRegenerate = () => {
    if (onRegenerateCode) {
      onRegenerateCode();
    } else {
      triggerGenerateFallback("regenerate");
    }
  };

  const handleRetryFirstGenerate = () => {
    resetState();
    if (onRetryGenerate) {
      onRetryGenerate();
    } else {
      triggerGenerateFallback("generate");
    }
  };

  const handlePublish = () =>
    startGeneration({
      projectId,
      projectName: projectName ?? "",
      specId,
      specName,
      userId: user?.id,
      token: session?.access_token,
      publishOnly: true,
      onDone: onGenerated,
    });

  const showErrorBanner =
    !completed &&
    status === "error" &&
    isThisSpec &&
    !!lastError &&
    !isPushFailed &&
    !(
      !githubRequired &&
      (lastErrorCode === "github_repo_missing" || lastErrorCode === "github_not_linked")
    );
  const regenerationFailureCode =
    status === "error" && isThisSpec && !isPushFailed
      ? lastErrorCode
      : storedResult?.regeneration_status && storedResult.regeneration_status !== "running"
        ? storedResult.regeneration_status
        : null;
  const regenerationFailureDetail =
    (status === "error" && isThisSpec && !isPushFailed ? lastError : null) ??
    storedResult?.regeneration_error ??
    null;
  const showReadyState =
    !(isGenerating && isThisSpec) && !completed && !showErrorBanner && !githubMissing;

  return (
    <div className="rounded-2xl border border-border bg-card shadow-sm overflow-hidden space-y-6">
      {/* Top Header */}
      <div className="flex items-center justify-between border-b border-border px-6 py-4 bg-muted/20">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-100 dark:bg-violet-950/80 text-violet-600 dark:text-violet-400">
            <Terminal className="h-4 w-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-foreground">{t("codegen.viewTitle")}</h2>
              {isGenerating && isThisSpec && (
                <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 dark:bg-violet-950/80 px-2 py-0.5 text-[10px] font-semibold text-violet-700 dark:text-violet-300">
                  <Loader2 className="h-3 w-3 animate-spin" /> {t("status.in_progress")}
                </span>
              )}
            </div>
            {specName && (
              <p className="text-[11px] text-muted-foreground">
                {t("codegen.activeModule", { name: displaySpecName || specName })}
              </p>
            )}
          </div>
        </div>
      </div>

      <div className="px-6 pb-6 space-y-6">
        {/* Active Generation Live Status Banner (if generating in background) */}
        {isGenerating && isThisSpec && (
          <div className="rounded-2xl border border-violet-200 dark:border-violet-900/60 bg-violet-50/60 dark:bg-violet-950/30 p-5 space-y-3 shadow-sm animate-in fade-in">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <Loader2 className="h-4 w-4 text-violet-600 dark:text-violet-400 animate-spin" />
                <span className="text-xs font-bold text-violet-900 dark:text-violet-200">
                  {t("codegen.backgroundGeneration")}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={openWidget}
                  className="inline-flex items-center gap-1 text-xs font-medium text-violet-700 dark:text-violet-300 hover:underline cursor-pointer"
                >
                  {t("codegen.openWidget")}
                </button>
                <span className="text-violet-300">·</span>
                <button
                  onClick={openDetailModal}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-violet-800 dark:text-violet-200 hover:underline cursor-pointer"
                >
                  <Terminal className="h-3 w-3" /> {t("codegen.viewDetailedLogs")}
                </button>
              </div>
            </div>

            <div className="h-2 w-full rounded-full bg-violet-200/60 dark:bg-violet-900/40 overflow-hidden">
              <div className="h-full w-full animate-pulse bg-gradient-to-r from-violet-500 to-indigo-600 rounded-full" />
            </div>
            <p className="text-[11px] text-violet-700 dark:text-violet-300/90 font-mono truncate">
              {activeStepLabel || t("codegen.synthesizingStructure")}
            </p>
          </div>
        )}

        {/* Completed / Partial (Push Failed) Output Card */}
        {completed && (
          <div
            className={`rounded-2xl border p-5 shadow-sm space-y-4 ${
              isPushFailed
                ? "border-amber-300 dark:border-amber-800 bg-amber-50/60 dark:bg-amber-950/20"
                : "border-emerald-200 dark:border-emerald-900/60 bg-emerald-50/50 dark:bg-emerald-950/20"
            }`}
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-center gap-3">
                <div
                  className={`grid h-10 w-10 place-items-center rounded-xl ${
                    isPushFailed
                      ? "bg-amber-100 text-amber-700 dark:bg-amber-900 dark:text-amber-300"
                      : "bg-emerald-100 text-emerald-600 dark:bg-emerald-900 dark:text-emerald-300"
                  }`}
                >
                  {isPushFailed ? (
                    <FileWarning className="h-5 w-5" />
                  ) : (
                    <CheckCircle2 className="h-5 w-5" />
                  )}
                </div>
                <div>
                  <h3
                    className={`text-sm font-bold ${
                      isPushFailed
                        ? "text-amber-900 dark:text-amber-200"
                        : "text-emerald-900 dark:text-emerald-200"
                    }`}
                  >
                    {isPushFailed
                      ? t(
                          "codegen.pushFailedTitle",
                          "Código generado localmente, pero falló la subida a GitHub",
                        )
                      : t("codegen.successTitle")}
                  </h3>
                  <p
                    className={`text-xs mt-0.5 ${
                      isPushFailed
                        ? "text-amber-800 dark:text-amber-300"
                        : "text-emerald-700 dark:text-emerald-400"
                    }`}
                  >
                    {commitSha
                      ? t("codegen.commitSynced", { commit: commitSha.slice(0, 7) })
                      : isPushFailed
                        ? t(
                            "codegen.pushFailedSubtitle",
                            "El código se conserva en el servidor. Corrige la conexión o el repositorio y vuelve a publicar.",
                          )
                        : t("codegen.codeStoredOnServer")}
                  </p>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-3 border-t border-emerald-200/50">
              {repoUrl && commitSha && (
                <a
                  href={`${repoUrl.replace(/\/$/, "")}/commit/${commitSha}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-2xs hover:bg-indigo-700 transition-colors"
                >
                  <ExternalLink className="h-3.5 w-3.5" /> {t("codegen.viewCommitOnGithub")}
                </a>
              )}
              {selectedKey && (
                <button
                  onClick={openDetailModal}
                  className="inline-flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
                >
                  <Terminal className="h-3.5 w-3.5" /> {t("codegen.inspectTerminalAndFiles")}
                </button>
              )}
              <button
                id="codegen-regenerate-btn"
                onClick={handleRegenerate}
                disabled={isGenerating || !(specEligibility?.can_regenerate ?? false)}
                title={specEligibility?.blocked_message ?? t("codegen.noChangesToRegenerate")}
                className={`inline-flex items-center gap-2 rounded-xl border px-4 py-2 text-xs font-medium transition-colors ${
                  specEligibility?.can_regenerate && !isGenerating
                    ? "border-emerald-400 dark:border-emerald-700 bg-emerald-600 text-white hover:bg-emerald-700 cursor-pointer shadow-2xs"
                    : "border-border bg-muted/60 text-muted-foreground cursor-not-allowed opacity-65"
                }`}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {specEligibility?.can_regenerate
                  ? t("codegen.regenerateWithChanges")
                  : t("codegen.regenerateCode")}
              </button>
            </div>

            {/* Estado SSOT de regeneración y cambios pendientes */}
            {specEligibility && (
              <div
                className={`rounded-xl border px-3.5 py-2.5 text-[11px] flex flex-wrap items-center justify-between gap-2 ${
                  specEligibility.role === "implemented_superseded"
                    ? "border-amber-200 dark:border-amber-900/60 bg-amber-50/70 dark:bg-amber-950/20 text-amber-800 dark:text-amber-300"
                    : specEligibility.can_regenerate
                      ? "border-emerald-200 dark:border-emerald-900/60 bg-card text-emerald-800 dark:text-emerald-300"
                      : "border-border bg-card text-muted-foreground"
                }`}
              >
                <div className="flex items-center gap-2">
                  {specEligibility.role === "implemented_superseded" ? (
                    <Lock className="h-3.5 w-3.5 shrink-0" />
                  ) : null}
                  <span>
                    {specEligibility.role === "implemented_superseded"
                      ? t("codegen.supersededByFrontierHint", {
                          name: specEligibility.frontier_spec_name || "",
                        })
                      : specEligibility.can_regenerate
                        ? t("codegen.pendingChangedSpecsHint", {
                            specs: specEligibility.pending_changed_specs
                              .map((item) => item.name)
                              .join(", "),
                          })
                        : t("codegen.noChangesToRegenerate")}
                  </span>
                </div>
                {specEligibility.role === "implemented_superseded" &&
                  specEligibility.frontier_spec_id &&
                  onNavigateToSpec && (
                    <button
                      type="button"
                      onClick={() => onNavigateToSpec(specEligibility.frontier_spec_id!)}
                      className="font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      {t("codegen.goToFrontierSpec", {
                        name: specEligibility.frontier_spec_name || "",
                      })}
                    </button>
                  )}
              </div>
            )}

            {/* Aviso de último intento fallido de regeneración (conserva commit previo válido) */}
            {(regenerationFailureCode || regenerationFailureDetail) && (
              <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50/60 dark:bg-red-950/20 p-3 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-red-900 dark:text-red-200">
                    {t("codegen.regenerationAttemptFailed")}
                  </span>
                  {regenerationFailureCode === "insufficient_balance" && onOpenApiKeys && (
                    <button
                      type="button"
                      onClick={onOpenApiKeys}
                      className="text-[11px] font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                    >
                      {t("workspace.goToApiKeys")}
                    </button>
                  )}
                </div>
                <p className="text-[11px] text-red-800 dark:text-red-300">
                  {regenerationFailureCode
                    ? t(`codegen.errors.${regenerationFailureCode}`, {
                        defaultValue: regenerationFailureDetail || t("codegen.generationError"),
                      })
                    : regenerationFailureDetail}
                </p>
              </div>
            )}

            {/* Despliegue en Render */}
            <div className="rounded-xl border border-border bg-card p-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-foreground flex items-center gap-1.5">
                  <Rocket className="h-3.5 w-3.5 text-violet-500" /> {t("codegen.deployment")}
                </span>
                <RenderDeploymentStatusBadge deployment={deployment} />
              </div>

              {(deployment?.status === "live" ||
                (deployment?.status === "deploying" &&
                  (deployment.commit_sha || deployment.urls?.web))) && (
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-2">
                    {deployment.urls?.web && (
                      <a
                        href={deployment.urls.web}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 transition-colors"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        {deployment.status === "live"
                          ? t("codegen.openApp")
                          : t("renderDeployment.openPrevious")}
                      </a>
                    )}
                    {deployment.urls?.api && deployment.commit_sha && (
                      <a
                        href={deployment.urls.api}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold"
                      >
                        <ExternalLink className="h-3.5 w-3.5" /> {t("renderDeployment.openApi")}
                      </a>
                    )}
                  </div>
                  {deployment.commit_sha && (
                    <p className="text-xs text-muted-foreground">
                      {t("renderDeployment.liveCommit", {
                        commit: deployment.commit_sha.slice(0, 7),
                      })}
                    </p>
                  )}
                  {!deployment.warning && deployment.commit_sha && (
                    <p className="text-[11px] text-muted-foreground">
                      {t("codegen.autoDeployDescription")}
                    </p>
                  )}
                </div>
              )}

              {deployment?.dashboard_url && (
                <a
                  href={deployment.dashboard_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-xs font-medium text-violet-600"
                >
                  <ExternalLink className="h-3.5 w-3.5" /> {t("renderDeployment.dashboard")}
                </a>
              )}

              {renderConnected &&
                commitSha &&
                (!deployment ||
                  deployment.status === "created" ||
                  deployment.status === "failed") && (
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      onClick={() => startRender()}
                      disabled={isOpening}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      {isOpening ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Rocket className="h-3.5 w-3.5" />
                      )}
                      {t("codegen.deployOnRender")}
                    </button>
                    {(!deployment ||
                      deployment.status === "created" ||
                      deployment.status === "failed") && (
                      <button
                        onClick={handleOpenDeploy}
                        disabled={isOpening}
                        className="text-xs text-muted-foreground underline"
                      >
                        {t("renderDeployment.manual")}
                      </button>
                    )}
                  </div>
                )}

              {(renderError || deployment?.error) && (
                <p role="alert" className="text-xs text-destructive">
                  {renderError instanceof Error
                    ? renderError.message
                    : t(`backendErrors.${deployment?.error}`, {
                        defaultValue: t("renderDeployment.connectionError"),
                      })}
                </p>
              )}

              {deployment?.warning && (
                <p role="status" className="text-xs text-amber-700 dark:text-amber-400">
                  {t(`backendErrors.${deployment.warning}`)}
                </p>
              )}

              {(!renderConnected || deployment?.status === "awaiting_blueprint") &&
                (!deployment ||
                  deployment.status === "created" ||
                  deployment.status === "awaiting_blueprint" ||
                  (!renderConnected && deployment.status === "failed")) &&
                commitSha && (
                  <div className="space-y-2">
                    {(!deployment ||
                      deployment.status === "created" ||
                      (!renderConnected && deployment.status === "failed")) && (
                      <>
                        <p className="text-[11px] text-muted-foreground">
                          {t("codegen.firstDeployDescription")}
                        </p>
                        <button
                          onClick={handleOpenDeploy}
                          disabled={isOpening}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
                        >
                          {isOpening ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Rocket className="h-3.5 w-3.5" />
                          )}
                          {t("codegen.deployOnRender")}
                        </button>
                      </>
                    )}

                    {deployment?.status === "awaiting_blueprint" && (
                      <p className="text-[11px] text-muted-foreground">
                        {renderConnected
                          ? t("renderDeployment.waitingForServices")
                          : t("codegen.completeRenderWizard")}{" "}
                        {deployUrl && (
                          <a
                            href={deployUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-semibold text-indigo-600 dark:text-indigo-400 underline underline-offset-2"
                          >
                            {t("codegen.openWizardAgain")}
                          </a>
                        )}
                      </p>
                    )}

                    {!renderConnected && (
                      <div className="space-y-1.5 border-t border-border pt-2">
                        <p className="text-[11px] text-muted-foreground">
                          {t("renderDeployment.connectToTrack")}
                        </p>
                        <p className="text-[11px] text-muted-foreground">
                          {t("codegen.confirmDeployUrl")}
                        </p>
                        <div className="flex flex-wrap gap-2">
                          <input
                            value={deployUrlInput}
                            onChange={(e) => setDeployUrlInput(e.target.value)}
                            placeholder={expectedUrls.web || "https://tu-app.onrender.com"}
                            className="flex-1 min-w-52 rounded-lg border border-border bg-background px-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-violet-500/40"
                          />
                          <button
                            onClick={handleConfirmDeploy}
                            disabled={isConfirming || !deployUrlInput.trim()}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground hover:bg-secondary transition-colors disabled:opacity-50"
                          >
                            {isConfirming ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                            )}
                            {t("codegen.saveUrl")}
                          </button>
                        </div>
                        {confirmError && (
                          <p className="text-[11px] text-red-600 dark:text-red-400 break-words">
                            {String(
                              (confirmError as { message?: string })?.message || confirmError,
                            )}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                )}

              {deliveryWarnings.length > 0 && (
                <div className="rounded-lg border border-amber-200 dark:border-amber-900/50 bg-amber-50/70 dark:bg-amber-950/20 p-3 space-y-2">
                  <p className="text-[11px] font-semibold text-amber-900 dark:text-amber-200">
                    {t(
                      "codegen.deliveryWarningsTitle",
                      "Observaciones menores (tu app está lista para desplegar)",
                    )}
                  </p>
                  <ul className="space-y-1 text-[11px] text-amber-800 dark:text-amber-300 leading-relaxed">
                    {summarizeCitizenWarnings(deliveryWarnings, t).map((msg, idx) => (
                      <li key={idx} className="break-words">
                        • {msg}
                      </li>
                    ))}
                  </ul>
                  <details className="pt-1 border-t border-amber-200/70 dark:border-amber-900/40">
                    <summary className="cursor-pointer select-none text-[10px] font-medium text-amber-700 dark:text-amber-400 hover:underline">
                      {t("codegen.viewTechnicalDetails", "Ver detalle técnico")}
                    </summary>
                    <ul className="mt-1.5 space-y-1 text-[10px] text-amber-800/90 dark:text-amber-300/90 font-mono">
                      {deliveryWarnings.slice(0, 6).map((w, idx) => (
                        <li key={idx} className="break-words whitespace-pre-wrap">
                          • {w}
                        </li>
                      ))}
                    </ul>
                  </details>
                </div>
              )}

              {!commitSha && (
                <div className="space-y-2">
                  {isPushFailed && lastError && (
                    <div className="space-y-1.5">
                      <p className="text-[11px] text-red-700 dark:text-red-300 leading-relaxed break-words">
                        {t("codegen.errors.github_push_failed")}
                      </p>
                      <details className="text-[10px]">
                        <summary className="cursor-pointer select-none font-medium text-red-600 dark:text-red-400 hover:underline">
                          {t("codegen.viewTechnicalDetails", "Ver detalle técnico")}
                        </summary>
                        <p className="mt-1 text-red-700/90 dark:text-red-400/90 font-mono break-words">
                          {lastError}
                        </p>
                      </details>
                    </div>
                  )}
                  <p className="text-[11px] text-muted-foreground">
                    {t("codegen.publishBeforeDeploy")}
                  </p>
                  {githubChecked && !patConfigured && onOpenApiKeys && (
                    <button
                      id="codegen-connect-github"
                      onClick={onOpenApiKeys}
                      className="text-xs font-semibold text-indigo-600"
                    >
                      {t("globalSettings.connectWithGithub")}
                    </button>
                  )}
                  {githubChecked && patConfigured && !linked && onOpenRepository && (
                    <button
                      id="codegen-link-repository"
                      onClick={onOpenRepository}
                      className="text-xs font-semibold text-indigo-600"
                    >
                      {t("projectSettings.linkRepository")}
                    </button>
                  )}
                  <button
                    id="codegen-publish-existing"
                    onClick={handlePublish}
                    disabled={!githubChecked || !patConfigured || !linked || isGenerating}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {t("codegen.publishExisting")}
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Estado inicial listo para generar (orientado a citizen developer) */}
        {showReadyState && (
          <div className="rounded-2xl border border-border bg-muted/20 p-6 space-y-5">
            <div className="flex items-start gap-3.5">
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-violet-100 dark:bg-violet-950/80 text-violet-600 dark:text-violet-400">
                <Sparkles className="h-5 w-5" />
              </div>
              <div className="space-y-1">
                <h3 className="text-sm font-bold text-foreground">{t("codegen.readyTitle")}</h3>
                <p className="text-xs text-muted-foreground leading-relaxed max-w-2xl">
                  {displaySpecName || specName
                    ? t("codegen.readyDescription", { name: displaySpecName || specName })
                    : t("codegen.readyDescriptionDefault")}
                </p>
              </div>
            </div>

            {specEligibility?.blocked_reason === "pending_frontier_regeneration" && (
              <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/20 p-3.5 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs text-amber-900 dark:text-amber-200">
                  <Lock className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                  <span>{specEligibility.blocked_message}</span>
                </div>
                {specEligibility.frontier_spec_id && onNavigateToSpec && (
                  <button
                    type="button"
                    onClick={() => onNavigateToSpec(specEligibility.frontier_spec_id!)}
                    className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 cursor-pointer"
                  >
                    {t("codegen.goToFrontierSpec", {
                      name: specEligibility.frontier_spec_name || "",
                    })}
                  </button>
                )}
              </div>
            )}

            <div className="grid gap-3 md:grid-cols-3">
              {[1, 2, 3].map((step) => (
                <div key={step} className="rounded-xl border border-border bg-card p-3.5 space-y-1">
                  <div className="text-xs font-semibold text-foreground">
                    {t(`codegen.readyStep${step}Title`)}
                  </div>
                  <p className="text-[11px] text-muted-foreground leading-relaxed">
                    {t(`codegen.readyStep${step}Desc`)}
                  </p>
                </div>
              ))}
            </div>

            <details className="group border-t border-border/70 pt-4">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-2 select-none text-xs font-medium text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
                <span className="inline-flex items-center gap-2">
                  <Cpu className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />
                  <span className="font-semibold text-foreground">
                    {t("codegen.techStackTitle")}
                  </span>
                  <span className="text-[11px] text-muted-foreground">
                    · {t("codegen.techStackToggleHint")}
                  </span>
                </span>
                <ChevronDown className="h-3.5 w-3.5 shrink-0 transition-transform duration-200 group-open:rotate-180" />
              </summary>

              <div className="mt-3 space-y-3 rounded-xl border border-border bg-card p-4">
                <p className="text-[11px] text-muted-foreground leading-relaxed">
                  {t("codegen.techStackDesc")}
                </p>
                {specEligibility?.blocked_reason === "pending_frontier_regeneration" && (
                  <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50/70 dark:bg-amber-950/20 p-3.5 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs text-amber-900 dark:text-amber-200">
                      <Lock className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                      <span>{specEligibility.blocked_message}</span>
                    </div>
                    {specEligibility.frontier_spec_id && onNavigateToSpec && (
                      <button
                        type="button"
                        onClick={() => onNavigateToSpec(specEligibility.frontier_spec_id!)}
                        className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 cursor-pointer"
                      >
                        {t("codegen.goToFrontierSpec", {
                          name: specEligibility.frontier_spec_name || "",
                        })}
                      </button>
                    )}
                  </div>
                )}

                <div className="grid gap-3 md:grid-cols-3">
                  <div className="rounded-lg border border-border bg-muted/30 p-3">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                      {t("codegen.stackFrontend")}
                    </div>
                    <div className="mt-1 text-xs font-semibold text-foreground">
                      {settings.technology_stack?.frontend_runtime ||
                        "React 18 · Vite 5 · TypeScript · Tailwind 3"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-border bg-muted/30 p-3">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                      {t("codegen.stackBackend")}
                    </div>
                    <div className="mt-1 text-xs font-semibold text-foreground">
                      {settings.technology_stack?.backend_runtime ||
                        "FastAPI · Python 3.12 · SQLAlchemy 2.x"}
                    </div>
                  </div>
                  <div className="rounded-lg border border-border bg-muted/30 p-3">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                      {t("codegen.stackDatabase")}
                    </div>
                    <div className="mt-1 text-xs font-semibold text-foreground">
                      {settings.technology_stack?.database_runtime ||
                        t("codegen.stackDatabaseValue")}
                    </div>
                  </div>
                </div>
              </div>
            </details>
          </div>
        )}

        {/* Error banner (preflight o fallo del agente) */}
        {showErrorBanner && (
          <div className="rounded-2xl border border-red-200 dark:border-red-900/60 bg-red-50/60 dark:bg-red-950/20 p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <FileWarning className="h-4 w-4 text-red-600 dark:text-red-400" />
                <span className="text-xs font-bold text-red-900 dark:text-red-200">
                  {t("codegen.generationCouldNotRun")}
                </span>
              </div>
              <button
                onClick={resetState}
                className="text-xs text-muted-foreground hover:text-foreground cursor-pointer px-2 py-0.5 rounded hover:bg-red-100 dark:hover:bg-red-900/30"
                title={t("codegen.dismissError")}
              >
                {t("common.close")}
              </button>
            </div>
            <p className="text-xs text-red-800 dark:text-red-300 leading-relaxed break-words">
              {lastErrorCode
                ? t(`codegen.errors.${lastErrorCode}`, {
                    defaultValue: t("codegen.generationError"),
                  })
                : t("codegen.generationError")}
            </p>
            {lastError && (
              <details className="pt-1 border-t border-red-200/70 dark:border-red-900/40">
                <summary className="cursor-pointer select-none text-[10px] font-medium text-red-700 dark:text-red-400 hover:underline">
                  {t("codegen.viewTechnicalDetails", "Ver detalle técnico")}
                </summary>
                <p className="mt-1.5 text-[10px] text-red-700/90 dark:text-red-400/90 font-mono break-words whitespace-pre-wrap">
                  {lastError}
                </p>
              </details>
            )}
            <div className="flex flex-wrap gap-2">
              {lastErrorCode === "agent_code_not_configured" && onOpenAgents && (
                <button
                  onClick={onOpenAgents}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  {t("codegen.configureCodeAgent")}
                </button>
              )}
              {lastErrorCode === "llm_key_missing" && onOpenApiKeys && (
                <button
                  onClick={onOpenApiKeys}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  {t("workspace.goToApiKeys")}
                </button>
              )}
              {lastErrorCode === "github_repo_missing" && onOpenRepository && (
                <button
                  onClick={onOpenRepository}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  {t("projectSettings.linkRepository")}
                </button>
              )}
              {lastErrorCode === "github_not_linked" && onOpenApiKeys && (
                <button
                  onClick={onOpenApiKeys}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  {t("globalSettings.connectWithGithub")}
                </button>
              )}
              {lastErrorCode === "github_push_failed" && (
                <>
                  {!patConfigured && onOpenApiKeys && (
                    <button
                      onClick={onOpenApiKeys}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                    >
                      {t("globalSettings.connectWithGithub")}
                    </button>
                  )}
                  {onOpenRepository && (
                    <button
                      onClick={onOpenRepository}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
                    >
                      {t("codegen.reviewRepository")}
                    </button>
                  )}
                </>
              )}
              {lastErrorCode === "insufficient_balance" && (
                <>
                  {onOpenApiKeys && (
                    <button
                      onClick={onOpenApiKeys}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 cursor-pointer"
                    >
                      {t("workspace.goToApiKeys")}
                    </button>
                  )}
                  <button
                    onClick={handleRetryFirstGenerate}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 cursor-pointer"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> {t("codegen.retryGeneration")}
                  </button>
                </>
              )}
              {lastErrorCode !== "insufficient_balance" &&
                lastErrorCode !== "agent_code_not_configured" &&
                lastErrorCode !== "llm_key_missing" &&
                lastErrorCode !== "github_repo_missing" &&
                lastErrorCode !== "github_not_linked" &&
                lastErrorCode !== "github_push_failed" && (
                  <button
                    onClick={handleRetryFirstGenerate}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 cursor-pointer"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> {t("codegen.retryGeneration")}
                  </button>
                )}
              {onOpenSettings && (
                <button
                  onClick={onOpenSettings}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-card px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50"
                >
                  {t("sidebar.settings")}
                </button>
              )}
            </div>
          </div>
        )}

        {/* Advertencia de GitHub si falta configuración */}
        {githubMissing && (
          <div className="rounded-2xl border border-border bg-muted/20 p-5">
            <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 space-y-2">
              <div className="flex items-center gap-2">
                <FileWarning className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                <span className="text-xs font-bold text-amber-900 dark:text-amber-200">
                  {t("codegen.githubRequired")}
                </span>
              </div>
              <p className="text-[11px] text-amber-800 dark:text-amber-300">
                {!patConfigured
                  ? t("codegen.githubAccountNotConnected")
                  : t("codegen.repositoryNotLinked")}{" "}
                {t("codegen.generationRejectedUntilConfigured")}
              </p>
              <div className="flex flex-wrap gap-2">
                {!patConfigured && onOpenApiKeys && (
                  <button
                    onClick={onOpenApiKeys}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                  >
                    {t("globalSettings.connectWithGithub")}
                  </button>
                )}
                {!linked && onOpenRepository && (
                  <button
                    onClick={onOpenRepository}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                  >
                    {t("projectSettings.linkRepository")}
                  </button>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
