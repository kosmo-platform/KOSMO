import { useEffect, useRef, useState } from "react";
import {
  Bot,
  Eye,
  Sparkles,
  CheckCircle2,
  Loader2,
  X,
  Check,
  AlertTriangle,
  Terminal,
  Brain,
} from "lucide-react";
import { Badge } from "@/components/kosmo/common";
import { streamDiscovery, type Evaluation } from "@/lib/api/api";
import { useTranslation } from "react-i18next";

/* ── Data model ── */

type IterationStep = {
  iteration: number;
  creator: string;
  reviewer: string;
  approved: number;
  total: number;
  passed: boolean;
  issues?: string[];
};

const SCRIPTS: Record<"generate" | "regenerate" | "generate-specs", IterationStep[]> = {
  generate: [
    {
      iteration: 1,
      creator: "Generando contenido inicial a partir del contexto del proyecto…",
      reviewer: "Revisión parcial: faltan restricciones y precisión en el alcance.",
      approved: 3,
      total: 5,
      passed: false,
      issues: ["Precisar el alcance del módulo principal", "Agregar restricciones técnicas"],
    },
    {
      iteration: 2,
      creator: "Corrigiendo según feedback: ampliando alcance y restricciones…",
      reviewer: "Mejora sustancial. Falta un criterio de aceptación menor.",
      approved: 4,
      total: 5,
      passed: false,
      issues: ["Incluir criterio de rendimiento esperado"],
    },
    {
      iteration: 3,
      creator: "Ajuste final: criterio de rendimiento incorporado.",
      reviewer: "Todos los criterios validados. Documento aprobado.",
      approved: 5,
      total: 5,
      passed: true,
    },
  ],
  "generate-specs": [
    {
      iteration: 1,
      creator: "Analizando documento de Discovery para extraer módulos funcionales…",
      reviewer: "Análisis completo. Se detectaron solapamientos entre las entidades propuestas.",
      approved: 2,
      total: 3,
      passed: false,
      issues: ["Definir fronteras claras entre módulos", "Consolidar funcionalidades redundantes"],
    },
    {
      iteration: 2,
      creator: "Refinando arquitectura de módulos y eliminando redundancias…",
      reviewer: "Módulos bien delimitados. Arquitectura validada con los requisitos de Discovery.",
      approved: 3,
      total: 3,
      passed: true,
    },
  ],
  regenerate: [
    {
      iteration: 1,
      creator: "Releyendo la versión anterior y detectando áreas de mejora…",
      reviewer: "Estructura correcta. Precisar sección de dependencias.",
      approved: 4,
      total: 5,
      passed: false,
      issues: ["Detallar dependencias entre módulos"],
    },
    {
      iteration: 2,
      creator: "Dependencias detalladas. Versión regenerada lista.",
      reviewer: "Todos los criterios aprobados. Documento validado.",
      approved: 5,
      total: 5,
      passed: true,
    },
  ],
};

