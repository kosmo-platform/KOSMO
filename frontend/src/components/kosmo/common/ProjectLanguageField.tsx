import { useTranslation } from "react-i18next";
import { Check, Languages } from "lucide-react";
import { LanguageFlag } from "./LanguageFlag";

export function ProjectLanguageField({
  id,
  value,
  onChange,
  disabled,
  existingProject = false,
}: {
  id: string;
  value: "es" | "en";
  onChange: (language: "es" | "en") => void;
  disabled?: boolean;
  existingProject?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <fieldset id={id} disabled={disabled} aria-describedby={`${id}-hint`} className="min-w-0">
      <legend className="float-left mb-4 flex w-full items-center gap-2.5 font-semibold text-sm">
        <span className="grid h-8 w-8 place-items-center rounded-xl bg-violet-50 text-violet-600 dark:bg-violet-950 dark:text-violet-300">
          <Languages className="h-4 w-4" />
        </span>
        {t("projectLanguage.label")}
      </legend>
      <div className="clear-both grid grid-cols-2 gap-3">
        {(["es", "en"] as const).map((language) => (
          <label
            key={language}
            className={`relative min-w-0 cursor-pointer rounded-xl border p-3 transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-violet-500 has-[:disabled]:opacity-50 has-[:disabled]:cursor-not-allowed ${value === language ? "border-violet-400 bg-violet-50/60 dark:border-violet-500 dark:bg-violet-950/30" : "border-border hover:border-violet-300 bg-background"}`}
          >
            <input
              type="radio"
              className="sr-only"
              name={id}
              value={language}
              checked={value === language}
              onChange={() => onChange(language)}
            />
            <span className="flex items-center gap-2 sm:gap-3">
              <LanguageFlag language={language} className="h-5 w-8 sm:h-6 sm:w-9" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-xs sm:text-sm font-semibold">
                  {t(`projectLanguage.${language === "es" ? "spanish" : "english"}`)}
                </span>
                <span className="block text-[11px] text-muted-foreground">
                  {t(`projectLanguage.${language === "es" ? "spanish" : "english"}`) ===
                  (language === "es" ? "Español" : "English")
                    ? language.toUpperCase()
                    : language === "es"
                      ? "Español"
                      : "English"}
                </span>
              </span>
              <span
                className={`grid h-4 w-4 shrink-0 place-items-center rounded-full border ${value === language ? "border-violet-600 bg-violet-600 text-white" : "border-slate-300 dark:border-slate-600"}`}
              >
                {value === language && <Check className="h-3 w-3" />}
              </span>
            </span>
          </label>
        ))}
      </div>
      <p id={`${id}-hint`} className="mt-3 text-xs text-muted-foreground leading-relaxed">
        {t(existingProject ? "projectLanguage.generationHint" : "projectLanguage.creationHint")}
      </p>
    </fieldset>
  );
}
