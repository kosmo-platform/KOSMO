import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import { ArrowLeft, ArrowRight, FileWarning, TriangleAlert, X } from "lucide-react";
import type { DocKey } from "@/lib/types";
import type { DocumentAction, MissingDocumentSection } from "@/lib/document-structure";
import { DOCS } from "@/lib/constants";

export function DocumentStructureModal({
  doc,
  missing,
  action,
  changed,
  onCancel,
  onConfirm,
}: {
  doc: DocKey;
  missing: MissingDocumentSection[];
  action: DocumentAction;
  changed: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const { t } = useTranslation();
  const container = useRef<HTMLElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    cancelButton.current?.focus();
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onCancel();
      }
      if (event.key === "Tab") {
        const buttons = container.current?.querySelectorAll<HTMLButtonElement>("button");
        if (!buttons?.length) return;
        const first = buttons[0];
        const last = buttons[buttons.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", keyboard, true);
    return () => {
      document.removeEventListener("keydown", keyboard, true);
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, [onCancel]);
  const phase = t(`workspace.${doc === "brief" ? "discovery" : doc}`, DOCS[doc].label);
  const view = (
    <div className="fixed inset-0 z-[10001] flex items-center justify-center bg-slate-950/45 backdrop-blur-sm p-4 animate-in fade-in duration-200">
      <section
        ref={container}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="document-structure-title"
        aria-describedby="document-structure-description"
        className="relative flex w-full max-w-xl max-h-[90dvh] flex-col overflow-hidden rounded-3xl border border-border/80 bg-card shadow-2xl animate-in zoom-in-95 duration-200"
      >
        <header className="shrink-0 border-b border-border/70 bg-amber-50/60 dark:bg-amber-950/20 px-6 pt-5 pb-4">
          <div className="flex items-center justify-between gap-3 mb-3">
            <span className="inline-flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.12em] text-amber-700 dark:text-amber-400">
              <FileWarning className="h-3.5 w-3.5" />
              {t("documentStructure.review")}
            </span>
            <button
              id="document-structure-close"
              type="button"
              aria-label={t("common.close")}
              onClick={onCancel}
              className="grid h-7 w-7 place-items-center rounded-lg text-muted-foreground hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/50"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="flex items-center gap-3.5">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl border border-amber-200 bg-amber-100 text-amber-700 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-400">
              <TriangleAlert className="h-5 w-5" />
            </span>
            <div>
              <h2
                id="document-structure-title"
                className="text-xl font-bold tracking-tight leading-tight"
              >
                {t("documentStructure.title")}
              </h2>
              <p className="mt-1 text-xs text-muted-foreground">{phase}</p>
            </div>
          </div>
        </header>
        <div className="min-h-0 overflow-y-auto px-6 py-5 space-y-4">
          <p
            id="document-structure-description"
            className="text-sm leading-relaxed text-muted-foreground"
          >
            {t("documentStructure.description")}
          </p>
          <div className="rounded-2xl border border-border overflow-hidden">
            <div className="flex items-center justify-between gap-3 border-b border-border bg-slate-50/60 dark:bg-slate-900/40 px-4 py-2.5">
              <span className="text-xs font-semibold">
                {t("documentStructure.missingSections")}
              </span>
              <span className="rounded-md border border-border bg-background px-1.5 py-0.5 text-[10px] font-semibold">
                {missing.length}
              </span>
            </div>
            <ul
              aria-label={t("documentStructure.missingSections")}
              className="max-h-48 overflow-y-auto overscroll-contain divide-y divide-border/60 [scrollbar-width:thin]"
            >
              {missing.map((item) => (
                <li
                  key={`${item.id}:${item.context ?? ""}`}
                  className="flex items-start gap-2.5 px-4 py-3 text-sm"
                >
                  <FileWarning className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <div>
                    <span className="font-medium">
                      {t(`documentStructure.sections.${item.id}`)}
                    </span>
                    {item.context && (
                      <p className="mt-0.5 text-xs text-muted-foreground">{item.context}</p>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>
          <p className="text-xs leading-relaxed text-muted-foreground">
            {t("documentStructure.guidance")}
          </p>
        </div>
        <footer className="flex flex-wrap justify-end gap-2.5 shrink-0 border-t border-border/70 px-6 py-4">
          <button
            id="document-structure-edit"
            ref={cancelButton}
            type="button"
            onClick={onCancel}
            className="inline-flex items-center gap-2 rounded-2xl border border-border bg-background px-4 py-2.5 text-sm font-semibold hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/50"
          >
            <ArrowLeft className="h-4 w-4" />
            {t("documentStructure.edit")}
          </button>
          <button
            id="document-structure-confirm"
            type="button"
            onClick={onConfirm}
            className="inline-flex items-center gap-2 rounded-2xl bg-amber-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-amber-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-400/50"
          >
            {t(
              action === "save"
                ? "documentStructure.saveAnyway"
                : changed
                  ? "documentStructure.saveAndContinue"
                  : "documentStructure.continueAnyway",
            )}
            <ArrowRight className="h-4 w-4" />
          </button>
        </footer>
      </section>
    </div>
  );
  // Keep the warning outside the expanded editor's transformed container.
  return typeof document === "undefined" ? view : createPortal(view, document.body);
}
