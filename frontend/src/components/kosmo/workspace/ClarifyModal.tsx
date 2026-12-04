import React, { useState, useEffect } from "react";
import { useTranslation } from "react-i18next";
import {
  HelpCircle,
  X,
  Sparkles,
  CheckCircle2,
  ArrowRight,
  ArrowLeft,
  RotateCcw,
  Star,
  Layers,
  ChevronDown,
  ChevronUp,
  FileEdit,
  Send,
  SkipForward,
  CheckSquare,
  Square,
  Save,
  Check,
  Edit3,
  AlertCircle,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { clarifyTurn, resetClarifySession, applyClarifyBatch } from "@/lib/api/api";
import type { ClarifySessionResponse, ClarifyQuestion } from "@/lib/types";

interface ClarifyModalProps {
  isOpen: boolean;
  onClose: () => void;
  projectId: string;
  docKey: string;
  specId?: string | null;
  specName?: string | null;
  phaseLabel: string;
  onApplyBatch?: (
    sessionId: string,
    questionIds: string[],
    answersMap: Record<string, string>,
  ) => void;
  onDocumentUpdated?: (newContent?: string | null) => void;
  applyDisabled?: boolean;
}

interface UserAnswerRecord {
  answerText: string;
  optionId?: string;
  isSkipped: boolean;
}

export function ClarifyModal({
  isOpen,
  onClose,
  projectId,
  docKey,
  specId,
  specName,
  phaseLabel,
  onApplyBatch,
  onDocumentUpdated,
  applyDisabled = false,
}: ClarifyModalProps) {
  const { t } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const [sessionData, setSessionData] = useState<ClarifySessionResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [currentIndex, setCurrentIndex] = useState<number>(0);
  const [userAnswers, setUserAnswers] = useState<Record<string, UserAnswerRecord>>({});
  const [customText, setCustomText] = useState<string>("");
  const [showSummary, setShowSummary] = useState<boolean>(false);
  const [applyingBatch, setApplyingBatch] = useState<boolean>(false);
  const [appliedSuccess, setAppliedSuccess] = useState<boolean>(false);
  const [selectedToApply, setSelectedToApply] = useState<Record<string, boolean>>({});
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const hydrateClarifySession = (data: ClarifySessionResponse) => {
    setSessionData(data);
    const qList = data.questions || data.history || [];
    const initialAnswers: Record<string, UserAnswerRecord> = {};
    const initialApplyMap: Record<string, boolean> = {};

    qList.forEach((q) => {
      if (q.status === "answered" && q.user_answer) {
        initialAnswers[q.question_id] = {
          answerText: q.user_answer,
          isSkipped: false,
        };
        initialApplyMap[q.question_id] = true;
      } else if (q.status === "skipped") {
        initialAnswers[q.question_id] = {
          answerText: "(Omitido por el usuario)",
          isSkipped: true,
        };
      } else if (q.recommended_option && q.options && q.options.length > 0) {
        const rec = q.options.find((o) => o.id === q.recommended_option);
        if (rec) {
          initialAnswers[q.question_id] = {
            answerText: `Opción ${rec.id}: ${rec.label}`,
            optionId: rec.id,
            isSkipped: false,
          };
          if (qList.length > 0 && data.status !== "completed") {
            initialApplyMap[q.question_id] = true;
          }
        }
      }
    });

    setUserAnswers(initialAnswers);
    setSelectedToApply(initialApplyMap);
    if (qList.length === 0 || data.status === "completed") {
      setShowSummary(true);
    }
  };

  // 1. Initialize or load pre-generated clarification session
  useEffect(() => {
    if (!isOpen || !token || !projectId) return;

    let isMounted = true;
    setLoading(true);
    setErrorMsg(null);
    setAppliedSuccess(false);
    setShowSummary(false);
    setCurrentIndex(0);

    clarifyTurn(token, projectId, docKey, specId)
      .then((data) => {
        if (!isMounted) return;
        hydrateClarifySession(data);
      })
      .catch((err) => {
        console.error("Error in clarify turn:", err);
        if (isMounted) {
          setErrorMsg(
            t(
              "qualityGates.clarify.loadError",
              "No se pudieron cargar las preguntas de aclaración. Inténtalo de nuevo.",
            ),
          );
        }
      })
      .finally(() => {
        if (isMounted) setLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [isOpen, token, projectId, docKey, specId, t]);

  const questions: ClarifyQuestion[] = sessionData?.questions || sessionData?.history || [];
  const currentQ: ClarifyQuestion | undefined = questions[currentIndex];

  // Helper to get selected option for current question
  const currentAnswerRecord = currentQ ? userAnswers[currentQ.question_id] : undefined;
  const currentSelectedOptId =
    currentAnswerRecord?.optionId ||
    currentQ?.recommended_option ||
    currentQ?.options?.[0]?.id ||
    "";

  useEffect(() => {
    if (!currentQ) {
      setCustomText("");
      return;
    }
    const rec = userAnswers[currentQ.question_id];
    setCustomText(rec && !rec.isSkipped && !rec.optionId ? rec.answerText : "");
  }, [currentQ?.question_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // 2. Client-side instant answer selection (0ms latency!)
  const handleSelectOption = (optId: string) => {
    if (!currentQ) return;
    const opt = currentQ.options.find((o) => o.id === optId);
    const text = opt ? `Opción ${opt.id}: ${opt.label}` : optId;

    setUserAnswers((prev) => ({
      ...prev,
      [currentQ.question_id]: {
        answerText: text,
        optionId: optId,
        isSkipped: false,
      },
    }));

    // Auto-select for application
    setSelectedToApply((prev) => ({
      ...prev,
      [currentQ.question_id]: true,
    }));
  };

  // 3. Client-side instant next navigation (0ms latency!)
  const handleNext = () => {
    if (!currentQ) return;

    // If no answer selected yet, pick current or custom
    if (!userAnswers[currentQ.question_id]) {
      if (customText.trim()) {
        setUserAnswers((prev) => ({
          ...prev,
          [currentQ.question_id]: {
            answerText: customText.trim(),
            isSkipped: false,
          },
        }));
        setSelectedToApply((prev) => ({
          ...prev,
          [currentQ.question_id]: true,
        }));
        setCustomText("");
      } else if (currentSelectedOptId) {
        handleSelectOption(currentSelectedOptId);
      }
    }

    if (currentIndex < questions.length - 1) {
      setCurrentIndex((prev) => prev + 1);
    } else {
      setShowSummary(true);
    }
  };

  // 4. Client-side instant skip (0ms latency!)
  const handleSkip = () => {
    if (!currentQ) return;

    setUserAnswers((prev) => ({
      ...prev,
      [currentQ.question_id]: {
        answerText: "(Omitido por el usuario)",
        isSkipped: true,
      },
    }));

    setSelectedToApply((prev) => ({
      ...prev,
      [currentQ.question_id]: false,
    }));

    if (currentIndex < questions.length - 1) {
      setCurrentIndex((prev) => prev + 1);
    } else {
      setShowSummary(true);
    }
  };

  // 5. Client-side previous navigation (0ms latency!)
  const handlePrev = () => {
    if (currentIndex > 0) {
      setCurrentIndex((prev) => prev - 1);
    }
  };

  // 6. Apply all selected decisions in 1 single batch call
  const handleApplyBatchChanges = async () => {
    if (!token || !projectId || !sessionData || applyingBatch) return;

    const approvedQuestionIds = Object.entries(selectedToApply)
      .filter(([_, checked]) => checked)
      .map(([id]) => id);

    if (approvedQuestionIds.length === 0) {
      alert(t("qualityGates.clarify.noDecisionSelected"));
      return;
    }

    const answersMap: Record<string, string> = {};
    approvedQuestionIds.forEach((id) => {
      if (userAnswers[id] && !userAnswers[id].isSkipped) {
        answersMap[id] = userAnswers[id].answerText;
      }
    });

    if (onApplyBatch) {
      onClose();
      onApplyBatch(sessionData.id, approvedQuestionIds, answersMap);
      return;
    }

    setApplyingBatch(true);
    try {
      const updatedSession = await applyClarifyBatch(
        token,
        projectId,
        sessionData.id,
        docKey,
        specId,
        approvedQuestionIds,
        answersMap,
      );

      setSessionData(updatedSession);
      setAppliedSuccess(true);

      if (onDocumentUpdated) {
        onDocumentUpdated(updatedSession.updated_content);
      }
    } catch (err) {
      console.error("Error applying batch clarify proposals:", err);
      setErrorMsg(t("qualityGates.clarify.applyError"));
    } finally {
      setApplyingBatch(false);
    }
  };

  const handleRetryLoad = async () => {
    if (!token || !projectId || loading) return;
    setLoading(true);
    setErrorMsg(null);
    setAppliedSuccess(false);
    setShowSummary(false);
    setCurrentIndex(0);
    try {
      const data = await clarifyTurn(token, projectId, docKey, specId);
      hydrateClarifySession(data);
    } catch (err) {
      console.error("Error retrying clarify turn:", err);
      setErrorMsg(
        t(
          "qualityGates.clarify.loadError",
          "No se pudieron cargar las preguntas de aclaración. Inténtalo de nuevo.",
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  // 7. Reset session from scratch
  const handleReset = async () => {
    if (!token || !projectId) return;
    if (!confirm(t("qualityGates.clarify.resetConfirmation"))) return;

    setLoading(true);
    setErrorMsg(null);

    try {
      await resetClarifySession(token, projectId, docKey, specId);
      const newSession = await clarifyTurn(token, projectId, docKey, specId);
      setAppliedSuccess(false);
      setShowSummary(false);
      setCurrentIndex(0);
      setUserAnswers({});
      setSelectedToApply({});
      setCustomText("");
      hydrateClarifySession(newSession);
    } catch (err) {
      console.error("Error resetting clarify session:", err);
      setErrorMsg(
        t(
          "qualityGates.clarify.resetError",
          "No se pudo reiniciar la sesión de aclaración. Inténtalo de nuevo.",
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  if (!isOpen) return null;

  const totalQuestions = questions.length;
  const answeredCount = Object.values(userAnswers).filter((a) => !a.isSkipped).length;
  const skippedCount = Object.values(userAnswers).filter((a) => a.isSkipped).length;
  const selectedCount = Object.values(selectedToApply).filter(Boolean).length;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/60 backdrop-blur-xs animate-in fade-in duration-150">
      <div className="relative flex flex-col w-full max-w-2xl max-h-[90vh] bg-white dark:bg-slate-900 rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-800 overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/50">
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-amber-100 dark:bg-amber-950/60 text-amber-600 dark:text-amber-400 shadow-xs">
              <HelpCircle className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  {t("qualityGates.clarify.fullTitle", "Clarify — Aclarar Especificación")}
                </h2>
                {specName && (
                  <span className="text-xs px-2 py-0.5 rounded-full bg-slate-200 dark:bg-slate-800 font-medium text-slate-700 dark:text-slate-300">
                    {specName}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400">{phaseLabel}</p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              onClick={handleReset}
              title={t("qualityGates.clarify.reset", "Reiniciar sesión")}
              className="p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 rounded-lg transition cursor-pointer"
            >
              <RotateCcw className="h-4 w-4" />
            </button>
            <button
              onClick={onClose}
              className="p-2 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 rounded-lg transition cursor-pointer"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Stepper / Status Bar */}
        <div className="flex items-center justify-between px-6 py-2.5 bg-amber-50/50 dark:bg-amber-950/20 border-b border-amber-100/80 dark:border-amber-900/30 text-xs">
          <div className="flex items-center gap-2 font-medium text-amber-900 dark:text-amber-200">
            <span>
              {errorMsg
                ? t("common.error", "Error")
                : showSummary
                  ? t("qualityGates.clarify.summary", "Resumen de Aclaraciones")
                  : loading || totalQuestions === 0
                    ? t("common.loading", "Cargando...")
                    : t("qualityGates.clarify.questionOf", {
                        current: currentIndex + 1,
                        total: totalQuestions,
                        defaultValue: `Pregunta ${currentIndex + 1} de ${totalQuestions}`,
                      })}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {!showSummary && totalQuestions > 0 && (
              <button
                onClick={() => setShowSummary(true)}
                className="text-[11px] font-semibold text-amber-700 dark:text-amber-300 hover:underline cursor-pointer"
              >
                {t("qualityGates.clarify.summary", "Ver Resumen")} ({answeredCount}/{totalQuestions}
                ) →
              </button>
            )}

            {/* Clickable stepper dots */}
            <div className="flex items-center gap-1.5 ml-2">
              {questions.map((q, idx) => {
                const isAnswered =
                  userAnswers[q.question_id] && !userAnswers[q.question_id].isSkipped;
                const isSkipped = userAnswers[q.question_id]?.isSkipped;
                const isCurrent = idx === currentIndex && !showSummary;

                return (
                  <button
                    key={q.question_id || idx}
                    onClick={() => {
                      setCurrentIndex(idx);
                      setShowSummary(false);
                    }}
                    title={`Pregunta ${idx + 1}: ${q.category}`}
                    className={`h-2.5 rounded-full transition-all duration-200 cursor-pointer ${
                      isCurrent
                        ? "w-7 bg-amber-500 ring-2 ring-amber-400/40"
                        : isAnswered
                          ? "w-4 bg-emerald-500 hover:opacity-80"
                          : isSkipped
                            ? "w-3 bg-slate-400 dark:bg-slate-600 hover:opacity-80"
                            : "w-2.5 bg-slate-200 dark:bg-slate-700 hover:bg-slate-300"
                    }`}
                  />
                );
              })}
            </div>
          </div>
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {errorMsg && !loading && (
            <div className="p-4 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800/60 text-rose-800 dark:text-rose-200 flex items-start justify-between gap-3">
              <div className="flex items-start gap-2.5">
                <AlertCircle className="h-5 w-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
                <p className="text-xs font-medium leading-relaxed">{errorMsg}</p>
              </div>
              {!sessionData && (
                <button
                  onClick={handleRetryLoad}
                  className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 px-3 py-1.5 text-xs font-semibold text-white transition cursor-pointer"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  {t("common.retry", "Reintentar")}
                </button>
              )}
            </div>
          )}
          {loading ? (
            <div className="flex flex-col items-center justify-center py-16 text-center text-slate-400">
              <Sparkles className="h-9 w-9 text-amber-500 animate-spin mb-3" />
              <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
                {t("qualityGates.clarify.guidedQuestions", "Analizando la especificación...")}
              </p>
            </div>
          ) : showSummary ? (
            /* ── BATCH SUMMARY / REVIEW SCREEN ── */
            <div className="space-y-5">
              {appliedSuccess ? (
                <div className="p-4 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-200 flex items-start gap-3">
                  <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
                  <div>
                    <h4 className="text-xs font-bold">
                      {t(
                        "qualityGates.clarify.appliedSuccess",
                        "¡Decisiones integradas exitosamente!",
                      )}
                    </h4>
                  </div>
                </div>
              ) : (
                <div className="flex items-center justify-between p-4 rounded-xl bg-amber-50/60 dark:bg-amber-950/30 border border-amber-200/80 dark:border-amber-800/50">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                      {t("qualityGates.clarify.summary", "Resumen de Aclaraciones")}
                    </h3>
                    <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                      {t("qualityGates.clarify.decisionsSummary", {
                        count: answeredCount,
                        defaultValue: `Se aplicarán ${answeredCount} decisiones.`,
                      })}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-300">
                      {answeredCount} {t("qualityGates.analyze.accepted", "Respondidas")}
                    </span>
                    {skippedCount > 0 && (
                      <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                        {skippedCount} {t("qualityGates.clarify.skip", "Omitidas")}
                      </span>
                    )}
                  </div>
                </div>
              )}

              {/* List of all questions in summary */}
              {questions.length > 0 ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
                    <span>
                      {selectedCount} / {answeredCount}{" "}
                      {t("qualityGates.checklist.selected", "seleccionadas")}
                    </span>
                  </div>

                  {questions.map((q, i) => {
                    const ans = userAnswers[q.question_id];
                    const isAnswered = ans && !ans.isSkipped;
                    const isChecked = Boolean(selectedToApply[q.question_id]);
                    const isAlreadyApplied = appliedSuccess;

                    return (
                      <div
                        key={q.question_id || i}
                        className={`p-4 rounded-xl border transition ${
                          isAnswered && isChecked
                            ? "bg-white dark:bg-slate-900 border-amber-300 dark:border-amber-700/80 shadow-xs ring-1 ring-amber-400/20"
                            : "bg-slate-50/70 dark:bg-slate-800/30 border-slate-200 dark:border-slate-800 opacity-80"
                        }`}
                      >
                        <div className="flex items-start gap-3">
                          {isAnswered && (
                            <button
                              type="button"
                              onClick={() => {
                                if (!isAlreadyApplied) {
                                  setSelectedToApply((prev) => ({
                                    ...prev,
                                    [q.question_id]: !prev[q.question_id],
                                  }));
                                }
                              }}
                              className="mt-0.5 shrink-0 text-amber-600 dark:text-amber-400 cursor-pointer"
                            >
                              {isChecked ? (
                                <CheckSquare className="h-4 w-4" />
                              ) : (
                                <Square className="h-4 w-4 text-slate-400" />
                              )}
                            </button>
                          )}

                          <div className="flex-1 min-w-0">
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-[11px] font-bold text-amber-700 dark:text-amber-400 uppercase tracking-wider">
                                {q.category} • {q.question_id}
                              </span>
                              <div className="flex items-center gap-2">
                                {isAlreadyApplied && isChecked ? (
                                  <span className="inline-flex items-center gap-1 text-[10px] font-bold text-emerald-600 dark:text-emerald-400">
                                    <Check className="h-3 w-3" />{" "}
                                    {t("qualityGates.checklist.satisfied", "Aplicado")}
                                  </span>
                                ) : (
                                  <button
                                    onClick={() => {
                                      setCurrentIndex(i);
                                      setShowSummary(false);
                                    }}
                                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-500 hover:text-amber-600 cursor-pointer"
                                  >
                                    <Edit3 className="h-3 w-3" /> {t("common.edit", "Editar")}
                                  </button>
                                )}
                              </div>
                            </div>

                            <h4 className="text-xs font-bold text-slate-900 dark:text-slate-100 mt-1">
                              {q.question}
                            </h4>

                            {isAnswered ? (
                              <div className="mt-2 p-2.5 rounded-lg bg-amber-50/50 dark:bg-amber-950/20 border border-amber-200/50 dark:border-amber-900/30 text-xs">
                                <p className="font-medium text-slate-800 dark:text-slate-200">
                                  {ans.answerText}
                                </p>
                              </div>
                            ) : (
                              <p className="text-xs text-slate-400 italic mt-1">
                                {t("qualityGates.clarify.skip", "Omitida")}
                              </p>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="p-8 text-center text-slate-500 text-xs">
                  {t(
                    "qualityGates.clarify.noQuestions",
                    "La especificación no requirió preguntas adicionales de clarificación.",
                  )}
                </div>
              )}
            </div>
          ) : currentQ ? (
            /* ── PRE-LOADED INSTANT QUESTIONNAIRE SCREEN ── */
            <div className="space-y-4">
              {/* Category Badge & Question ID */}
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold bg-amber-100/70 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60">
                  <Sparkles className="h-3 w-3" />
                  {currentQ.category}
                </span>
                <span className="text-[11px] font-mono font-bold text-slate-400">
                  {currentQ.question_id}
                </span>
              </div>

              {/* Question Heading */}
              <h3 className="text-sm md:text-base font-bold text-slate-900 dark:text-slate-100 leading-snug">
                {currentQ.question}
              </h3>

              {/* Why It Matters Card */}
              {currentQ.why_it_matters && (
                <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-800 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                  <div className="font-semibold text-slate-800 dark:text-slate-200 mb-1 flex items-center gap-1.5">
                    <span>{t("qualityGates.clarify.whyItMatters")}</span>
                  </div>
                  {currentQ.why_it_matters}
                </div>
              )}

              {/* Options list */}
              {currentQ.options && currentQ.options.length > 0 ? (
                <div className="space-y-2.5 pt-2">
                  <label className="text-xs font-bold text-slate-700 dark:text-slate-300 block">
                    {t("qualityGates.clarify.guidedQuestions", "Selecciona una alternativa:")}
                  </label>
                  {currentQ.options.map((opt) => {
                    const isSelected =
                      currentAnswerRecord?.optionId === opt.id ||
                      (!currentAnswerRecord && currentQ.recommended_option === opt.id);
                    const isRecommended = currentQ.recommended_option === opt.id;

                    return (
                      <div
                        key={opt.id}
                        onClick={() => handleSelectOption(opt.id)}
                        className={`p-3.5 rounded-xl border cursor-pointer transition flex items-start gap-3 ${
                          isSelected
                            ? "bg-amber-50/60 dark:bg-amber-950/30 border-amber-400 dark:border-amber-600 shadow-xs ring-1 ring-amber-400/20"
                            : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700"
                        }`}
                      >
                        <div
                          className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border transition ${
                            isSelected
                              ? "border-amber-600 bg-amber-600 text-white"
                              : "border-slate-300 dark:border-slate-600"
                          }`}
                        >
                          {isSelected && <div className="h-1.5 w-1.5 rounded-full bg-white" />}
                        </div>

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="text-xs font-bold text-slate-900 dark:text-slate-100">
                              {opt.id}: {opt.label}
                            </span>
                            {isRecommended && (
                              <span className="inline-flex items-center gap-1 rounded px-1.5 py-0.2 bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 text-[10px] font-bold">
                                <Star className="h-2.5 w-2.5 fill-emerald-600" />
                                {t("qualityGates.clarify.recommended", "Recomendada")}
                              </span>
                            )}
                          </div>
                          {opt.description && (
                            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                              {opt.description}
                            </p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                /* Custom answer textarea */
                <div className="space-y-1.5 pt-2">
                  <label className="text-xs font-bold text-slate-700 dark:text-slate-300 block">
                    {t("qualityGates.clarify.custom", "Tu respuesta o especificación:")}
                  </label>
                  <textarea
                    value={customText}
                    onChange={(e) => setCustomText(e.target.value)}
                    rows={3}
                    placeholder={t(
                      "qualityGates.clarify.customPlaceholder",
                      "Escribe aquí la decisión...",
                    )}
                    className="w-full rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-800 p-3 text-xs text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-amber-500"
                  />
                </div>
              )}
            </div>
          ) : null}
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/80">
          {showSummary ? (
            /* Summary Footer */
            <div className="flex items-center justify-between w-full">
              <button
                onClick={handleReset}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800 transition cursor-pointer"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                {t("qualityGates.clarify.reset", "Reiniciar")}
              </button>

              <div className="flex items-center gap-3">
                <button
                  onClick={onClose}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-700 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-slate-800 transition cursor-pointer"
                >
                  {appliedSuccess ? t("common.close", "Cerrar") : t("common.cancel", "Cancelar")}
                </button>

                {answeredCount > 0 && !appliedSuccess && (
                  <button
                    onClick={handleApplyBatchChanges}
                    disabled={applyingBatch || selectedCount === 0 || applyDisabled}
                    title={
                      applyDisabled ? "Solo lectura durante la generación de código" : undefined
                    }
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-md shadow-emerald-600/20 disabled:opacity-50 transition cursor-pointer"
                  >
                    {applyingBatch ? (
                      <>
                        <Sparkles className="h-4 w-4 animate-spin" />
                        {t("qualityGates.clarify.applying", "Aplicando...")}
                      </>
                    ) : (
                      <>
                        <Save className="h-4 w-4" />
                        {t("qualityGates.clarify.apply", "Aplicar Decisiones")} ({selectedCount})
                      </>
                    )}
                  </button>
                )}
              </div>
            </div>
          ) : currentQ ? (
            /* Questionnaire Footer (Instant Navigation!) */
            <div className="flex items-center justify-between w-full">
              <div className="flex items-center gap-2">
                {currentIndex > 0 && (
                  <button
                    onClick={handlePrev}
                    className="inline-flex items-center gap-1 px-3 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800 transition cursor-pointer"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                    {t("qualityGates.clarify.prev", "Anterior")}
                  </button>
                )}
                <button
                  onClick={handleSkip}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800 transition cursor-pointer"
                >
                  <SkipForward className="h-3.5 w-3.5" />
                  {t("qualityGates.clarify.skip", "Omitir")}
                </button>
              </div>

              <button
                onClick={handleNext}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold shadow-md shadow-amber-600/20 transition cursor-pointer"
              >
                {currentIndex === totalQuestions - 1 ? (
                  <>
                    {t("qualityGates.clarify.summary", "Ver Resumen")}
                    <ArrowRight className="h-4 w-4" />
                  </>
                ) : (
                  <>
                    {t("qualityGates.clarify.next", "Siguiente")}
                    <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
