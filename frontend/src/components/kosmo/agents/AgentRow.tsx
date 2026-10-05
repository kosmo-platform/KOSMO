import { Cpu, FileCode2 } from "lucide-react";
import type { AgentSpec, ApiKeys, ProviderKey } from "@/lib/types";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { MissingKeyHint } from "@/components/kosmo/common";
import { useProviderCatalog, getModelProviderKeys } from "@/hooks/use-provider-catalog";
import type { CatalogEntry } from "@/hooks/use-provider-catalog";
import { ModelSelector } from "./ModelSelector";

function buildProviderOptions(
  keys: ApiKeys,
  currentProvider: ProviderKey | "",
  t: TFunction,
  catalog: Record<string, CatalogEntry>,
) {
  const all = getModelProviderKeys(catalog);
  const withKeys = all.filter((k) => !!keys[k]?.trim());
  const currentHasKey =
    currentProvider && currentProvider !== "github" ? !!keys[currentProvider]?.trim() : false;
  const seen = new Set(withKeys);

  const options = [
    <option key="empty" value="" disabled>
      {t("globalSettings.selectProvider", "Seleccionar Proveedor...")}
    </option>,
  ];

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

export function AgentRow({
  label,
  desc,
  spec,
  keys,
  onChange,
  onOpenApiKeys,
  onEditPrompt,
}: {
  label: string;
  desc: string;
  spec: AgentSpec;
  keys: ApiKeys;
  onChange: (p: Partial<AgentSpec>) => void;
  onOpenApiKeys?: () => void;
  onEditPrompt?: () => void;
}) {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();
  const isLlm = spec.provider && spec.provider !== "github";
  const hasKey = isLlm ? !!keys[spec.provider]?.trim() : false;
  return (
    <div className="rounded-lg border border-border p-4">
      <div className="flex items-center gap-3">
        <div className="grid h-9 w-9 place-items-center rounded-md bg-indigo-50 text-indigo-600">
          <Cpu className="h-4 w-4" />
        </div>
        <div className="flex-1 min-w-0">
          <div className="font-medium text-sm">{label}</div>
          <div className="text-xs text-muted-foreground">{desc}</div>
        </div>
        {onEditPrompt && (
          <button
            onClick={onEditPrompt}
            title={t("globalSettings.editPrompt", "Editar prompt del agente")}
            className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
          >
            <FileCode2 className="h-3 w-3" /> {t("globalSettings.prompt", "Prompt")}
          </button>
        )}
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <div>
          <label className="text-[11px] font-medium text-muted-foreground">
            {t("globalSettings.provider", "Proveedor")}
          </label>
          <select
            value={spec.provider || ""}
            onChange={(e) => {
              const p = e.target.value as ProviderKey;
              onChange({
                provider: p,
                model: catalog[p]?.defaultModel ?? catalog[p]?.models?.[0] ?? "",
              });
            }}
            className="mt-1 w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-xs text-foreground focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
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
      {!hasKey && Boolean(spec.provider) && (
        <MissingKeyHint provider={spec.provider} onOpenApiKeys={onOpenApiKeys} />
      )}
    </div>
  );
}
