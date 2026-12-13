import { useContext, useEffect, useRef, useState } from "react";
import { QueryClientContext } from "@tanstack/react-query";
import {
  Bot,
  Eye,
  Sparkles,
  CheckCircle2,
  Loader2,
  X,
  Check,
  AlertTriangle,
  Settings2,
  KeyRound,
  ExternalLink,
} from "lucide-react";
import { Badge } from "@/components/kosmo/common";
import { streamDiscovery, type Evaluation } from "@/lib/api/api";
import { useTranslation } from "react-i18next";
import { useProviderCatalog } from "@/hooks/use-provider-catalog";
import { formatLLMError, type FormattedLLMError } from "@/lib/error-formatter";

function formatLiveStatus(status: string, isEn: boolean): string {
  if (!status) return "";
  if (!isEn) return status;
  return status
    .replace(
      /^Agente Creador \(Iteración (\d+)\): Subsanando observaciones del Revisor\.\.\./i,
      "Creator Agent (Iteration $1): Addressing reviewer feedback...",
    )
    .replace(
      /^Agente Creador: Redactando propuesta inicial de (.+?)\.\.\./i,
      "Creator Agent: Drafting initial proposal...",
    )
    .replace(
      /^Agente Revisor: Evaluando entrega \(Iteración (\d+)\) contra la rúbrica oficial\.\.\./i,
      "Reviewer Agent: Evaluating submission (Iteration $1) against rubric...",
    )
    .replace(
      /^Agente Revisor: Se detectaron observaciones en la Iteración (\d+)\. Solicitando corrección al Creador\.\.\./i,
      "Reviewer Agent: Observations found in Iteration $1. Requesting changes from Creator...",
    )
    .replace(
      /^Agente Creador: Detectado límite de tokens\. Extendiendo borrador \(Bloque (\d+)\)\.\.\./i,
      "Creator Agent: Token limit reached. Extending draft (Part $1)...",
    )
    .replace(
      /^Agente Revisor: Rúbrica de calidad 100% satisfecha\. Especificación aprobada\./i,
      "Reviewer Agent: Quality rubric 100% satisfied. Specification approved.",
    )
    .replace(
      /^Límite máximo de iteraciones alcanzado\. Finalizando con la mejor propuesta disponible\./i,
      "Maximum iterations reached. Finalizing with best available draft.",
    )
    .replace(/^Paso (\d+): Pre-cargando contexto.*$/i, "Step $1: Loading context...")
    .replace(/^Paso (\d+): Guardando.*$/i, "Step $1: Saving artifacts...")
    .replace(/Cargando roadmap y dependencias\.\.\./i, "Loading roadmap and dependencies...")
    .replace(/Cargando brief de descubrimiento\.\.\./i, "Loading discovery brief...")
    .replace(/Cargando contexto del proyecto\.\.\./i, "Loading project context...")
    .replace(/Guardando brief\.\.\./i, "Saving brief...")
    .replace(/Guardando roadmap\.\.\./i, "Saving roadmap...")
    .replace(/Guardando requisitos\.\.\./i, "Saving requirements...")
    .replace(/Guardando specs\.\.\./i, "Saving specs...")
    .replace(/Descomponiendo specs\.\.\./i, "Decomposing specs...")
    .replace(/\(Iteración (\d+)\)/gi, "(Iteration $1)")
    .replace(/Iteración (\d+)/gi, "Iteration $1")
    .replace(/Iteración/gi, "Iteration");
}

function formatExplanation(text: string | undefined, isEn: boolean): string {
  if (!text) return "";
  if (!isEn) return text;
  return text
    .replace(
      /Especificación generada y verificada correctamente\./gi,
      "Specification generated and verified successfully.",
    )
    .replace(/Rúbrica de calidad 100% satisfecha\./gi, "Quality rubric 100% satisfied.")
    .replace(/Verificación estructural/gi, "Structural verification")
    .replace(/\(Iteración (\d+)\)/gi, "(Iteration $1)")
    .replace(/Iteración (\d+)/gi, "Iteration $1");
}

