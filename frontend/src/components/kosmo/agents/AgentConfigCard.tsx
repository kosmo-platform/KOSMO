import type { LucideIcon } from "lucide-react";
import { AlertCircle, ExternalLink, ChevronDown } from "lucide-react";
import type { AgentSpec, ApiKeys, ProviderKey } from "@/lib/types";
import {
  useProviderCatalog,
  getModelProviderKeys,
  catalogEntryForSlot,
  isCatalogModelUnavailable,
} from "@/hooks/use-provider-catalog";
import { ProviderIcon } from "./ProviderIcons";
import { useTranslation } from "react-i18next";
import { ModelSelector } from "./ModelSelector";

export function DeprecatedModelNotice({
  providerLabel,
  model,
}: {
  providerLabel: string;
  model: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="mt-2 flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50/80 dark:border-amber-800/60 dark:bg-amber-950/40 p-2 text-[11px] text-amber-800 dark:text-amber-200">
      <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
      <span>
        {t("agentCard.deprecatedModelNotice", {
          model,
          provider: providerLabel,
        })}
      </span>
    </div>
  );
}

interface AgentConfigCardProps {
  roleTitle: string;
  roleIcon: LucideIcon;
  iconBgColor?: string;
  description: string;
  spec?: AgentSpec;
  keys: ApiKeys;
  filterOpenCode?: boolean;
  onChange?: (patch: Partial<AgentSpec>) => void;
  onOpenApiKeys?: () => void;
}

