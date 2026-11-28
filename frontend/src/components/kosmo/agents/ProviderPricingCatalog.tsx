import { useMemo, useState } from "react";
import { Brain, Search } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { CatalogEntry } from "@/hooks/use-provider-catalog";

export function formatUsdRate(value: number): string {
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "")}`;
  if (value < 1) return `$${value.toFixed(3).replace(/0+$/, "").replace(/\.$/, "")}`;
  return `$${value.toFixed(2)}`;
}

export function ProviderPricingCatalog({
  entries,
  singleProvider = false,
}: {
  entries: Record<string, CatalogEntry>;
  singleProvider?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [query, setQuery] = useState("");

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list: Array<{
      provider: string;
      providerLabel: string;
      modelId: string;
      displayName: string;
      isReasoning: boolean;
      inputPrice?: number;
      outputPrice?: number;
      cachedInputPrice?: number;
      longThreshold?: number;
      longInputPrice?: number;
      longOutputPrice?: number;
    }> = [];

    for (const [provider, entry] of Object.entries(entries)) {
      if (provider === "github" || entry.isLlm === false) continue;
      const details = entry.modelDetails ?? {};
      const modelIds =
        entry.models && entry.models.length > 0 ? entry.models : Object.keys(details);
      for (const modelId of modelIds) {
        const d = details[modelId];
        if (d?.alias_for && modelIds.includes(d.alias_for)) continue;
        if (
          q &&
          !modelId.toLowerCase().includes(q) &&
          !(d?.display_name || "").toLowerCase().includes(q) &&
          !entry.label.toLowerCase().includes(q)
        ) {
          continue;
        }
        list.push({
          provider,
          providerLabel: entry.label,
          modelId,
          displayName: d?.display_name || modelId,
          isReasoning: Boolean(d?.is_reasoning),
          inputPrice: d?.input_price,
          outputPrice: d?.output_price,
          cachedInputPrice: d?.cached_input_price,
          longThreshold: d?.long_context_threshold,
          longInputPrice: d?.long_input_price,
          longOutputPrice: d?.long_output_price,
        });
      }
    }
    return list;
  }, [entries, query]);

  const locale = i18n?.resolvedLanguage || undefined;

  return (
    <div className="mt-3 rounded-lg border border-border bg-muted/20 p-3 space-y-2.5">
      <div className="relative">
        <Search className="h-3.5 w-3.5 text-muted-foreground absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("modelSelector.searchPlaceholder", "Buscar modelo...")}
          className="w-full rounded-md border border-border bg-card py-1 pl-8 pr-2.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-indigo-500"
        />
      </div>

      {rows.length === 0 ? (
        <p className="text-center text-xs text-muted-foreground py-3">
          {t("modelSelector.noModelsFound", "No se encontraron modelos coincidentes.")}
        </p>
      ) : (
        <div className="max-h-60 overflow-auto rounded-md border border-border bg-card">
          <table className="w-full text-left text-[11px]">
            <thead className="sticky top-0 bg-muted/90 backdrop-blur border-b border-border text-muted-foreground">
              <tr>
                {!singleProvider && (
                  <th className="py-1.5 px-2.5 font-medium">
                    {t("pricingCatalog.provider", "Proveedor")}
                  </th>
                )}
                <th className="py-1.5 px-2.5 font-medium">{t("pricingCatalog.model", "Modelo")}</th>
                <th className="py-1.5 px-2.5 font-medium text-right">
                  {t("pricingCatalog.inputRate", "Entrada / 1M")}
                </th>
                <th className="py-1.5 px-2.5 font-medium text-right">
                  {t("pricingCatalog.outputRate", "Salida / 1M")}
                </th>
                <th className="py-1.5 px-2.5 font-medium text-right">
                  {t("pricingCatalog.cacheRate", "Caché / 1M")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {rows.map((r) => {
                const hasRate =
                  typeof r.inputPrice === "number" && typeof r.outputPrice === "number";
                return (
                  <tr key={`${r.provider}:${r.modelId}`} className="hover:bg-muted/30">
                    {!singleProvider && (
                      <td className="py-1.5 px-2.5 text-muted-foreground whitespace-nowrap">
                        {r.providerLabel}
                      </td>
                    )}
                    <td className="py-1.5 px-2.5">
                      <div className="flex flex-wrap items-center gap-1">
                        <span className="font-mono text-foreground font-medium">{r.modelId}</span>
                        {r.isReasoning && (
                          <span className="inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-[9px] font-medium bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300">
                            <Brain className="h-2.5 w-2.5" />
                            {t("modelSelector.reasoning", "Razonamiento")}
                          </span>
                        )}
                      </div>
                      {typeof r.longThreshold === "number" &&
                        typeof r.longInputPrice === "number" &&
                        typeof r.longOutputPrice === "number" && (
                          <div className="text-[10px] text-muted-foreground">
                            &gt;{r.longThreshold.toLocaleString(locale)}:{" "}
                            {formatUsdRate(r.longInputPrice)} / {formatUsdRate(r.longOutputPrice)}
                          </div>
                        )}
                    </td>
                    <td className="py-1.5 px-2.5 text-right font-mono tabular-nums whitespace-nowrap">
                      {hasRate ? (
                        formatUsdRate(r.inputPrice!)
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="py-1.5 px-2.5 text-right font-mono tabular-nums whitespace-nowrap">
                      {hasRate ? (
                        formatUsdRate(r.outputPrice!)
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="py-1.5 px-2.5 text-right font-mono tabular-nums whitespace-nowrap text-emerald-700 dark:text-emerald-400">
                      {typeof r.cachedInputPrice === "number" &&
                      typeof r.inputPrice === "number" &&
                      r.cachedInputPrice < r.inputPrice ? (
                        formatUsdRate(r.cachedInputPrice)
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
