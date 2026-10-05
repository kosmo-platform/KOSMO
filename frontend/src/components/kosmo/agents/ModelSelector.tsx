import { useId } from "react";
import { ChevronDown } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { CatalogEntry } from "@/hooks/use-provider-catalog";

export function ModelSelector({
  entry,
  value,
  disabled,
  onChange,
}: {
  entry?: CatalogEntry;
  value: string;
  disabled?: boolean;
  onChange: (model: string) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  const details = entry?.modelDetails;
  const selected = details?.[value];
  const models = (entry?.models ?? []).filter(
    (model) => !details?.[model]?.alias_for || model === value,
  );
  const tiers = ["basic", "balanced", "advanced", "unclassified"] as const;
  const rate = (low: number | undefined, high: number) =>
    low === undefined ? `$${high}` : `$${low}–$${high}`;

  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-[11px] font-medium text-muted-foreground">
        {t("globalSettings.model")}
      </label>
      <div className="relative">
        <select
          id={id}
          value={value}
          disabled={disabled}
          onChange={(event) => onChange(event.target.value)}
          aria-describedby={selected ? `${id}-details` : undefined}
          className="w-full appearance-none rounded-lg border border-border bg-card py-2 pl-3 pr-8 text-xs text-foreground shadow-sm transition focus:border-violet-500 focus:outline-none focus:ring-2 focus:ring-violet-500/20 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <option value="" disabled>
            {t("globalSettings.selectModel")}
          </option>
          {value && !models.includes(value) && (
            <option value={value}>
              {value} · {t("modelGuide.savedModel")}
            </option>
          )}
          {tiers.map((tier) => {
            const group = models.filter(
              (model) => (details?.[model]?.tier ?? "unclassified") === tier,
            );
            return (
              group.length > 0 && (
                <optgroup key={tier} label={t(`modelGuide.${tier}`)}>
                  {group.map((model) => (
                    <option key={model} value={model}>
                      {model}
                      {details?.[model]?.alias_for ? ` · ${t("modelGuide.alias")}` : ""}
                    </option>
                  ))}
                </optgroup>
              )
            );
          })}
        </select>
        <ChevronDown className="pointer-events-none absolute right-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
      </div>
      {selected && (
        <div id={`${id}-details`} className="mt-2 space-y-1 text-[11px] text-muted-foreground">
          <span
            title={t("modelGuide.guide")}
            className={`inline-flex rounded-full px-2 py-0.5 font-medium ${
              selected.tier === "advanced"
                ? "bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300"
                : selected.tier === "balanced"
                  ? "bg-sky-100 text-sky-700 dark:bg-sky-950 dark:text-sky-300"
                  : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
            }`}
          >
            {t(`modelGuide.${selected.tier}`)}
          </span>
          <p>{t(`modelGuide.${selected.tier}Description`)}</p>
          <p>
            {t("modelGuide.rates", {
              input: rate(selected.off_peak_input_price, selected.input_price),
              output: rate(selected.off_peak_output_price, selected.output_price),
            })}
          </p>
          {selected.long_context_threshold && (
            <p>
              {t("modelGuide.longContext", {
                threshold: selected.long_context_threshold.toLocaleString(),
              })}
            </p>
          )}
          <a
            href={selected.source_url}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-2"
          >
            {t("modelGuide.verified", { date: selected.verified_at })}
          </a>
        </div>
      )}
    </div>
  );
}
