import { useState, useEffect, useRef, useCallback } from "react";
import "@tumaet/apollon/style.css";
import {
  FileText,
  Sparkles,
  Copy,
  Download,
  Maximize2,
  Minimize2,
  Save,
  PanelLeft,
  MessageSquare,
  Layers,
  Loader2,
  CheckCircle2,
  Box,
  RefreshCw,
  Lock,
} from "lucide-react";
import type { DocKey } from "@/lib/types";
import { IconBtn, Badge } from "@/components/kosmo/common";
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api/client";
import { useTranslation } from "react-i18next";

/**
 * ApollonDesignEditor — replaces the markdown PhaseEditor for the "design" phase.
 *
 * It dynamically imports @tumaet/apollon (standalone build that bundles its own
 * React 18 internally) and mounts an interactive class-diagram canvas.
 *
 * The diagram model (JSON) is loaded from the backend API (DB) and cached in localStorage.
 */
export function ApollonDesignEditor({
  projectId,
  specId,
  specName,
  chatOpen,
  onToggleChat,
  outlineOpen,
  onToggleOutline,
  onRegenerate,
  isGenerated,
  readOnly = false,
}: {
  projectId: string;
  specId: string | null;
  specName: string | null;
  chatOpen: boolean;
  onToggleChat: () => void;
  outlineOpen: boolean;
  onToggleOutline: () => void;
  onRegenerate?: () => void;
  isGenerated: boolean;
  readOnly?: boolean;
}) {
  const { session } = useAuth();
  const { t } = useTranslation();
  const token = session?.access_token ?? null;
  const scopeKey = specId ? `${specId}_design` : "design";
  const containerRef = useRef<HTMLDivElement>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const editorRef = useRef<any>(null);
  const [loading, setLoading] = useState(true);
  const [loadedFromBackend, setLoadedFromBackend] = useState(false);
  const isContentReady = isGenerated || loadedFromBackend;

  const [dirty, setDirty] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [showToast, setShowToast] = useState(false);
  const [toastMessage, setToastMessage] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const seedRef = useRef<string>("");
  const userInteracted = useRef(false);

  const storageKey = `kosmo.apollon.${projectId}.${scopeKey}`;

  // The generation may finish while this editor is still mounted behind its dialog.
  useEffect(() => {
    const onGeneratedModel = (event: Event) => {
      const { key, value } = (event as CustomEvent<{ key: string; value: string }>).detail ?? {};
      if (key !== storageKey || !value) return;
      try {
        const model = JSON.parse(value);
        if (!Array.isArray(model.nodes) || !model.nodes.length) return;
        userInteracted.current = false;
        if (editorRef.current) {
          editorRef.current.model = model;
          seedRef.current = JSON.stringify(editorRef.current.model);
          requestAnimationFrame(() => editorRef.current?.fitView({ padding: 0.12, duration: 0 }));
        }
        setDirty(false);
        setLoadedFromBackend(true);
      } catch (error) {
        console.warn("Could not apply generated diagram:", error);
      }
    };
    window.addEventListener("kosmo:local", onGeneratedModel);
    return () => window.removeEventListener("kosmo:local", onGeneratedModel);
  }, [storageKey]);

  // Hydration effect para cuando se abre el proyecto en modo incógnito o en otra PC.
  useEffect(() => {
    if (isGenerated || !token) return;
    if (localStorage.getItem(storageKey)) {
      setLoadedFromBackend(true);
      return;
    }

    let mounted = true;
    const specQuery = specId ? `?spec_id=${specId}` : "";
    apiClient
      .get<{ content: string | null; generated: boolean }>(
        `/projects/${projectId}/documents/design${specQuery}`,
        token,
      )
      .then((res) => {
        if (!mounted) return;
        // Si la BD dice que está generado, O si de hecho hay contenido (para fix de un bug previo del backend)
        if (res?.generated || res?.content) {
          const dispatchLocal = () => {
            const genKey = `kosmo.mock.generated.${projectId}`;
            const existing = JSON.parse(localStorage.getItem(genKey) || "{}");
            localStorage.setItem(genKey, JSON.stringify({ ...existing, [scopeKey]: true }));
            window.dispatchEvent(
              new CustomEvent("kosmo:local", {
                detail: { key: genKey, value: { ...existing, [scopeKey]: true } },
              }),
            );
          };

          try {
            if (res.content) {
              let dbModel: Record<string, unknown> | null = null;
              try {
                dbModel =
                  typeof res.content === "string"
                    ? JSON.parse(res.content)
                    : (res.content as Record<string, unknown>);
              } catch {
                // Ignore parse error, it might be raw Markdown from the AI
              }

              if (dbModel && Array.isArray(dbModel.nodes) && dbModel.nodes.length > 0) {
                localStorage.setItem(storageKey, JSON.stringify(dbModel));
                setLoadedFromBackend(true);
                dispatchLocal();
              } else {
                // Might be Semantic JSON (either valid JSON object or raw markdown string)
                import("@/lib/apollon-parser").then(({ parseApollonDesign }) => {
                  try {
                    const parsed = parseApollonDesign(
                      typeof res.content === "string" ? res.content : JSON.stringify(res.content),
                    );
                    if (parsed && Array.isArray(parsed.nodes) && parsed.nodes.length > 0) {
                      localStorage.setItem(storageKey, JSON.stringify(parsed));
                      setLoadedFromBackend(true);
                      dispatchLocal();
                    } else {
                      dispatchLocal(); // Fallback anyway to show empty grid instead of text
                    }
                  } catch {
                    dispatchLocal(); // Fallback anyway
                  }
                });
                return; // Wait for async parser
              }
            } else {
              dispatchLocal();
            }
          } catch (err) {
            console.error("Error hydrating design:", err);
          }
        }
      })
      .catch((err) => console.warn("Could not hydrate design from backend:", err));

    return () => {
      mounted = false;
    };
  }, [isGenerated, token, projectId, specId, scopeKey, storageKey]);

  // Mount / unmount the Apollon editor
  useEffect(() => {
    let destroyed = false;

    if (!isContentReady) {
      setLoading(false);
      return;
    }

    if (!containerRef.current) return;

    setLoading(true);

    // Helper: initialize the Apollon editor with a given model
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const mountEditor = (apollon: any, model: any) => {
      if (destroyed || !containerRef.current) return;

      const { ApollonEditor, UMLDiagramType, ApollonMode, Locale } = apollon;

      const options: Record<string, unknown> = {
        type: UMLDiagramType.ClassDiagram,
        mode: ApollonMode.Modelling,
        locale: Locale.en,
      };
      if (model) {
        options.model = model;
      }

      const editor = new ApollonEditor(containerRef.current!, options);
      editorRef.current = editor;

      // Apollon mounts React Flow asynchronously. Fit once it has its viewport.
      let fitAttempts = 0;
      const fitLoadedDiagram = () => {
        if (destroyed || editorRef.current !== editor) return;
        if (editor.getViewport()) {
          editor.fitView({ padding: 0.12, duration: 0 });
        } else if (++fitAttempts < 60) {
          requestAnimationFrame(fitLoadedDiagram);
        }
      };
      requestAnimationFrame(fitLoadedDiagram);

      // Capture the exact initial model state generated by Apollon to avoid false dirty flags
      seedRef.current = JSON.stringify(editor.model);

      const markInteracted = () => {
        userInteracted.current = true;
      };
      containerRef.current?.addEventListener("pointerdown", markInteracted, { once: true });
      containerRef.current?.addEventListener("keydown", markInteracted, { once: true });

      // Auto-save on every model change
      editor.subscribeToModelChange((m: unknown) => {
        const currentJson = JSON.stringify(m);
        if (!userInteracted.current) {
          seedRef.current = currentJson;
          setDirty(false);
          return;
        }

        if (currentJson === seedRef.current) {
          setDirty(false);
          return;
        }

        try {
          localStorage.setItem(storageKey, currentJson);
        } catch {
          /* quota exceeded — silently skip */
        }
        setDirty(true);
      });

      setLoading(false);
    };

    const BLANK_MODEL = {
      version: "4.0.0",
      id: crypto.randomUUID(),
      type: "ClassDiagram",
      title: "Blank Diagram",
      nodes: [],
      edges: [],
      assessments: {},
    };

    // Dynamic import to avoid loading ~2.4 MB upfront
    import("@tumaet/apollon").then(async (apollon) => {
      if (destroyed) return;

      // 1) Try localStorage first (fast, avoids network round-trip)
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      let savedModel: any = null;
      try {
        const raw = localStorage.getItem(storageKey);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed && Array.isArray(parsed.nodes) && parsed.nodes.length > 0) {
            savedModel = parsed;
          }
        }
      } catch {
        /* ignore corrupt data */
      }

      // 2) If no localStorage data, fetch from backend API (database)
      if (!savedModel && token) {
        try {
          const specQuery = specId ? `?spec_id=${specId}` : "";
          const res = await apiClient.get<{ content: string | null; generated: boolean }>(
            `/projects/${projectId}/documents/design${specQuery}`,
            token,
          );
          if (destroyed) return;

          if (res?.content) {
            let dbModel: Record<string, unknown> | null = null;
            try {
              dbModel =
                typeof res.content === "string"
                  ? JSON.parse(res.content)
                  : (res.content as Record<string, unknown>);
            } catch {
              // Ignore parse error, it might be raw Markdown
            }

            if (dbModel && Array.isArray(dbModel.nodes) && dbModel.nodes.length > 0) {
              savedModel = dbModel;
              try {
                localStorage.setItem(storageKey, JSON.stringify(savedModel));
              } catch {}
            } else {
              // Fallback: DB contains Semantic JSON or Markdown
              try {
                const { parseApollonDesign } = await import("@/lib/apollon-parser");
                const parsed = parseApollonDesign(
                  typeof res.content === "string" ? res.content : JSON.stringify(res.content),
                );
                if (parsed && Array.isArray(parsed.nodes) && parsed.nodes.length > 0) {
                  savedModel = parsed;
                  try {
                    localStorage.setItem(storageKey, JSON.stringify(parsed));
                  } catch {}
                }
              } catch (e) {
                // ignore
              }
            }
          }
        } catch (err) {
          console.warn("Could not fetch design from backend:", err);
        }
      }

      if (destroyed) return;

      const checkAndMount = () => {
        if (destroyed || !containerRef.current) return;

        // Wait until the container has actual dimensions (DOM layout is fully painted)
        if (containerRef.current.clientWidth === 0 || containerRef.current.clientHeight === 0) {
          requestAnimationFrame(checkAndMount);
          return;
        }

        const cloneModel = () => JSON.parse(JSON.stringify(savedModel || BLANK_MODEL));

        let retries = 0;
        const attemptMount = () => {
          if (destroyed || !containerRef.current) return;

          try {
            if (editorRef.current) {
              editorRef.current.destroy();
            }
          } catch (e) {
            console.warn("Could not destroy Apollon editor:", e);
          }

          let threwError = false;
          try {
            mountEditor(apollon, cloneModel());
          } catch (e) {
            console.warn("Could not mount Apollon editor (likely CSS missing):", e);
            threwError = true;
          }

          // Check if it threw an error OR if Apollon assigned 0x0 dimensions (CSS not fully applied)
          let hasZeroBoxes = false;
          if (
            !threwError &&
            editorRef.current &&
            editorRef.current.model &&
            Array.isArray(editorRef.current.model.nodes)
          ) {
            hasZeroBoxes = editorRef.current.model.nodes.some(
              (n: { width?: number; measured?: { width?: number } }) =>
                n.width === 0 || n.measured?.width === 0,
            );
          }

          if ((threwError || hasZeroBoxes) && retries < 20) {
            retries++;
            setTimeout(attemptMount, 150); // Retry after 150ms
            return;
          }
        };

        attemptMount();
      };

      requestAnimationFrame(checkAndMount);
    });

    return () => {
      destroyed = true;
      editorRef.current?.destroy();
      editorRef.current = null;
    };
  }, [storageKey, isGenerated, isContentReady, token, projectId, specId]);

  // Manual save (explicit click — model is already auto-persisted, this is UX feedback)
  const onSave = useCallback(async () => {
    if (isSaving || !editorRef.current || readOnly) return;
    const json = JSON.stringify(editorRef.current.model);
    try {
      localStorage.setItem(storageKey, json);
    } catch {}

    setIsSaving(true);
    try {
      await apiClient.put(
        `/projects/${projectId}/documents/design`,
        { content: json, spec_id: specId || null },
        token,
      );
      seedRef.current = json;
      userInteracted.current = false;
      setDirty(false);
      setToastMessage(t("common.saved", "Guardado exitosamente"));
      setShowToast(true);
      setTimeout(() => setShowToast(false), 2000);
    } catch (err) {
      console.error("Error guardando diseño:", err);
      setDirty(false);
    } finally {
      setIsSaving(false);
    }
  }, [isSaving, projectId, specId, token, storageKey, t, readOnly]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (dirty && !isSaving) {
          onSave();
        }
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [dirty, isSaving, onSave]);

  // Export as SVG
  const onExportSvg = useCallback(async () => {
    if (!editorRef.current) return;
    try {
      const svg = await editorRef.current.exportAsSVG();
      const blob = new Blob([svg], { type: "image/svg+xml" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `design-${specName ?? "diagram"}.svg`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error("Failed to export SVG:", err);
    }
  }, [specName]);

  // Copy model JSON to clipboard
  const onCopyModel = useCallback(() => {
    if (!editorRef.current) return;
    const json = JSON.stringify(editorRef.current.model, null, 2);
    navigator.clipboard?.writeText(json);
    setToastMessage(t("common.copied", "Copiado exitosamente"));
    setShowToast(true);
    setTimeout(() => setShowToast(false), 2000);
  }, [t]);

  return (
    <>
      {expanded && (
        <div
          className="fixed inset-0 z-40 bg-slate-900/40 backdrop-blur-sm"
          onClick={() => setExpanded(false)}
        />
      )}
      <div
        className={
          expanded
            ? "fixed inset-8 z-50 rounded-2xl border border-border bg-card shadow-2xl flex flex-col"
            : "rounded-2xl border border-border bg-card shadow-sm overflow-hidden flex flex-col h-full min-h-0"
        }
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-5 py-3 shrink-0">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-emerald-600" />
            <span className="text-sm font-semibold text-slate-800">{t("workspace.diagram")}</span>
            {specName && <span className="text-[11px] text-slate-400">· {specName}</span>}
            {dirty && (
              <div
                className="h-2.5 w-2.5 rounded-full bg-amber-500 flex-shrink-0"
                title={t("editor.unsavedChanges")}
              />
            )}
          </div>
          <div className="flex items-center gap-1">
            {!expanded && (
              <>
                <button
                  onClick={onToggleChat}
                  title={chatOpen ? t("workspace.closeChat") : t("workspace.openChat")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium ${chatOpen ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100"}`}
                >
                  <MessageSquare className="h-3.5 w-3.5" /> {t("workspace.chat")}
                </button>
                <div className="mx-1 h-5 w-px bg-slate-200" />
              </>
            )}
            {onRegenerate && (
              <button
                onClick={onRegenerate}
                disabled={readOnly}
                title={
                  readOnly
                    ? "Solo lectura durante la generación de código"
                    : t("design.regenerateTooltip", "Regenerate design diagram with AI")
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/90 dark:bg-indigo-950/80 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 dark:text-indigo-300 shadow-2xs hover:bg-indigo-100 dark:hover:bg-indigo-900 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed mr-1"
              >
                <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
                <span>{t("design.regenerateDesign", "Regenerate Design")}</span>
              </button>
            )}
            {readOnly && (
              <span className="inline-flex items-center gap-1 rounded-md bg-amber-50 border border-amber-200 px-2 py-1 text-[10px] font-semibold text-amber-700 mr-1">
                <Lock className="h-3 w-3 text-amber-600" /> Solo lectura
              </span>
            )}
            <IconBtn title={t("common.copy")} onClick={onCopyModel}>
              <Copy className="h-4 w-4" />
            </IconBtn>
            <IconBtn title={t("common.download")} onClick={onExportSvg}>
              <Download className="h-4 w-4" />
            </IconBtn>
            <div className="mx-1 h-5 w-px bg-slate-200" />
            <IconBtn
              title={expanded ? t("common.restore") : t("common.expand")}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
            </IconBtn>
            {dirty && (
              <button
                onClick={onSave}
                disabled={isSaving || readOnly}
                className="ml-1 inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
              >
                {isSaving ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                {t("common.save")}
              </button>
            )}
          </div>
        </div>

        {/* Canvas container */}
        <div className="flex-1 min-h-0 relative">
          {loading && isGenerated && (
            <div className="absolute inset-0 z-10 grid place-items-center bg-white/80 backdrop-blur-sm">
              <div className="flex flex-col items-center gap-3">
                <Loader2 className="h-8 w-8 text-indigo-500 animate-spin" />
                <span className="text-sm text-slate-500 font-medium">
                  {t("status.loadingDiagramEditor", "Cargando editor de diagramas…")}
                </span>
              </div>
            </div>
          )}
          {!isContentReady && !loading && (
            <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-card text-center p-6">
              <div className="h-16 w-16 mb-4 rounded-2xl bg-indigo-50 border border-indigo-100 flex items-center justify-center">
                <Box className="h-8 w-8 text-indigo-400" />
              </div>
              <h3 className="text-lg font-medium text-slate-800">
                {t("status.emptyDiagram", "Empty diagram")}
              </h3>
              <p className="mt-1 text-sm text-slate-500 max-w-sm">
                {t(
                  "status.emptyDiagramDesc",
                  'Este diagrama aún no ha sido generado. Usa el botón "Generar" en la parte inferior para que la IA proponga la arquitectura inicial.',
                )}
              </p>
            </div>
          )}
          {isContentReady && (
            <div
              ref={containerRef}
              className="h-full w-full apollon-editor"
              style={{ minHeight: "400px" }}
            />
          )}
          {showToast && (
            <div className="absolute bottom-8 left-1/2 -translate-x-1/2 z-50 rounded-full bg-slate-800 text-white px-4 py-2 text-sm shadow-lg flex items-center gap-2 animate-in fade-in slide-in-from-bottom-4 duration-300">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" /> {toastMessage}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
