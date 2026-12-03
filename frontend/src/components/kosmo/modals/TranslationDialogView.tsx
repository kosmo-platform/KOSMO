import {
  ArrowRight,
  Check,
  CheckCircle2,
  Circle,
  Code2,
  FileText,
  Languages,
  Loader2,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  X,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { LanguageFlag } from "@/components/kosmo/common/LanguageFlag";
import type { Language, TranslationPreview, TranslationErrorDetails } from "@/lib/translation";
import { DOCS } from "@/lib/constants";
import type { DocKey } from "@/lib/types";

export type TranslationDialogState = {
  projectId: string;
  targetLanguage?: Language;
  intent?: "project-language";
  stage: "loading" | "prompt" | "working" | "saving" | "complete" | "error";
  preview?: TranslationPreview;
  statuses: Record<string, string>;
  error?: string;
  errorDetails?: TranslationErrorDetails;
  committed?: boolean;
};

/** Presentation only. The coordinator owns consent, streaming and persistence. */
export function TranslationDialogView({
  dialog,
  onClose,
  onStart,
  onConfigure,
  onRetry,
}: {
  dialog: TranslationDialogState;
  onClose: () => void;
  onStart: () => void;
  onConfigure: () => void;
  onRetry: () => void;
}) {
  const { t } = useTranslation();
  const isBusyTranslating = dialog.stage === "working" || dialog.stage === "saving";
  const working = dialog.stage === "loading" || isBusyTranslating;
  const complete = dialog.stage === "complete";
  const changingLanguage = dialog.intent === "project-language";
  const items = dialog.preview?.items ?? [];
  const namesOnly = items.length > 0 && items.every((item) => item.doc_key === "spec_name");
  const ready = Object.values(dialog.statuses).filter((status) => status === "ready").length;
  const target: Language = dialog.preview?.target_language ?? dialog.targetLanguage ?? "en";
  const canConfirm =
    !!dialog.preview && (dialog.preview.configured || (changingLanguage && items.length === 0));
  const source: Language = dialog.preview?.source_language ?? (target === "en" ? "es" : "en");
  const languageName = (language: Language) =>
    t(`projectLanguage.${language === "en" ? "english" : "spanish"}`);
  const targetName = languageName(target);
  const stageIndex = dialog.stage === "loading" ? 0 : dialog.stage === "saving" ? 2 : 1;
  const phaseName = (key: string) =>
    key === "spec_name"
      ? t("translation.specName")
      : key === "project_description"
        ? t("translation.projectDescription", "Descripción del proyecto")
        : t(`workspace.${key === "brief" ? "discovery" : key}`, { defaultValue: key });
  const itemTitle = (item: { label: string; doc_key: string }) => {
    const separator = item.label.lastIndexOf(" / ");
    const name = separator >= 0 ? item.label.slice(0, separator) : item.label;
    return ["specs", "spec_name", "project_description"].includes(item.doc_key)
      ? `${name} / ${phaseName(item.doc_key)}`
      : phaseName(item.doc_key);
  };
  const integrityError = [
    "translation_structure_changed",
    "translation_literals_changed",
    "translation_numbers_changed",
    "translation_checkboxes_changed",
    "translation_output_truncated",
    "translation_empty_response",
  ].includes(dialog.error ?? "");
  const canChangeTranslator =
    integrityError ||
    [
      "translation_context_limit",
      "translation_provider_auth",
      "translation_provider_rate_limit",
      "translation_provider_request",
    ].includes(dialog.error ?? "");
  const failedDocument = items.find((item) => item.id === dialog.errorDetails?.document_id);
  return (
    <div
      className="fixed inset-0 z-[10000] flex items-center justify-center bg-slate-950/45 backdrop-blur-sm p-4 animate-in fade-in duration-200"
      onKeyDown={(event) => {
        if (event.key === "Escape" && !working) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="translation-title"
        aria-describedby="translation-description"
        className="relative flex w-full max-w-xl max-h-[90dvh] flex-col overflow-hidden rounded-3xl border border-border/80 bg-card shadow-2xl animate-in zoom-in-95 duration-200"
      >
        <header className="shrink-0 border-b border-border/70 bg-slate-50/70 dark:bg-slate-900/50 px-6 pt-5 pb-4">
          <div className="flex items-center justify-between gap-3 mb-3">
            <span
              className={`inline-flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.12em] ${complete ? "text-emerald-600 dark:text-emerald-400" : "text-violet-600 dark:text-violet-400"}`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              {t("translation.documentTranslation")}
            </span>
            {!isBusyTranslating ? (
              <button
                type="button"
                autoFocus={!complete}
                aria-label={t("common.close")}
                onClick={onClose}
                className="grid h-7 w-7 place-items-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/50"
              >
                <X className="h-4 w-4" />
              </button>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-violet-200 dark:border-violet-800 bg-violet-50 dark:bg-violet-950/40 px-2 py-1 text-[10px] font-semibold text-violet-700 dark:text-violet-300">
                <span className="h-1.5 w-1.5 rounded-full bg-violet-500 animate-pulse" />
                {t("translation.inProgress")}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3.5">
            <span
              className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl border shadow-xs ${complete ? "bg-emerald-50 border-emerald-200 text-emerald-600 dark:bg-emerald-950/40 dark:border-emerald-800" : dialog.stage === "error" ? "bg-rose-50 border-rose-200 text-rose-600 dark:bg-rose-950/40 dark:border-rose-800" : "bg-violet-100 border-violet-200 text-violet-600 dark:bg-violet-950 dark:border-violet-800 dark:text-violet-300"}`}
            >
              {complete ? (
                <CheckCircle2 className="h-6 w-6" />
              ) : dialog.stage === "error" ? (
                <TriangleAlert className="h-5 w-5" />
              ) : (
                <Languages className="h-5 w-5" />
              )}
            </span>
            <div className="min-w-0">
              <h2 id="translation-title" className="text-xl font-bold tracking-tight leading-tight">
                {t(
                  complete
                    ? "translation.complete"
                    : working
                      ? "translation.progressTitle"
                      : dialog.stage === "error"
                        ? "translation.errorTitle"
                        : changingLanguage
                          ? "translation.changeLanguageTitle"
                          : namesOnly
                            ? "translation.nameOnlyTitle"
                            : "translation.promptTitle",
                )}
              </h2>
              <p className="mt-1 text-xs text-muted-foreground">
                {t(
                  complete
                    ? "translation.successSubtitle"
                    : changingLanguage
                      ? "translation.changeLanguageSubtitle"
                      : "translation.dialogSubtitle",
                )}
              </p>
            </div>
          </div>
        </header>

        <div className="min-h-0 overflow-y-auto px-6 py-5 space-y-4">
          <p id="translation-description" className="text-sm leading-relaxed text-muted-foreground">
            {t(
              complete
                ? items.length
                  ? "translation.completeText"
                  : "translation.languageChangedText"
                : dialog.stage === "prompt"
                  ? changingLanguage
                    ? items.length
                      ? "translation.changeLanguageText"
                      : "translation.changeEmptyLanguageText"
                    : namesOnly
                      ? "translation.nameOnlyText"
                      : items.length
                        ? "translation.promptText"
                        : "translation.empty"
                  : working
                    ? "translation.progressDescription"
                    : "translation.errorDescription",
              { language: targetName, count: items.length },
            )}
          </p>

          {dialog.stage === "prompt" && items.length > 0 && (
            <>
              {!namesOnly && (
                <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 rounded-2xl border border-border/80 bg-slate-50/60 dark:bg-slate-900/30 p-4">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <LanguageFlag language={source} />
                    <div className="min-w-0">
                      <p className="text-[10px] text-muted-foreground mb-0.5">
                        {t("translation.currentContent")}
                      </p>
                      <p className="text-sm font-semibold truncate">{languageName(source)}</p>
                    </div>
                  </div>
                  <span className="grid h-7 w-7 place-items-center rounded-full bg-background border border-border">
                    <ArrowRight className="h-3.5 w-3.5 text-violet-500" />
                  </span>
                  <div className="flex items-center gap-2.5 min-w-0">
                    <LanguageFlag language={target} />
                    <div className="min-w-0">
                      <p className="text-[10px] text-violet-600 dark:text-violet-400 mb-0.5">
                        {t("translation.targetContent")}
                      </p>
                      <p className="text-sm font-semibold truncate">{targetName}</p>
                    </div>
                  </div>
                </div>
              )}
              <div className="rounded-2xl border border-border overflow-hidden">
                <div className="flex items-center justify-between gap-2 px-3.5 py-2.5 bg-slate-50/60 dark:bg-slate-900/40 border-b border-border">
                  <span className="inline-flex items-center gap-2 text-xs font-semibold">
                    <FileText className="h-3.5 w-3.5 text-violet-500" />
                    {t("translation.includedContent")}
                  </span>
                  <span className="rounded-md bg-background border border-border px-1.5 py-0.5 text-[10px] font-semibold tabular-nums">
                    {items.length}
                  </span>
                </div>
                <ul
                  tabIndex={0}
                  aria-label={t("translation.includedContent")}
                  className="max-h-44 overflow-y-auto overscroll-contain divide-y divide-border/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-violet-400/50 [scrollbar-width:thin]"
                >
                  {items.map((item) => {
                    const PhaseIcon =
                      DOCS[
                        (item.doc_key === "discovery" || item.doc_key === "project_description"
                          ? "brief"
                          : item.doc_key === "spec_name"
                            ? "specs"
                            : item.doc_key) as DocKey
                      ]?.icon ?? FileText;
                    const title = itemTitle(item);
                    return (
                      <li key={item.id} className="flex items-center gap-2.5 px-3.5 py-3 text-xs">
                        <PhaseIcon className="h-3.5 w-3.5 shrink-0 text-violet-500" />
                        <span className="font-medium text-foreground break-words min-w-0">
                          {title}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
              <p className="flex items-center gap-2 text-[11px] text-muted-foreground">
                <Code2 className="h-3.5 w-3.5 shrink-0" />
                {t("translation.preservedContent")}
              </p>
              {!dialog.preview?.configured && (
                <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50/80 dark:bg-amber-950/30 p-3 text-xs leading-relaxed text-amber-800 dark:text-amber-200">
                  <TriangleAlert className="h-4 w-4 shrink-0 mt-0.5" />
                  <p>{t("translation.configureFirst")}</p>
                </div>
              )}
            </>
          )}

          {working && (
            <>
              <ol className="flex items-center gap-2" aria-label={t("translation.progressTitle")}>
                {["identifyStep", "translateStep", "saveStep"].map((step, index) => (
                  <li
                    key={step}
                    className="flex flex-1 items-center gap-1.5 text-[10px] sm:text-[11px]"
                  >
                    <span
                      className={`grid h-5 w-5 shrink-0 place-items-center rounded-full ${index <= stageIndex ? "bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300" : "bg-muted text-muted-foreground"}`}
                    >
                      {index < stageIndex ? <Check className="h-3 w-3" /> : index + 1}
                    </span>
                    <span
                      className={
                        index === stageIndex
                          ? "font-semibold text-foreground"
                          : "text-muted-foreground"
                      }
                    >
                      {t(`translation.${step}`)}
                    </span>
                  </li>
                ))}
              </ol>
              <div className="rounded-2xl border border-border p-3.5 space-y-3">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <p className="flex items-center gap-2 font-medium">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-violet-600" />
                    {t(
                      dialog.stage === "loading"
                        ? "translation.analyzing"
                        : dialog.stage === "saving"
                          ? "translation.saving"
                          : "translation.translatingShort",
                    )}
                  </p>
                  {items.length > 0 && (
                    <span className="tabular-nums font-semibold text-violet-600 dark:text-violet-400">
                      {ready} / {items.length}
                    </span>
                  )}
                </div>
                <div
                  role="progressbar"
                  aria-label={t("translation.preparedDocuments")}
                  aria-valuemin={0}
                  aria-valuemax={items.length || 1}
                  aria-valuenow={ready}
                  className="h-1.5 rounded-full bg-muted overflow-hidden"
                >
                  <div
                    className={`h-full bg-violet-500 rounded-full transition-all duration-500 ${dialog.stage === "loading" ? "w-1/4 animate-pulse" : ""}`}
                    style={
                      dialog.stage !== "loading"
                        ? { width: `${items.length ? (ready / items.length) * 100 : 0}%` }
                        : undefined
                    }
                  />
                </div>
                <ul className="max-h-48 overflow-y-auto divide-y divide-border/60">
                  {items.map((item) => (
                    <li key={item.id} className="flex items-center gap-2.5 py-2.5 text-xs">
                      <span className="shrink-0">
                        {dialog.statuses[item.id] === "ready" ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                        ) : dialog.statuses[item.id] === "running" ? (
                          <Loader2 className="h-4 w-4 text-violet-500 animate-spin" />
                        ) : (
                          <Circle className="h-4 w-4 text-slate-300 dark:text-slate-600" />
                        )}
                      </span>
                      <span className="flex-1 min-w-0 truncate">{itemTitle(item)}</span>
                      <span
                        className={`shrink-0 text-[10px] ${dialog.statuses[item.id] === "ready" ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground"}`}
                      >
                        {t(`translation.status.${dialog.statuses[item.id] || "pending"}`)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
              {dialog.stage !== "loading" && (
                <p className="flex items-start gap-2 text-[11px] text-muted-foreground leading-relaxed">
                  <ShieldCheck className="h-4 w-4 text-violet-500 shrink-0" />
                  {t("translation.atomicHint")}
                </p>
              )}
            </>
          )}

          {complete && (
            <>
              <div className="flex items-center gap-3.5 rounded-2xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/60 dark:bg-emerald-950/25 p-4">
                <LanguageFlag language={target} className="h-8 w-12" />
                <div className="flex-1">
                  <p className="text-[11px] text-emerald-700 dark:text-emerald-400">
                    {t("translation.projectLanguage")}
                  </p>
                  <p className="text-lg font-semibold mt-0.5">{targetName}</p>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 dark:border-emerald-800 bg-background px-2 py-1 text-[10px] font-semibold text-emerald-700 dark:text-emerald-400">
                  <Check className="h-3 w-3" />
                  {t("translation.applied")}
                </span>
              </div>
              <div className="grid grid-cols-2 divide-x divide-border rounded-xl border border-border p-3.5">
                <div className="flex gap-2.5 items-center pr-3">
                  <FileText className="h-4 w-4 text-violet-500 shrink-0" />
                  <div>
                    <p className="text-sm font-semibold tabular-nums">{items.length}</p>
                    <p className="text-[10px] text-muted-foreground">
                      {t("translation.updatedDocuments")}
                    </p>
                  </div>
                </div>
                <div className="flex gap-2.5 items-center pl-3">
                  <ShieldCheck className="h-4 w-4 text-emerald-500 shrink-0" />
                  <div>
                    <p className="text-xs font-semibold">{t("translation.savedTogether")}</p>
                    <p className="text-[10px] text-muted-foreground mt-0.5">
                      {t("translation.contentUpToDate")}
                    </p>
                  </div>
                </div>
              </div>
            </>
          )}

          {dialog.error && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/25 p-3 text-xs leading-relaxed text-rose-800 dark:text-rose-300"
            >
              <TriangleAlert className="h-4 w-4 shrink-0 mt-0.5" />
              <div className="min-w-0 space-y-2">
                <p>
                  {t(`translation.errors.${dialog.error}`, {
                    defaultValue: t("translation.errors.translation_failed"),
                  })}
                </p>
                {integrityError && <p>{t("translation.integrityGuidance")}</p>}
                {(failedDocument || dialog.errorDetails?.model) && (
                  <dl className="space-y-1 border-t border-rose-200/70 dark:border-rose-800 pt-2">
                    {failedDocument && (
                      <div>
                        <dt className="inline font-semibold">
                          {t("translation.failedDocument")}:{" "}
                        </dt>
                        <dd className="inline break-words">{failedDocument.label}</dd>
                      </div>
                    )}
                    {dialog.errorDetails?.model && (
                      <div>
                        <dt className="inline font-semibold">{t("translation.usedModel")}: </dt>
                        <dd className="inline break-all">{dialog.errorDetails.model}</dd>
                      </div>
                    )}
                  </dl>
                )}
                {dialog.errorDetails?.reference && (
                  <p className="text-[10px] break-all">
                    {t("translation.errorReference")}: {dialog.errorDetails.reference}
                  </p>
                )}
              </div>
            </div>
          )}
        </div>

        <footer className="shrink-0 border-t border-border/70 bg-slate-50/60 dark:bg-slate-900/30 px-6 py-4">
          {isBusyTranslating ? (
            <p className="text-center text-[11px] text-muted-foreground" role="status">
              {t("translation.keepOpen")}
            </p>
          ) : dialog.stage === "loading" ? (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-semibold hover:bg-muted"
              >
                {t("common.cancel", "Cancelar")}
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap justify-end gap-2.5">
              {!complete && (
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs font-semibold hover:bg-muted"
                >
                  {t(
                    dialog.stage === "prompt"
                      ? changingLanguage
                        ? "translation.cancelLanguageChange"
                        : "translation.no"
                      : "common.close",
                  )}
                </button>
              )}
              {complete && (
                <button
                  type="button"
                  autoFocus
                  onClick={onClose}
                  className="inline-flex items-center gap-2 rounded-xl bg-violet-600 text-white px-4 py-2.5 text-xs font-semibold hover:bg-violet-700"
                >
                  {t("translation.backToProject")}
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              )}
              {dialog.stage === "prompt" && (items.length > 0 || changingLanguage) && (
                <button
                  id="confirm-project-translation"
                  type="button"
                  onClick={canConfirm ? onStart : onConfigure}
                  className="inline-flex items-center gap-2 rounded-xl bg-violet-600 text-white px-4 py-2.5 text-xs font-semibold hover:bg-violet-700"
                >
                  <Languages className="h-3.5 w-3.5" />
                  {t(
                    canConfirm
                      ? changingLanguage
                        ? "translation.confirmLanguageChange"
                        : "translation.yes"
                      : "translation.configure",
                    {
                      language: targetName,
                    },
                  )}
                </button>
              )}
              {dialog.stage === "error" && (
                <>
                  {canChangeTranslator && !dialog.committed && (
                    <button
                      id="change-translation-model"
                      type="button"
                      onClick={onConfigure}
                      className="rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs font-semibold hover:bg-muted"
                    >
                      {t("translation.changeTranslator")}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={onRetry}
                    className="rounded-xl bg-violet-600 text-white px-4 py-2.5 text-xs font-semibold hover:bg-violet-700"
                  >
                    {t("translation.retry")}
                  </button>
                </>
              )}
            </div>
          )}
        </footer>
      </section>
    </div>
  );
}
