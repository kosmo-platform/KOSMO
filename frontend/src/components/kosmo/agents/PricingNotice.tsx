import { useState } from "react";
import { ChevronDown, DollarSign } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useProviderCatalog } from "@/hooks/use-provider-catalog";
import { ProviderPricingCatalog } from "./ProviderPricingCatalog";

export function PricingNotice() {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();
  const [showTable, setShowTable] = useState(false);
  const entries = Object.values(catalog).filter(
    (entry) => entry.modelDetails && Object.keys(entry.modelDetails).length,
  );
  const totalModels = entries.reduce(
    (acc, entry) => acc + (entry.models?.length || Object.keys(entry.modelDetails ?? {}).length),
    0,
  );
  const date = entries
    .flatMap((entry) =>
      Object.values(entry.modelDetails ?? {})
        .map((model) => model.verified_at)
        .filter((v): v is string => typeof v === "string" && v.trim().length > 0),
    )
    .sort()
    .at(-1);
  if (!date) return null;
  const linkedEntries = entries
    .map((entry) => ({
      label: entry.label,
      sourceUrl: Object.values(entry.modelDetails ?? {}).find(
        (m) => typeof m.source_url === "string" && m.source_url.trim().length > 0,
      )?.source_url,
    }))
    .filter((item): item is { label: string; sourceUrl: string } => Boolean(item.sourceUrl));

  return (
    <div className="rounded-lg border border-border bg-muted/30 p-3 text-xs text-muted-foreground">
      <p>{t("modelGuide.pricingNotice", { date })}</p>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
        {linkedEntries.length > 0 && (
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {linkedEntries.map((item) => (
              <a
                key={item.label}
                href={item.sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="underline underline-offset-2"
              >
                {item.label}
              </a>
            ))}
          </div>
        )}
        {totalModels > 0 && (
          <button
            type="button"
            onClick={() => setShowTable((prev) => !prev)}
            className="inline-flex items-center gap-1 font-medium text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
          >
            <DollarSign className="h-3.5 w-3.5" />
            <span>
              {t("pricingCatalog.viewAllModels", {
                count: totalModels,
                defaultValue: "Ver valores por modelo ({{count}})",
              })}
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${showTable ? "rotate-180" : ""}`}
            />
          </button>
        )}
      </div>
      {showTable && <ProviderPricingCatalog entries={catalog} />}
    </div>
  );
}
