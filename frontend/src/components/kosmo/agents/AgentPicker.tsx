import type { AgentSpec, ApiKeys, ProviderKey } from "@/lib/types";
import { PROVIDERS } from "@/lib/constants";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { MissingKeyHint } from "@/components/kosmo/common";
import {
  useProviderCatalog,
  getModelProviderKeys,
  isCatalogModelUnavailable,
} from "@/hooks/use-provider-catalog";
import type { CatalogEntry } from "@/hooks/use-provider-catalog";
import { DeprecatedModelNotice } from "./AgentConfigCard";
import { ModelSelector } from "./ModelSelector";

function buildProviderOptions(
  keys: ApiKeys,
  currentProvider: ProviderKey | "",
  t: TFunction,
  catalog: Record<string, CatalogEntry> = PROVIDERS,
) {
  const all = getModelProviderKeys(catalog);
  const withKeys = all.filter((k) => !!keys[k]?.trim());
  const currentHasKey =
    currentProvider && currentProvider !== "github" ? !!keys[currentProvider]?.trim() : false;

  const options = [
    <option key="empty" value="" disabled>
      {t("globalSettings.selectProvider", "Seleccionar Proveedor...")}
    </option>,
  ];

  const seen = new Set(withKeys);
  for (const k of withKeys) {
    options.push(
      <option key={k} value={k}>
        {catalog[k]?.label ?? k}
      </option>,
    );
  }

  if (currentProvider && currentProvider !== "github" && !currentHasKey) {
    seen.add(currentProvider);
    options.push(
      <option key={currentProvider} value={currentProvider} disabled>
        {catalog[currentProvider]?.label ?? currentProvider} (
        {t("globalSettings.missingKey", "sin API Key")})
      </option>,
    );
  }

  // Show remaining providers as disabled (no key)
  for (const k of all) {
    if (!seen.has(k)) {
      options.push(
        <option key={k} value={k} disabled>
          {catalog[k]?.label ?? k} ({t("globalSettings.missingKey", "sin API Key")})
        </option>,
      );
    }
  }

  return options;
}

export function AgentPicker({
  spec,
  keys,
  onChange,
  onOpenApiKeys,
}: {
  spec: AgentSpec;
  keys: ApiKeys;
  onChange: (p: Partial<AgentSpec>) => void;
  onOpenApiKeys?: () => void;
}) {
  return (
    <AgentPickerInner spec={spec} keys={keys} onChange={onChange} onOpenApiKeys={onOpenApiKeys} />
  );
}

export function AgentPickerInner({
  spec,
  keys,
  onChange,
  onOpenApiKeys,
  hideMissingKey,
}: {
  spec: AgentSpec;
  keys: ApiKeys;
  onChange: (p: Partial<AgentSpec>) => void;
  onOpenApiKeys?: () => void;
  hideMissingKey?: boolean;
}) {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();
  const isLlm = spec.provider && spec.provider !== "github";
  const hasKey = isLlm ? !!keys[spec.provider]?.trim() : false;
  const isDeprecatedModel = Boolean(
    hasKey && spec.model && isCatalogModelUnavailable(catalog, spec.provider, spec.model),
  );
  return (
    <div>
      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <label className="text-[11px] font-medium text-muted-foreground">
            {t("globalSettings.provider", "Proveedor")}
          </label>
          <select
            value={spec.provider}
            onChange={(e) => {
              const p = e.target.value as ProviderKey;
              onChange({
                provider: p,
                model: catalog[p]?.defaultModel ?? catalog[p]?.models?.[0] ?? "",
              });
            }}
            className="mt-1 w-full rounded-md border border-border bg-card px-3 py-2 text-sm"
          >
            {buildProviderOptions(keys, spec.provider, t, catalog)}
          </select>
        </div>
        <ModelSelector
          entry={catalog[spec.provider]}
          value={spec.model || ""}
          disabled={!hasKey}
          onChange={(model) => onChange({ model })}
        />
      </div>
      {isDeprecatedModel && spec.model && (
        <DeprecatedModelNotice
          providerLabel={catalog[spec.provider]?.label ?? spec.provider}
          model={spec.model}
        />
      )}
      {!hasKey && !hideMissingKey && Boolean(spec.provider) && (
        <MissingKeyHint provider={spec.provider} onOpenApiKeys={onOpenApiKeys} />
      )}
    </div>
  );
}

/* ============== PROJECT MONITORING ============== */
