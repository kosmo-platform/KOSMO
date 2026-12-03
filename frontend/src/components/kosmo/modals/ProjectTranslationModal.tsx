import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useAuth } from "@/hooks/use-auth";
import { fetchDocuments, fetchSpecs } from "@/lib/api/api";
import {
  publishTranslatedDocuments,
  streamTranslation,
  translationPreview,
  TranslationStreamError,
} from "@/lib/translation";
import type { Language, ProjectTranslationRequest } from "@/lib/translation";
import {
  TranslationDialogView,
  type TranslationDialogState as Dialog,
} from "./TranslationDialogView";

/** Observes workspace identity and locale, deliberately independent of phase navigation. */
export function ProjectTranslationModal({
  onTranslated,
  onConfigure,
}: {
  activeProjectId: string | null;
  onTranslated: () => void;
  onConfigure: (projectId: string) => void;
}) {
  const { i18n } = useTranslation();
  const { session } = useAuth();
  const qc = useQueryClient();
  const token = session?.access_token;
  const language: Language = (i18n.resolvedLanguage || i18n.language).startsWith("en")
    ? "en"
    : "es";
  const sequence = useRef(0);
  const busy = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);

  useEffect(() => {
    const manual = (event: Event) => {
      const detail = (event as CustomEvent<ProjectTranslationRequest>).detail;
      const projectId = detail?.projectId;
      if (!token || !projectId || busy.current) return;
      const targetLanguage = detail.targetLanguage ?? language;
      const context = { projectId, targetLanguage, intent: detail.intent };
      const request = ++sequence.current;
      setDialog({ ...context, stage: "loading", statuses: {} });
      translationPreview(token, projectId, targetLanguage)
        .then((preview) => {
          if (request === sequence.current)
            setDialog({ ...context, stage: "prompt", preview, statuses: {} });
        })
        .catch(() => {
          if (request === sequence.current)
            setDialog({
              ...context,
              stage: "error",
              statuses: {},
              error: "translation_preview_failed",
            });
        });
    };
    window.addEventListener("kosmo:translate-project", manual);
    return () => window.removeEventListener("kosmo:translate-project", manual);
  }, [language, token]);

  useEffect(() => () => controller.current?.abort(), []);

  async function refresh(projectId: string) {
    const [documents, specs] = await Promise.all([
      fetchDocuments(token!, projectId),
      fetchSpecs(token!, projectId),
    ]);
    publishTranslatedDocuments(projectId, documents);
    localStorage.setItem(`kosmo.mock.specs.${projectId}`, JSON.stringify(specs));
    window.dispatchEvent(new CustomEvent("kosmo:specs_updated", { detail: { projectId, specs } }));
    await qc.invalidateQueries({ queryKey: ["projects"] });
    onTranslated();
  }

  async function start() {
    if (!dialog?.preview || !token || busy.current) return;
    const check = { projectId: dialog.projectId, blocked: false };
    window.dispatchEvent(new CustomEvent("kosmo:translation-check", { detail: check }));
    if (check.blocked) {
      setDialog({ ...dialog, error: "translation_save_first" });
      return;
    }
    const snapshot = dialog;
    busy.current = true;
    controller.current = new AbortController();
    setDialog({
      ...snapshot,
      stage: "working",
      error: undefined,
      errorDetails: undefined,
      statuses: {},
    });
    let committed = false;
    try {
      // Empty batches use the same version check and atomic language update,
      // but the backend does not call a translator when there are no documents.
      await streamTranslation(
        token,
        snapshot.projectId,
        snapshot.preview!,
        controller.current.signal,
        (event) => {
          if (event.type === "complete") committed = true;
          setDialog(
            (current) =>
              current && {
                ...current,
                stage: event.type === "saving" || event.type === "complete" ? "saving" : "working",
                statuses:
                  event.type === "document"
                    ? { ...current.statuses, [String(event.id)]: String(event.status) }
                    : current.statuses,
              },
          );
        },
      );
      await refresh(snapshot.projectId);
      setDialog({ ...snapshot, stage: "complete", statuses: {}, committed: true });
    } catch (error) {
      setDialog({
        ...snapshot,
        stage: "error",
        statuses: {},
        committed,
        errorDetails: error instanceof TranslationStreamError ? error.details : undefined,
        error: committed
          ? "translation_refresh_failed"
          : error instanceof Error
            ? error.message
            : "translation_failed",
      });
    } finally {
      busy.current = false;
      controller.current = null;
    }
  }

  if (!dialog) return null;
  const close = () => {
    if (!busy.current) {
      sequence.current++;
      setDialog(null);
    }
  };
  return (
    <TranslationDialogView
      dialog={dialog}
      onClose={close}
      onStart={start}
      onConfigure={() => {
        close();
        onConfigure(dialog.projectId);
      }}
      onRetry={async () => {
        if (dialog.committed) {
          try {
            await refresh(dialog.projectId);
            setDialog({ ...dialog, stage: "complete", error: undefined });
          } catch {
            /* Retain the committed result and offer refresh again. */
          }
        } else
          window.dispatchEvent(
            new CustomEvent("kosmo:translate-project", {
              detail: {
                projectId: dialog.projectId,
                targetLanguage: dialog.targetLanguage ?? dialog.preview?.target_language,
                intent: dialog.intent,
              },
            }),
          );
      }}
    />
  );
}
