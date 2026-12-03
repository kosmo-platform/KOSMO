import { useState, type ReactNode } from "react";
import {
  Languages,
  Network,
  ArrowRight,
  Check,
  Loader2,
  AlertCircle,
  RotateCcw,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import type { AgentSpec, ApiKeys } from "@/lib/types";
import { useTranslatorConfig } from "@/hooks/use-translator-config";
import { useApiKeys } from "@/hooks/use-api-keys";
import { AgentConfigCard } from "./AgentConfigCard";
import { PhaseNodeCard } from "./PhaseNodeCard";

export function TranslatorConfigCard({
  projectId,
  onOpenApiKeys,
  children,
}: {
  projectId?: string;
  onOpenApiKeys: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const config = useTranslatorConfig(projectId);
  const { keys } = useApiKeys();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<AgentSpec>({
    provider: "" as AgentSpec["provider"],
    model: "",
  });
  const selected = config.data;
  const configured = !!selected?.provider && !!selected?.model && !!keys[selected.provider];
  function change(patch: Partial<AgentSpec>) {
    const next = { ...draft, ...patch };
    setDraft(next);
    config.save.mutate(next);
  }
  return (
    <>
      <section
        className="rounded-2xl border border-border bg-slate-50/60 dark:bg-slate-900/30 overflow-hidden"
        aria-label={t("translation.agentTitle")}
      >
        <div className="flex items-center gap-2 border-b border-border/70 px-5 py-3 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
          <Network className="h-3.5 w-3.5" />
          {t("translation.supportAgents")}
        </div>
        <div
          className="space-y-5 p-5"
          style={{
            backgroundImage: "radial-gradient(var(--color-border, #dce1ea) 1px, transparent 1px)",
            backgroundSize: "18px 18px",
          }}
        >
          <div className="grid gap-5 sm:grid-cols-[minmax(210px,300px)_1fr] sm:items-center">
            <PhaseNodeCard
              phaseKey="translator"
              title={t("translation.agentTitle")}
              subtitle={selected?.model || t("translation.selectModel")}
              icon={Languages}
              status={configured ? "configured" : selected?.provider ? "partial" : "pending"}
              statusLabel={t(
                configured
                  ? "globalSettings.configured"
                  : selected?.provider
                    ? "globalSettings.inProgress"
                    : "globalSettings.pending",
              )}
              isSelected={open}
              onClick={() => {
                setDraft({
                  provider: selected?.provider || ("" as AgentSpec["provider"]),
                  model: selected?.model || "",
                });
                config.save.reset();
                setOpen(true);
              }}
              theme={{
                iconBgIdle: "bg-violet-100 text-violet-600 dark:bg-violet-950 dark:text-violet-300",
                iconBgActive: "bg-violet-600 text-white",
              }}
            />
            <div className="flex items-start gap-3 min-w-0">
              <ArrowRight className="hidden sm:block h-4 w-4 mt-1 text-violet-400 shrink-0" />
              <div>
                <p className="text-xs leading-relaxed text-muted-foreground">
                  {t("translation.canvasDescription")}
                </p>
                <p className="mt-1.5 text-[11px] font-medium text-violet-600 dark:text-violet-400">
                  {t(`translation.configSource.${selected?.source ?? "none"}`)}
                </p>
              </div>
            </div>
          </div>
          {children && <div className="border-t border-border/60 pt-5">{children}</div>}
        </div>
        {(config.isError || config.save.isError) && (
          <p role="alert" className="px-5 pb-4 text-xs text-rose-600">
            {t("translation.configError")}
          </p>
        )}
      </section>
      {open && (
        <TranslatorAgentDialog
          draft={draft}
          keys={keys}
          projectId={projectId}
          source={selected?.source ?? "none"}
          saving={config.save.isPending}
          failed={config.save.isError}
          saved={config.save.isSuccess}
          onChange={change}
          onRetry={() => config.save.mutate(draft)}
          onOpenApiKeys={() => {
            setOpen(false);
            onOpenApiKeys();
          }}
          onClose={() => setOpen(false)}
          onInherit={async () => {
            try {
              await config.save.mutateAsync({ provider: "" as AgentSpec["provider"], model: "" });
              const latest = await config.refetch();
              if (latest.data)
                setDraft({ provider: latest.data.provider, model: latest.data.model });
            } catch {
              /* The mutation retains a visible error and retry. */
            }
          }}
        />
      )}
    </>
  );
}

export function TranslatorAgentDialog({
  draft,
  keys,
  projectId,
  source,
  saving,
  failed,
  saved,
  onChange,
  onRetry,
  onOpenApiKeys,
  onClose,
  onInherit,
}: {
  draft: AgentSpec;
  keys: ApiKeys;
  projectId?: string;
  source: string;
  saving: boolean;
  failed: boolean;
  saved: boolean;
  onChange: (patch: Partial<AgentSpec>) => void;
  onRetry: () => void;
  onOpenApiKeys: () => void;
  onClose: () => void;
  onInherit: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div
      className="fixed inset-0 z-[10000] flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-sm animate-in fade-in duration-200"
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
    >
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="translator-config-title"
        className="relative w-full max-w-xl rounded-3xl border border-border/90 bg-card shadow-2xl overflow-visible animate-in zoom-in-95 duration-200"
      >
        <header className="rounded-t-3xl px-6 pt-5 pb-4 border-b border-border/80 bg-slate-50/60 dark:bg-slate-900/40">
          <div className="flex justify-between items-center gap-3">
            <span className="text-[11px] font-bold uppercase tracking-wider text-violet-600 dark:text-violet-400">
              {t("translation.agentConfiguration")}
            </span>
            <button
              type="button"
              autoFocus
              aria-label={t("common.close")}
              onClick={onClose}
              className="grid h-8 w-8 place-items-center rounded-xl hover:bg-muted text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/50"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="flex gap-3 mt-2 items-center">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-violet-100 text-violet-600 dark:bg-violet-950 dark:text-violet-300 border border-violet-200/70 dark:border-violet-800">
              <Languages className="h-5 w-5" />
            </span>
            <div>
              <h2 id="translator-config-title" className="text-xl font-bold tracking-tight">
                {t("translation.agentTitle")}
              </h2>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {t(`translation.configSource.${source}`)}
              </p>
            </div>
          </div>
        </header>
        <div className="p-6 space-y-4">
          <AgentConfigCard
            roleTitle={t("translation.agentTitle")}
            roleIcon={Languages}
            description={t("translation.agentDescription")}
            spec={draft}
            keys={keys}
            onChange={onChange}
            onOpenApiKeys={onOpenApiKeys}
          />
          <div className="rounded-xl border border-violet-100 dark:border-violet-900 bg-violet-50/50 dark:bg-violet-950/20 px-3.5 py-3 text-xs text-muted-foreground leading-relaxed">
            {t("translation.configHint")}
          </div>
          {failed && (
            <div
              role="alert"
              className="flex gap-2 items-start rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-3 text-xs text-rose-700 dark:text-rose-300"
            >
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span className="flex-1">{t("translation.configError")}</span>
              <button onClick={onRetry} className="font-semibold underline">
                {t("translation.retry")}
              </button>
            </div>
          )}
        </div>
        <footer className="rounded-b-3xl flex flex-wrap items-center justify-between gap-3 border-t px-6 py-4 bg-slate-50/50 dark:bg-slate-900/30">
          <p role="status" className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            {saving ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-violet-600" />
            ) : saved && !failed ? (
              <Check className="h-3.5 w-3.5 text-emerald-600" />
            ) : null}
            {t(
              saving
                ? "translation.autoSaving"
                : saved && !failed
                  ? "translation.autoSaved"
                  : "translation.autoSaveHint",
            )}
          </p>
          {projectId && (
            <button
              id="inherit-translator-agent"
              type="button"
              onClick={onInherit}
              disabled={saving}
              className="flex items-center gap-1.5 text-xs font-semibold text-violet-600 dark:text-violet-400 disabled:opacity-40"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {t("translation.inherit")}
            </button>
          )}
        </footer>
      </section>
    </div>
  );
}