const STEP_MS = 850;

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
}) {
  const { t } = useTranslation();
  const useSSE = !!(
    sseToken &&
    sseProjectId &&
    sseProvider &&
    sseModel &&
    (mode === "generate" || mode === "regenerate" || mode === "generate-specs")
  );
  const isDiscoverySSE = useSSE;

  // debug
  useEffect(() => {
    console.log(
      "[AgentWorkingModal]",
      JSON.stringify({
        hasToken: !!sseToken,
        hasProject: !!sseProjectId,
        hasProvider: !!sseProvider,
        hasModel: !!sseModel,
        mode,
        useSSE,
        isDiscoverySSE,
      }),
    );
  }, [sseToken, sseProjectId, sseProvider, sseModel, mode, useSSE, isDiscoverySSE]);

  // SSE state
  const [sseEvaluations, setSseEvaluations] = useState<Evaluation[]>([]);
  const [sseFinished, setSseFinished] = useState(false);
  const [sseContent, setSseContent] = useState<string | null>(null);
  const [sseError, setSseError] = useState<
    string | { code?: string; message?: string } | Error | null
  >(null);
  const [liveStatus, setLiveStatus] = useState<string>("Iniciando agente y cargando contexto…");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  // Timer effect
  useEffect(() => {
    if (sseFinished || sseError) return;
    const interval = setInterval(() => {
      setElapsedSeconds((s) => s + 1);
    }, 1000);
    return () => clearInterval(interval);
  }, [sseFinished, sseError]);

  // Mock state
  const mockIterations = SCRIPTS[mode];
  const totalMockSteps = mockIterations.length * 2;
  const [mockStep, setMockStep] = useState(0);
  const mockFinished = mockStep >= totalMockSteps;

  const scrollRef = useRef<HTMLDivElement>(null);
  const verb = mode === "regenerate" ? t("workspace.regenerating") : t("workspace.generating");
  const finished = isDiscoverySSE ? sseFinished : mockFinished;
  const iterationsCount = isDiscoverySSE ? sseEvaluations.length : mockIterations.length;

  // Compute approved/total from last evaluation
  let lastApproved = 0;
  let lastTotal = 0;
  if (isDiscoverySSE && sseEvaluations.length > 0) {
    const last = sseEvaluations[sseEvaluations.length - 1];
    lastApproved = last.criteria?.filter((c) => c.passed).length ?? 0;
    lastTotal = last.criteria?.length ?? 0;
  } else if (!isDiscoverySSE && mockIterations.length > 0) {
    const last = mockIterations[mockIterations.length - 1];
    lastApproved = last.approved;
    lastTotal = last.total;
  }

  const [thinkingLogs, setThinkingLogs] = useState<string[]>([]);

  const startedKeyRef = useRef<string | null>(null);

  // SSE connection
  useEffect(() => {
    if (!isDiscoverySSE) return;
    if (!sseToken || !sseProjectId) return;

    if (!sseProvider || !sseModel) {
      setSseFinished(true);
      setSseError(
        t(
          "globalSettings.agentNotConfigured",
          "No tienes un agente configurado para esta etapa. Por favor, selecciona uno.",
        ),
      );
      return;
    }

    const currentKey = `${sseProjectId}-${sseDocKey || "brief"}-${sseSpecId || "global"}-${mode}`;
    if (startedKeyRef.current === currentKey) {
      return;
    }
    startedKeyRef.current = currentKey;

    setSseFinished(false);
    setSseError(null);
    setSseEvaluations([]);
    setThinkingLogs([]);
    setSseContent("");
    setElapsedSeconds(0);
    setLiveStatus("Iniciando agente y procesando requisitos…");

    const ctrl = streamDiscovery(
      sseToken,
      sseProjectId,
      sseProvider,
      sseModel!,
      sseDocKey || "brief",
      (evaluation) => {
        setSseEvaluations((prev) => [...prev, evaluation]);
        setLiveStatus("Evaluando rúbrica y criterios de calidad…");
        setThinkingLogs((prev) => [...prev, "Evaluando rúbrica y criterios de calidad…"]);
      },
      (data) => {
        if (data.evaluations && Array.isArray(data.evaluations) && data.evaluations.length > 0) {
          setSseEvaluations(data.evaluations);
        }
        if (sseDocKey === "specs") {
          setSseContent(data.specs ? JSON.stringify(data.specs) : "");
        } else if (sseDocKey === "design") {
          // New format: separate design documents + UML
          const designContent =
            (data.design_routes as string) ||
            (data.design_api as string) ||
            (data.design_files as string) ||
            (data.content as string) ||
            "";
          const win = window as unknown as Record<string, unknown>;
          win.__kosmo_design_routes = data.design_routes || "";
          win.__kosmo_design_api = data.design_api || "";
          win.__kosmo_design_files = data.design_files || "";
        } else {
          setSseContent((data.content as string) || "");
        }
        setSseFinished(true);
        setLiveStatus("Generación completada exitosamente.");
        setThinkingLogs((prev) => [...prev, "✔ Generación completada exitosamente."]);
      },
      (error) => {
        setSseError(error);
        setSseFinished(true);
      },
      sseSpecId,
      (msg) => {
        setLiveStatus(msg);
        setThinkingLogs((prev) => [...prev.slice(-40), msg]);
      },
    );
    abortRef.current = ctrl;

    return () => {
      // Abort only on modal unmount
    };
  }, [
    isDiscoverySSE,
    sseToken,
    sseProjectId,
    sseProvider,
    sseModel,
    sseDocKey,
    sseSpecId,
    mode,
    t,
  ]);

  // Mock timer
  useEffect(() => {
    if (isDiscoverySSE) return;
    if (mockStep < totalMockSteps) {
      const t = setTimeout(() => setMockStep((s) => s + 1), STEP_MS);
      return () => clearTimeout(t);
    }
  }, [mockStep, totalMockSteps, isDiscoverySSE]);

  // Auto scroll
  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [mockStep, sseEvaluations]);

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-900/40 backdrop-blur-sm p-4">
      <div className="w-full max-w-lg rounded-2xl bg-card shadow-2xl border border-border overflow-hidden animate-in fade-in zoom-in-95 duration-200">
        {/* ── Header ── */}
        <div className="px-5 py-4 border-b border-border flex items-center gap-3">
          <div
            className={`grid h-9 w-9 place-items-center rounded-md ${sseError ? "bg-red-50 text-red-600" : "bg-indigo-50 text-indigo-600"}`}
          >
            {sseError ? (
              <AlertTriangle className="h-4 w-4" />
            ) : finished ? (
              <CheckCircle2 className="h-4 w-4" />
            ) : (
              <Sparkles className="h-4 w-4" />
            )}
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="text-sm font-semibold text-slate-800 tracking-tight flex items-center gap-2">
              <span>
                {sseError
                  ? t("workspace.errorGeneric", "Error de Generación")
                  : finished
                    ? t("workspace.proposalReady", "Propuesta lista")
                    : `${verb}…`}
              </span>
              {!finished && !sseError && (
                <span className="text-[11px] font-mono bg-indigo-50 text-indigo-600 px-2 py-0.5 rounded-full border border-indigo-100">
                  {Math.floor(elapsedSeconds / 60)
                    .toString()
                    .padStart(2, "0")}
                  :{(elapsedSeconds % 60).toString().padStart(2, "0")}s
                </span>
              )}
            </h3>
            <p className="text-xs text-muted-foreground truncate">{toLabel}</p>
          </div>
          {!finished && !sseError && <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />}
        </div>

        {/* ── Body ── */}
        <div
          ref={scrollRef}
          className="max-h-96 overflow-y-auto px-5 py-4 space-y-1 bg-slate-50/50"
        >
          {isDiscoverySSE ? (
            /* ── SSE Stream ── */
            <>
              {/* Real-time Agent Stream Terminal View */}
              {!sseFinished && (
                <div className="rounded-xl bg-slate-950 border border-slate-800 p-3.5 space-y-2 my-2 shadow-inner font-mono text-xs animate-in fade-in slide-in-from-top-1 duration-200">
                  <div className="flex items-center justify-between border-b border-slate-800 pb-2 text-[10px] uppercase font-bold tracking-wider text-emerald-400">
                    <div className="flex items-center gap-1.5">
                      <Terminal className="h-3.5 w-3.5 text-emerald-400 animate-pulse" />
                      <span>Pensamiento del Agente en Vivo</span>
                    </div>
                    <span className="flex h-2 w-2 relative">
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                      <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                    </span>
                  </div>

                  <div className="max-h-48 overflow-y-auto space-y-1 pr-1 text-slate-300 leading-relaxed text-[11px] kosmo-scroll">
                    {thinkingLogs.length > 0 ? (
                      thinkingLogs.map((log, idx) => (
                        <div key={idx} className="flex items-start gap-1.5 whitespace-pre-wrap">
                          <span className="text-emerald-500 shrink-0 font-bold">&gt;</span>
                          <span
                            className={
                              log.includes("HERRAMIENTA")
                                ? "text-violet-400 font-semibold"
                                : "text-slate-200"
                            }
                          >
                            {log}
                          </span>
                        </div>
                      ))
                    ) : (
                      <div className="flex items-center gap-2 text-slate-500 italic py-1">
                        <Loader2 className="h-3 w-3 animate-spin text-emerald-500" />
                        <span>Conectando canal de streaming de tokens...</span>
                      </div>
                    )}
                  </div>
                </div>
              )}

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
                        Iteración {ev.iteration + 1}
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
                          Creador
                        </div>
                        <div className="inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border bg-card border-border text-slate-700">
                          {ev.iteration === 0
                            ? "Generando contenido inicial…"
                            : "Corrigiendo según feedback del revisor…"}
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
                            Revisor
                          </div>
                          <div
                            className={`inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border ${
                              ev.result === "satisfied"
                                ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                                : "bg-amber-50 border-amber-200 text-amber-900"
                            }`}
                          >
                            <div className="flex items-center gap-2 flex-wrap">
                              <span>{ev.explanation}</span>
                              <Badge tone={ev.result === "satisfied" ? "green" : "amber"}>
                                {ev.result === "satisfied" ? (
                                  <CheckCircle2 className="h-3 w-3 mr-0.5" />
                                ) : (
                                  <AlertTriangle className="h-3 w-3 mr-0.5" />
                                )}
                                {passed}/{total} criterios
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

              {sseError && (
                <div className="p-4 rounded-xl bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800 text-red-900 dark:text-red-200 text-xs space-y-2 my-2">
                  <div className="flex items-center gap-2 font-semibold text-red-700 dark:text-red-400">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span>Error durante la generación de la propuesta</span>
                  </div>
                  <p className="leading-relaxed font-mono text-[11px] bg-white/60 dark:bg-black/20 p-2 rounded border border-red-200/50">
                    {typeof sseError === "object"
                      ? (sseError as Error)?.message || JSON.stringify(sseError)
                      : String(sseError)}
                  </p>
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
                    ? "Creador escribiendo…"
                    : sseEvaluations.length % 2 === 0
                      ? "Creador escribiendo…"
                      : "Revisor analizando…"}
                </div>
              )}
            </>
          ) : mode === "generate" && sseToken && sseProjectId ? (
            /* ── Error: Discovery should use SSE but provider/model missing ── */
            <div className="flex flex-col items-center justify-center py-10 text-center">
              <div className="grid h-12 w-12 place-items-center rounded-full bg-amber-100 text-amber-600 mb-3">
                <AlertTriangle className="h-6 w-6" />
              </div>
              <h4 className="text-sm font-semibold text-amber-800 mb-1">Agente no configurado</h4>
              <p className="text-xs text-amber-700 max-w-xs leading-relaxed">
                No se encontró la configuración del agente de Discovery (proveedor/modelo).
                Configurá los agentes en Settings → Coding Agents → Discovery.
              </p>
            </div>
          ) : (
            /* ── Mock Script ── */
            <>
              {mockIterations.map((iter, iterIdx) => {
                const creatorStep = iterIdx * 2;
                const reviewerStep = iterIdx * 2 + 1;
                const showCreator = mockStep > creatorStep;
                const showReviewer = mockStep > reviewerStep;

                if (mockStep <= creatorStep) return null;

                return (
                  <div key={iter.iteration}>
                    <div className="flex items-center gap-2 pt-3 pb-2">
                      <div className="h-px flex-1 bg-slate-200" />
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                        {t("workspace.iteration")} {iter.iteration}
                      </span>
                      <div className="h-px flex-1 bg-slate-200" />
                    </div>

                    {showCreator && (
                      <div className="flex items-start gap-2.5 py-1.5">
                        <div className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-violet-100 text-violet-700">
                          <Bot className="h-3.5 w-3.5" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="text-[10px] font-semibold uppercase tracking-wider text-violet-600 mb-0.5">
                            {t("workspace.creator")}
                          </div>
                          <div className="inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border bg-card border-border text-slate-700">
                            {iter.creator}
                          </div>
                        </div>
                      </div>
                    )}

                    {showReviewer && (
                      <div className="flex items-start gap-2.5 py-1.5">
                        <div className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-emerald-100 text-emerald-700">
                          <Eye className="h-3.5 w-3.5" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="text-[10px] font-semibold uppercase tracking-wider text-emerald-600 mb-0.5">
                            {t("workspace.reviewer")}
                          </div>
                          <div
                            className={`inline-block rounded-lg px-3 py-2 text-xs leading-relaxed shadow-sm border ${
                              iter.passed
                                ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                                : "bg-amber-50 border-amber-200 text-amber-900"
                            }`}
                          >
                            <div className="flex items-center gap-2 flex-wrap">
                              <span>{iter.reviewer}</span>
                              <Badge tone={iter.passed ? "green" : "amber"}>
                                {iter.passed ? (
                                  <CheckCircle2 className="h-3 w-3 mr-0.5" />
                                ) : (
                                  <AlertTriangle className="h-3 w-3 mr-0.5" />
                                )}
                                {iter.approved}/{iter.total} {t("workspace.criteria")}
                              </Badge>
                            </div>
                            {iter.issues && iter.issues.length > 0 && (
                              <ul className="mt-1.5 space-y-0.5">
                                {iter.issues.map((issue, j) => (
                                  <li
                                    key={j}
                                    className="flex items-start gap-1 text-[11px] text-amber-800"
                                  >
                                    <span className="shrink-0 mt-px">⚠</span>
                                    <span>{issue}</span>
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

              {!mockFinished && !sseError && (
                <div className="flex items-center gap-2 text-[11px] text-muted-foreground pl-1 pt-2">
                  <span className="inline-flex gap-0.5">
                    <TypingDot delay={0} />
                    <TypingDot delay={150} />
                    <TypingDot delay={300} />
                  </span>
                  {mockStep % 2 === 0
                    ? t("workspace.creatorTyping")
                    : t("workspace.reviewerAnalyzing")}
                </div>
              )}
            </>
          )}

          {sseError && (
            <div className="mt-4 p-3 rounded-md bg-red-50 border border-red-200 flex items-start gap-2 text-sm text-red-900 shadow-sm animate-in fade-in slide-in-from-bottom-2">
              <AlertTriangle className="h-4 w-4 text-red-500 mt-0.5 shrink-0" />
              <div>
                <p className="font-medium text-red-800 mb-1">
                  {t("workspace.errorGeneric", "Ha ocurrido un error")}
                </p>
                <p className="text-red-700 leading-relaxed text-xs">
                  {(() => {
                    const errObj =
                      typeof sseError === "object" && sseError !== null
                        ? (sseError as { code?: string; message?: string })
                        : null;
                    if (errObj?.code === "insufficient_balance")
                      return t("workspace.errorInsufficientBalance");
                    if (errObj?.code === "invalid_key") return t("workspace.errorInvalidKey");
                    if (errObj?.code === "rate_limit") return t("workspace.errorRateLimit");
                    if (errObj?.code === "network_error") return t("workspace.errorNetwork");
                    if (errObj?.code === "unknown_error")
                      return errObj.message || t("workspace.errorGeneric");
                    return typeof sseError === "string"
                      ? sseError
                      : (sseError as Error)?.message || JSON.stringify(sseError);
                  })()}
                </p>
              </div>
            </div>
          )}
        </div>

        {/* ── Footer ── */}
        <div className="px-5 py-3 border-t border-border bg-card flex items-center justify-between gap-2">
          <p className="text-[11px] text-muted-foreground">
            {finished
              ? sseError
                ? t("workspace.errorRetry")
                : t("workspace.completedIn", { count: iterationsCount }) +
                  `. ` +
                  t("workspace.criteriaApproved", { approved: lastApproved, total: lastTotal })
              : t("workspace.canCancel")}
          </p>
          <div className="flex items-center gap-2">
            <button
              onClick={onCancel}
              className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              {sseError ? (
                t("workspace.close", "Close")
              ) : (
                <>
                  <X className="h-3.5 w-3.5" /> {t("workspace.cancel")}
                </>
              )}
            </button>
            {!sseError && (
              <button
                onClick={() => onDone(isDiscoverySSE ? (sseContent ?? undefined) : undefined)}
                disabled={!finished}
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