function formatToLabel(toLabel: string, isEn: boolean): string {
  if (!toLabel || !isEn) return toLabel;
  return toLabel
    .replace(/Especificaciones del Producto/gi, "Product Specifications")
    .replace(/Brief de Descubrimiento/gi, "Discovery Brief")
    .replace(/Brief inicial y contexto del proyecto\.?/gi, "Initial brief and project context.")
    .replace(/Descubrimiento/gi, "Discovery")
    .replace(/Hoja de Ruta/gi, "Roadmap")
    .replace(/Historias de usuario y funcionalidades\.?/gi, "User stories and features.")
    .replace(/Objetivo y alcance\.?/gi, "Scope and goals.")
    .replace(/Visión General/gi, "Overview")
    .replace(/Visión/gi, "Vision")
    .replace(/Requerimientos/gi, "Requirements")
    .replace(/Requisitos/gi, "Requirements")
    .replace(/Árbol de Directorios/gi, "Directory Tree")
    .replace(/Documento de Arquitectura/gi, "Architecture Document")
    .replace(/Generación de Código|Construir Solución/gi, "Code Generation")
    .replace(/Código/gi, "Code");
}

export function AgentWorkingModal({
  mode,
  toLabel,
  onDone,
  onCancel,
  sseToken,
  sseProjectId,
  sseProvider,
  sseModel,
  sseDocKey,
  sseSpecId,
  onOpenAgents,
  onOpenApiKeys,
}: {
  mode: "generate" | "regenerate" | "generate-specs";
  toLabel: string;
  onDone: (content?: string) => void;
  onCancel: () => void;
  sseToken?: string | null;
  sseProjectId?: string;
  sseProvider?: string;
  sseModel?: string;
  sseDocKey?: string;
  sseSpecId?: string | null;
  onOpenAgents?: () => void;
  onOpenApiKeys?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const catalog = useProviderCatalog();
  const queryClient = useContext(QueryClientContext);
  const sseTokenRef = useRef(sseToken);
  const tRef = useRef(t);
  useEffect(() => {
    sseTokenRef.current = sseToken;
  }, [sseToken]);
  useEffect(() => {
    tRef.current = t;
  }, [t]);
  const hasSseToken = Boolean(sseToken);
  // SSE real solo si hay sesión, proyecto, proveedor y modelo configurados.
  const useSSE = !!(hasSseToken && sseProjectId && sseProvider && sseModel);
  const notConfigured = !useSSE;

  // SSE state
  const [sseEvaluations, setSseEvaluations] = useState<Evaluation[]>([]);
  const [sseFinished, setSseFinished] = useState(false);
  const [sseContent, setSseContent] = useState<string | null>(null);
  const [sseError, setSseError] = useState<unknown>(null);
  const [liveStatus, setLiveStatus] = useState<string>(t("agentWorking.startingAgent"));
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Timer effect
  useEffect(() => {
    if (sseFinished || sseError || !useSSE) return;
    const interval = setInterval(() => {
      setElapsedSeconds((s) => s + 1);
    }, 1000);
    return () => clearInterval(interval);
  }, [sseFinished, sseError, useSSE]);

  const verb = mode === "regenerate" ? t("workspace.regenerating") : t("workspace.generating");

  // SSE connection
  useEffect(() => {
    const activeToken = sseTokenRef.current;
    if (!useSSE || !activeToken || !sseProjectId || !sseProvider || !sseModel) return;

    setSseFinished(false);
    setSseError(null);
    setSseEvaluations([]);
    setSseContent("");
    setElapsedSeconds(0);
    setLiveStatus(tRef.current("agentWorking.processingRequirements"));

    let disposed = false;
    // Defer startup so React StrictMode cleanup does not launch a duplicate request.
    queueMicrotask(() => {
      if (disposed) return;
      const ctrl = streamDiscovery(
        activeToken,
        sseProjectId,
        sseProvider,
        sseModel,
        sseDocKey || "brief",
        (evaluation) => {
          setSseEvaluations((prev) => [...prev, evaluation]);
          setLiveStatus(tRef.current("agentWorking.evaluatingRubric"));
        },
        async (data) => {
          if (disposed) return;
          if (data.evaluations && Array.isArray(data.evaluations) && data.evaluations.length > 0) {
            setSseEvaluations(data.evaluations);
          }
          if (sseDocKey === "specs") {
            setSseContent(data.specs ? JSON.stringify(data.specs) : "");
          } else if (sseDocKey === "design") {
            const designDiagramContent = (data.content as string) || "";
            const designFilesContent = (data.design_files as string) || "";
            const win = window as unknown as Record<string, unknown>;
            win.__kosmo_design_files = designFilesContent;
            try {
              const { publishGeneratedDesign } = await import("@/lib/generated-design");
              if (disposed) return;
              setSseContent(
                publishGeneratedDesign(
                  sseProjectId,
                  sseSpecId,
                  designDiagramContent,
                  designFilesContent,
                ),
              );
            } catch (error) {
              setSseError(error instanceof Error ? error.message : String(error));
              setSseFinished(true);
              return;
            }
          } else {
            setSseContent((data.content as string) || "");
          }
          setSseFinished(true);
          setLiveStatus(tRef.current("agentWorking.generationCompleted"));
          void queryClient?.invalidateQueries({ queryKey: ["projects"] });
          void queryClient?.invalidateQueries({ queryKey: ["project", sseProjectId] });
        },
        (error) => {
          setSseError(error);
          setSseFinished(true);
        },
        sseSpecId,
        (msg) => {
          setLiveStatus(msg);
        },
      );
      abortRef.current = ctrl;
    });
    return () => {
      disposed = true;
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [
    useSSE,
    hasSseToken,
    sseProjectId,
    sseProvider,
    sseModel,
    sseDocKey,
    sseSpecId,
    mode,
    queryClient,
  ]);

  // Auto scroll
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [sseEvaluations, liveStatus]);

  const formattedError: FormattedLLMError | null = sseError
    ? formatLLMError(sseError, t, i18n.language, catalog)
    : null;

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-900/40 backdrop-blur-sm p-4">
      <div className="w-full max-w-lg rounded-2xl bg-card shadow-2xl border border-border overflow-hidden animate-in fade-in zoom-in-95 duration-200">
        {/* ── Header ── */}
        <div className="px-5 py-4 border-b border-border flex items-center gap-3">
          <div
            className={`grid h-9 w-9 place-items-center rounded-md ${
              notConfigured
                ? "bg-amber-50 text-amber-600"
                : sseError
                  ? "bg-red-50 text-red-600"
                  : "bg-indigo-50 text-indigo-600"
            }`}
          >
            {notConfigured ? (
              <AlertTriangle className="h-4 w-4" />
            ) : sseError ? (
              <AlertTriangle className="h-4 w-4" />
            ) : sseFinished ? (
              <CheckCircle2 className="h-4 w-4" />
            ) : (
              <Sparkles className="h-4 w-4" />
            )}
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="text-sm font-semibold text-slate-800 tracking-tight flex items-center gap-2">
              <span>
                {notConfigured
                  ? t("workspace.agentNotConfiguredTitle", "Agente no configurado")
                  : formattedError
                    ? formattedError.title
                    : sseFinished
                      ? t("workspace.proposalReady", "Propuesta lista")
                      : `${verb}…`}
              </span>
              {!sseFinished && !sseError && !notConfigured && (
                <span className="text-[11px] font-mono bg-indigo-50 text-indigo-600 px-2 py-0.5 rounded-full border border-indigo-100">
                  {Math.floor(elapsedSeconds / 60)
                    .toString()
                    .padStart(2, "0")}
                  :{(elapsedSeconds % 60).toString().padStart(2, "0")}s
                </span>
              )}
            </h3>
            <p className="text-xs text-muted-foreground truncate">
              {formatToLabel(toLabel, i18n.language.startsWith("en"))}
            </p>
          </div>
          {!sseFinished && !sseError && !notConfigured && (
            <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />
          )}
        </div>

        {/* ── Body ── */}
        <div
          ref={scrollRef}
          className="max-h-96 overflow-y-auto px-5 py-4 space-y-1 bg-slate-50/50"
        >
          {notConfigured ? (
            /* ── Advertencia: falta configuración (nunca mock) ── */
            <div className="flex flex-col items-center justify-center py-10 text-center">
              <div className="grid h-12 w-12 place-items-center rounded-full bg-amber-100 text-amber-600 mb-3">
                <AlertTriangle className="h-6 w-6" />
              </div>
              <h4 className="text-sm font-semibold text-amber-800 mb-1">
                {t("workspace.agentNotConfiguredTitle", "Agente no configurado")}
              </h4>
              <p className="text-xs text-amber-700 max-w-xs leading-relaxed mb-4">
                {t(
                  "workspace.agentNotConfiguredDesc",
                  "No hay proveedor/modelo configurado para esta etapa o falta la API key. Configúralos antes de generar.",
                )}
              </p>
              <div className="flex flex-col gap-2 w-full max-w-xs">
                {onOpenAgents && (
                  <button
                    onClick={onOpenAgents}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
                  >
                    <Settings2 className="h-3.5 w-3.5" />
                    {t("workspace.configureAgent", "Configurar agente")}
                  </button>
                )}
                {onOpenApiKeys && (
                  <button
                    onClick={onOpenApiKeys}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-border bg-card px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <KeyRound className="h-3.5 w-3.5" />
                    {t("workspace.goToApiKeys", "Ir a API Keys")}
                  </button>
                )}
              </div>
            </div>
          ) : (
            <>
              {/* Evaluaciones ya registradas */}
              {sseEvaluations.map((ev, evIdx) => {
                const passed = ev.criteria?.filter((c) => c.passed).length ?? 0;
                const total = ev.criteria?.length ?? 0;
                const isLast = evIdx === sseEvaluations.length - 1;
                const showReviewer = !isLast || sseFinished || ev.result !== "unknown";

                return (
                  <div key={ev.iteration}>
                    <div className="flex items-center gap-2 pt-3 pb-2">
                      <div className="h-px flex-1 bg-slate-200" />
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                        {i18n.language.startsWith("en")
                          ? `Iteration ${ev.iteration + 1}`
                          : `Iteración ${ev.iteration + 1}`}
                      </span>
                      <div className="h-px flex-1 bg-slate-200" />
                    </div>

                    {/* Creator */}
                    <div className="flex items-start gap-2.5 py-1.5">
                      <div className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-violet-100 text-violet-700">
                        <Bot className="h-3.5 w-3.5" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-violet-600 mb-0.5">
                          {t("agentWorking.creator")}
                        </div>
                        <div className="inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border bg-card border-border text-slate-700">
                          {ev.iteration === 0
                            ? t("agentWorking.generatingInitialContent")
                            : t("agentWorking.correctingFromReviewer")}
                        </div>
                      </div>
                    </div>

                    {/* Reviewer */}
                    {showReviewer && (
                      <div className="flex items-start gap-2.5 py-1.5">
                        <div
                          className={`grid h-7 w-7 shrink-0 place-items-center rounded-md ${
                            ev.result === "satisfied"
                              ? "bg-emerald-100 text-emerald-700"
                              : "bg-amber-100 text-amber-700"
                          }`}
                        >
                          <Eye className="h-3.5 w-3.5" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div
                            className={`text-[10px] font-semibold uppercase tracking-wider mb-0.5 ${
                              ev.result === "satisfied" ? "text-emerald-600" : "text-amber-600"
                            }`}
                          >
                            {t("agentWorking.reviewer")}
                          </div>
                          <div
                            className={`inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border ${
                              ev.result === "satisfied"
                                ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                                : "bg-amber-50 border-amber-200 text-amber-900"
                            }`}
                          >
                            <div className="flex items-center gap-2 flex-wrap">
                              <span>
                                {formatExplanation(ev.explanation, i18n.language.startsWith("en"))}
                              </span>
                              <Badge tone={ev.result === "satisfied" ? "green" : "amber"}>
                                {ev.result === "satisfied" ? (
                                  <CheckCircle2 className="h-3 w-3 mr-0.5" />
                                ) : (
                                  <AlertTriangle className="h-3 w-3 mr-0.5" />
                                )}
                                {t("agentWorking.criteria", { passed, total })}
                              </Badge>
                            </div>
                            {ev.criteria?.filter((c) => !c.passed).length > 0 && (
                              <ul className="mt-1.5 space-y-0.5">
                                {ev.criteria
                                  .filter((c) => !c.passed)
                                  .map((c, j) => (
                                    <li
                                      key={j}
                                      className="flex items-start gap-1 text-[11px] text-amber-800"
                                    >
                                      <span className="shrink-0 mt-px">⚠</span>
                                      <span>{c.gap || c.name}</span>
                                    </li>
                                  ))}
                              </ul>
                            )}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}

              {/* Iteración activa en progreso (cuando aún no ha terminado) */}
              {!sseFinished && !sseError && (
                <div>
                  <div className="flex items-center gap-2 pt-3 pb-2">
                    <div className="h-px flex-1 bg-slate-200" />
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-indigo-500 font-medium">
                      {i18n.language.startsWith("en")
                        ? `Iteration ${sseEvaluations.length + 1}`
                        : `Iteración ${sseEvaluations.length + 1}`}
                    </span>
                    <div className="h-px flex-1 bg-slate-200" />
                  </div>

                  <div className="flex items-start gap-2.5 py-1.5">
                    <div className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-violet-100 text-violet-700">
                      <Bot className="h-3.5 w-3.5" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="text-[10px] font-semibold uppercase tracking-wider text-violet-600 mb-0.5">
                        {t("agentWorking.creator")}
                      </div>
                      <div className="inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border bg-card border-border text-slate-700">
                        <p>
                          {sseEvaluations.length === 0
                            ? t("agentWorking.generatingInitialContent")
                            : t("agentWorking.correctingFromReviewer")}
                        </p>
                        {liveStatus && (
                          <div className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-500 bg-slate-100 rounded-md px-2 py-1 w-fit">
                            <Loader2 className="h-3 w-3 animate-spin text-indigo-500 shrink-0" />
                            <span className="truncate max-w-xs">
                              {formatLiveStatus(liveStatus, i18n.language.startsWith("en"))}
                            </span>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {formattedError && (
                <div className="mt-4 p-4 rounded-xl bg-red-50/90 border border-red-200/90 shadow-xs animate-in fade-in slide-in-from-bottom-2">
                  <div className="flex items-start gap-3">
                    <div className="grid h-8 w-8 place-items-center rounded-lg bg-red-100 text-red-600 shrink-0 mt-0.5">
                      <AlertTriangle className="h-4 w-4" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="font-semibold text-red-900 text-sm mb-1">
                        {formattedError.title}
                      </p>
                      <p className="text-red-800 text-xs leading-relaxed mb-3">
                        {formattedError.description}
                      </p>

                      {formattedError.technicalDetail && (
                        <details className="mb-3 text-[11px] text-red-700/90 group">
                          <summary className="cursor-pointer font-medium hover:text-red-950 transition-colors inline-flex items-center gap-1 select-none">
                            <span>{t("workspace.technicalDetails", "Detalles técnicos")}</span>
                          </summary>
                          <div className="mt-1.5 p-2 rounded-md bg-red-100/60 border border-red-200/80 font-mono text-[11px] break-words text-red-950 leading-normal">
                            {formattedError.technicalDetail}
                          </div>
                        </details>
                      )}

                      <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-red-200/80">
                        {formattedError.billingUrl &&
                          formattedError.code === "insufficient_balance" && (
                            <a
                              href={formattedError.billingUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1.5 rounded-md bg-red-600 hover:bg-red-700 text-white px-3 py-1.5 text-xs font-semibold shadow-xs transition-colors"
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                              {t("workspace.viewBillingPortal", "Recargar saldo en {{provider}}", {
                                provider: formattedError.providerLabel || "el proveedor",
                              })}
                            </a>
                          )}
                        {onOpenAgents && (
                          <button
                            type="button"
                            onClick={onOpenAgents}
                            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white px-3 py-1.5 text-xs font-semibold shadow-xs transition-colors"
                          >
                            <Settings2 className="h-3.5 w-3.5" /> {t("workspace.configureAgent")}
                          </button>
                        )}
                        {onOpenApiKeys && (
                          <button
                            type="button"
                            onClick={onOpenApiKeys}
                            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 shadow-xs transition-colors"
                          >
                            <KeyRound className="h-3.5 w-3.5" /> {t("workspace.goToApiKeys")}
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {!sseFinished && !sseError && (
                <div className="flex items-center gap-2 text-[11px] text-muted-foreground pl-1 pt-2">
                  <span className="inline-flex gap-0.5">
                    <TypingDot delay={0} />
                    <TypingDot delay={150} />
                    <TypingDot delay={300} />
                  </span>
                  {sseEvaluations.length === 0
                    ? t("agentWorking.creatorWriting")
                    : sseEvaluations.length % 2 === 0
                      ? t("agentWorking.creatorWriting")
                      : t("agentWorking.reviewerAnalyzing")}
                </div>
              )}
            </>
          )}
        </div>

        {/* ── Footer ── */}
        <div className="px-5 py-3 border-t border-border bg-card flex items-center justify-between gap-2">
          <p className="text-[11px] text-muted-foreground">
            {notConfigured
              ? t(
                  "workspace.configureToContinue",
                  "Configura el agente y la API key para continuar",
                )
              : sseFinished
                ? sseError
                  ? t("workspace.errorRetry")
                  : t("workspace.completedIn", { count: sseEvaluations.length }) + ". "
                : t("workspace.canCancel")}
          </p>
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                abortRef.current?.abort();
                onCancel();
              }}
              className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              {sseError || notConfigured ? (
                t("workspace.close", "Close")
              ) : (
                <>
                  <X className="h-3.5 w-3.5" /> {t("workspace.cancel")}
                </>
              )}
            </button>
            {!sseError && !notConfigured && (
              <button
                onClick={() => onDone(sseContent ?? undefined)}
                disabled={!sseFinished}
                className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Check className="h-3.5 w-3.5" />{" "}
                {t("workspace.reviewProposal", "Revisar propuesta")}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function TypingDot({ delay }: { delay: number }) {
  return (
    <span
      className="h-1 w-1 rounded-full bg-slate-400 animate-pulse"
      style={{ animationDelay: `${delay}ms` }}
    />
  );
}
