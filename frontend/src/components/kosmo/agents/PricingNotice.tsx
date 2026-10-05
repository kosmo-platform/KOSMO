import { useTranslation } from "react-i18next";
import { useProviderCatalog } from "@/hooks/use-provider-catalog";

export function PricingNotice() {
  const { t } = useTranslation();
  const catalog = useProviderCatalog();
  const entries = Object.values(catalog).filter(
    (entry) => entry.modelDetails && Object.keys(entry.modelDetails).length,
  );
  const date = entries
    .flatMap((entry) => Object.values(entry.modelDetails ?? {}).map((model) => model.verified_at))
    .sort()
    .at(-1);
  if (!date) return null;
  return (
    <div className="rounded-lg border border-border bg-muted/30 p-3 text-xs text-muted-foreground">
      <p>{t("modelGuide.pricingNotice", { date })}</p>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
        {entries.map((entry) => (
          <a
            key={entry.label}
            href={Object.values(entry.modelDetails!)[0].source_url}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-2"
          >
            {entry.label}
          </a>
        ))}
      </div>
    </div>
  );
}