export function AgentConfigCard({
  roleTitle,
  roleIcon: Icon,
  iconBgColor = "bg-violet-100 text-violet-600 dark:bg-violet-950 dark:text-violet-300",
  description,
  spec,
  keys,
  filterOpenCode = false,
  onChange,
  onOpenApiKeys,
}: AgentConfigCardProps) {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();

  const currentProvider = (spec?.provider || "") as ProviderKey | "";
  const isLlm = currentProvider && currentProvider !== "github";
  const hasKey = isLlm ? Boolean(keys[currentProvider]?.trim()) : false;
  const providerKeys = getModelProviderKeys(catalog);
  const fullEntry = currentProvider ? catalog[currentProvider] : undefined;
  const activeEntry = catalogEntryForSlot(catalog, currentProvider, filterOpenCode);
  const isDeprecatedModel = Boolean(
    hasKey && spec?.model && isCatalogModelUnavailable(catalog, currentProvider, spec.model),
  );
  const isUnsupportedOpenCodeModel = Boolean(
    !isDeprecatedModel &&
    filterOpenCode &&
    hasKey &&
    spec?.model &&
    activeEntry?.models?.length &&
    !activeEntry.models.includes(spec.model),
  );
  const rawModelKey = (spec?.model || "").trim().toLowerCase();
  const bareModelKey = rawModelKey.includes("/")
    ? rawModelKey.split("/").slice(1).join("/")
    : rawModelKey;
  const isCodeLimitedModel = Boolean(
    !isDeprecatedModel &&
    !isUnsupportedOpenCodeModel &&
    filterOpenCode &&
    hasKey &&
    spec?.model &&
    (fullEntry?.modelDetails?.[spec.model]?.code_limited ||
      fullEntry?.modelDetails?.[bareModelKey]?.code_limited),
  );
  const recommendedCodeModel =
    activeEntry?.defaultModel && activeEntry.defaultModel !== spec?.model
      ? activeEntry.defaultModel
      : "";

  return (
    <div className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-card p-4 shadow-2xs hover:border-slate-300 dark:hover:border-slate-700 transition-all">
      {/* Top row: Icon + Title + Description + Prompt Button */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3 min-w-0">
          <div
            className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg shadow-2xs ${iconBgColor}`}
          >
            <Icon className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <h4 className="font-semibold text-xs tracking-tight text-foreground">{roleTitle}</h4>
            <p className="text-[11px] text-muted-foreground line-clamp-1 mt-0.5">{description}</p>
          </div>
        </div>
      </div>

      {/* Inputs Row: Proveedor & Modelo */}
      {spec && onChange && (
        <div className="mt-3.5 space-y-2">
          <div className="grid grid-cols-2 gap-3">
            {/* Column 1: Proveedor */}
            <div>
              <label className="text-[11px] font-medium text-muted-foreground block mb-1">
                {t("globalSettings.provider")}
              </label>
              <div className="relative flex items-center">
                <div className="absolute left-2.5 pointer-events-none flex items-center justify-center">
                  <ProviderIcon provider={currentProvider} className="h-3.5 w-3.5 shrink-0" />
                </div>
                <select
                  value={currentProvider}
                  onChange={(e) => {
                    const p = e.target.value as ProviderKey;
                    const nextEntry = catalogEntryForSlot(catalog, p, filterOpenCode);
                    const nextModel = nextEntry?.defaultModel ?? nextEntry?.models?.[0] ?? "";
                    onChange({ provider: p, model: nextModel });
                  }}
                  className={`w-full appearance-none rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 py-1.5 text-xs text-foreground focus:border-violet-500 focus:outline-none focus:ring-1 focus:ring-violet-500 transition-colors cursor-pointer shadow-2xs ${
                    currentProvider ? "pl-8 pr-7" : "px-2.5 pr-7"
                  }`}
                >
                  <option value="" disabled>
                    {t("agentFlow.select")}
                  </option>
                  {providerKeys.map((p) => {
                    const hasPKey = Boolean(keys[p]?.trim());
                    const label = catalog[p]?.label ?? p;
                    return (
                      <option key={p} value={p} disabled={!hasPKey}>
                        {label} {!hasPKey ? `(${t("globalSettings.missingKey")})` : ""}
                      </option>
                    );
                  })}
                </select>
                <ChevronDown className="h-3.5 w-3.5 text-slate-400 absolute right-2.5 pointer-events-none" />
              </div>
            </div>

            {/* Column 2: Modelo */}
            <ModelSelector
              entry={activeEntry}
              value={spec.model || ""}
              disabled={!hasKey}
              onChange={(model) => onChange({ model })}
            />
          </div>

          {isDeprecatedModel && spec.model && (
            <DeprecatedModelNotice
              providerLabel={fullEntry?.label ?? currentProvider}
              model={spec.model}
            />
          )}

          {isUnsupportedOpenCodeModel && (
            <div className="flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50/80 dark:border-amber-800/60 dark:bg-amber-950/40 p-2 text-[11px] text-amber-800 dark:text-amber-200">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>
                {t("agentCard.opencodeUnsupportedNotice", {
                  model: spec.model,
                })}
              </span>
            </div>
          )}

          {isCodeLimitedModel && (
            <div className="flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50/80 dark:border-amber-800/60 dark:bg-amber-950/40 p-2 text-[11px] text-amber-800 dark:text-amber-200">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>
                {recommendedCodeModel
                  ? t("agentCard.codeLimitedNoticeWithRecommendation", {
                      model: spec.model,
                      recommended: recommendedCodeModel,
                    })
                  : t("agentCard.codeLimitedNotice", {
                      model: spec.model,
                    })}
              </span>
            </div>
          )}

          {/* Missing Key Warning */}
          {Boolean(currentProvider) && isLlm && !hasKey && (
            <div className="flex items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/80 dark:border-amber-800/60 dark:bg-amber-950/40 p-2 text-xs text-amber-800 dark:text-amber-200">
              <div className="flex items-center gap-1.5 min-w-0">
                <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                <span className="text-[11px] truncate">
                  {t("agentCard.missingKeyNotice", {
                    provider: catalog[currentProvider]?.label ?? currentProvider,
                  })}
                </span>
              </div>
              {onOpenApiKeys && (
                <button
                  type="button"
                  onClick={onOpenApiKeys}
                  className="inline-flex items-center gap-1 font-medium text-[11px] text-amber-900 dark:text-amber-100 hover:underline shrink-0 cursor-pointer"
                >
                  <span>{t("agentCard.addKey")}</span>
                  <ExternalLink className="h-2.5 w-2.5" />
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
