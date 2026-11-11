import { authenticatedFetch } from "@/lib/api/client";
import { useState, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import {
  Sparkles,
  Bot,
  Send,
  X,
  FileDiff,
  Check,
  Trash2,
  ChevronDown,
  ShieldAlert,
} from "lucide-react";
import { useAuth } from "@/hooks/use-auth";
import { apiClient } from "@/lib/api/client";
import { streamChatMessage } from "@/lib/api/api";
import { STAGE_COLORS, DOCS } from "@/lib/constants";
import { mdToHtml, escapeHtml } from "@/lib/markdown";
import type { StageKey, DocKey } from "@/lib/types";
import type { ProposalData } from "./DiffViewerModal";
import type { ArchitectureAlertData } from "./ArchitecturalAuditModal";
import { formatLLMError } from "@/lib/error-formatter";

export type Msg = {
  from: "user" | "agent";
  agent?: string;
  text: string;
  proposal?: ProposalData;
  architecture_alert?: ArchitectureAlertData;
};

function formatChatMessage(text: string): string {
  if (!text) return "";
  const trimmed = text.trim();
  try {
    return mdToHtml(trimmed);
  } catch {
    return escapeHtml(trimmed);
  }
}

export function VibeChat({
  projectId,
  docKey = "brief",
  specId,
  specName,
  currentContent,
  onClose,
  activeProposal,
  setActiveProposal,
  onOpenDiffModal,
  onApplyProposal,
  onOpenAuditModal,
  proposalStatusUpdate,
  applyDisabled = false,
}: {
  projectId: string;
  docKey?: string;
  specId?: string | null;
  specName?: string | null;
  currentContent: string;
  onClose: () => void;
  activeProposal: ProposalData | null;
  setActiveProposal: (prop: ProposalData | null) => void;
  onOpenDiffModal: (prop: ProposalData) => void;
  onApplyProposal: (prop: ProposalData | string) => void;
  onOpenAuditModal?: (alert: ArchitectureAlertData) => void;
  proposalStatusUpdate?: { id: string; status: "applied" | "discarded" } | null;
  applyDisabled?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const { session } = useAuth();
  const token = session?.access_token ?? null;

  const stageKey: StageKey = (docKey === "brief" ? "discovery" : docKey) as StageKey;
  const stageTheme = STAGE_COLORS[stageKey] || STAGE_COLORS.discovery;
  const docMeta = DOCS[docKey as DocKey] || DOCS.brief;

  const chatStorageKey = `kosmo.chat.${projectId}.${docKey}.${specId || "global"}`;
  const proposalStorageKey = `kosmo.proposal.${projectId}.${docKey}.${specId || "global"}`;

  const feedRef = useRef<HTMLDivElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const [isAtBottom, setIsAtBottom] = useState(true);
  const [unreadCount, setUnreadCount] = useState(0);

  const currentPhaseLabel = t(`workspace.${docKey}`, docMeta.label);
  const initialGreeting: Msg = {
    from: "agent",
    text: t("chat.greetingMessage", {
      phase: currentPhaseLabel,
      defaultValue: `¡Hola! 👋 Soy tu Co-piloto de Inteligencia Artificial para **${currentPhaseLabel}**. ¿Qué cambios o ajustes deseas explorar en este documento?`,
    }),
  };

  const [messages, setMessages] = useState<Msg[]>(() => {
    try {
      const saved = localStorage.getItem(chatStorageKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) {
          return parsed;
        }
      }
    } catch {}
    return [initialGreeting];
  });

  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [rawStreamText, setRawStreamText] = useState("");
  const [liveLogs, setLiveLogs] = useState<string[]>([]);
  const streamAbortRef = useRef<AbortController | null>(null);
  const logBoxRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 160)}px`;
    }
    if (isAtBottomRef.current && feedRef.current) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight;
    }
  }, [input]);

  const isAtBottomRef = useRef(true);
  const prevMessagesLengthRef = useRef(messages.length);

  const handleScroll = () => {
    const el = feedRef.current;
    if (!el) return;
    const isBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 35;
    setIsAtBottom(isBottom);
    isAtBottomRef.current = isBottom;
    if (isBottom) {
      setUnreadCount(0);
    }
  };

  const scrollToBottom = (smooth = true) => {
    if (feedRef.current) {
      feedRef.current.scrollTo({
        top: feedRef.current.scrollHeight,
        behavior: smooth ? "smooth" : "auto",
      });
    } else {
      messagesEndRef.current?.scrollIntoView({ behavior: smooth ? "smooth" : "auto" });
    }
    setIsAtBottom(true);
    isAtBottomRef.current = true;
    setUnreadCount(0);
  };

  // Synchronize with backend DB and LocalStorage on mount or phase change
  useEffect(() => {
    if (!projectId || !docKey) return;

    // 1. Initial load from LocalStorage or reset to phase-specific initial greeting
    let localFound = false;
    try {
      const saved = localStorage.getItem(chatStorageKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) {
          setMessages(parsed);
          localFound = true;
        }
      }
    } catch {}

    if (!localFound) {
      setMessages([initialGreeting]);
    }

    // 2. Local-first active proposal restore or reset
    try {
      const savedProp = localStorage.getItem(proposalStorageKey);
      if (savedProp) {
        const parsed = JSON.parse(savedProp);
        if (parsed && parsed.id) {
          setActiveProposal(parsed);
        } else {
          setActiveProposal(null);
        }
      } else {
        setActiveProposal(null);
      }
    } catch {
      setActiveProposal(null);
    }

    // 3. Fetch remote DB chat history
    if (!token) return;
    const backendUrl =
      (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
      "http://localhost:8000";
    let url = `${backendUrl}/api/v1/agents/projects/${projectId}/chat-history?doc_key=${docKey}`;
    if (specId) url += `&spec_id=${specId}`;

    authenticatedFetch(url, { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => {
        if (Array.isArray(data) && data.length > 0) {
          const remoteMsgs: Msg[] = data.map(
            (item: {
              id: string;
              role: string;
              agent_name?: string;
              message_text: string;
              proposal_json?: Record<string, unknown>;
            }) => {
              const propJson = item.proposal_json || undefined;
              let propObj: ProposalData | undefined = undefined;
              let alertObj: ArchitectureAlertData | undefined = undefined;

              if (propJson) {
                if (propJson.architecture_alert) {
                  alertObj = propJson.architecture_alert as ArchitectureAlertData;
                } else if (propJson.proposed_content || propJson.summary || propJson.changes) {
                  propObj = {
                    id: (propJson.id as string) || item.id,
                    messageId: item.id,
                    summary: (propJson.summary as string) || `Propuesta de Cambios`,
                    doc_key: docKey || (propJson.doc_key as string) || "brief",
                    spec_id: (propJson.spec_id as string) || specId || null,
                    spec_name: (propJson.spec_name as string) || specName || undefined,
                    changes: (propJson.changes as ProposalData["changes"]) || [],
                    proposed_content: (propJson.proposed_content as string) || "",
                    status: (propJson.status as ProposalData["status"]) || "pending",
                    downstream_impacts:
                      (propJson.downstream_impacts as ProposalData["downstream_impacts"]) || [],
                  };
                }
              }

              return {
                from: item.role === "user" ? "user" : "agent",
                agent: item.agent_name || undefined,
                text: item.message_text,
                proposal: propObj,
                architecture_alert: alertObj,
              };
            },
          );
          setMessages(remoteMsgs);
          try {
            localStorage.setItem(chatStorageKey, JSON.stringify(remoteMsgs));
          } catch {}

          // Only set active proposal if status is 'pending'
          const lastPendingProp = remoteMsgs
            .filter((m) => m.proposal && m.proposal.status === "pending")
            .pop()?.proposal;
          if (lastPendingProp) {
            setActiveProposal(lastPendingProp);
          } else {
            setActiveProposal(null);
            try {
              localStorage.removeItem(proposalStorageKey);
            } catch {}
          }
        }
      })
      .catch(() => {});
  }, [
    projectId,
    docKey,
    specId,
    token,
    chatStorageKey,
    proposalStorageKey,
    docMeta.label,
    setActiveProposal,
  ]);

  // Persist messages to LocalStorage whenever they change
  useEffect(() => {
    try {
      localStorage.setItem(chatStorageKey, JSON.stringify(messages));
    } catch {}
  }, [messages, chatStorageKey]);

  // Persist active proposal to LocalStorage only if it matches current doc_key
  useEffect(() => {
    try {
      if (activeProposal) {
        const expectedDoc = docKey === "discovery" ? "brief" : docKey;
        const propDoc =
          activeProposal.doc_key === "discovery" ? "brief" : activeProposal.doc_key || expectedDoc;
        if (propDoc === expectedDoc && (activeProposal.spec_id || null) === (specId || null)) {
          localStorage.setItem(proposalStorageKey, JSON.stringify(activeProposal));
        }
      } else {
        localStorage.removeItem(proposalStorageKey);
      }
    } catch {}
  }, [activeProposal, proposalStorageKey, docKey, specId]);

  // Sync proposal status updates triggered externally (from DiffViewerModal or Plan Bar)
  useEffect(() => {
    if (!proposalStatusUpdate) return;
    const { id, status } = proposalStatusUpdate;
    setMessages((prev) => {
      let changed = false;
      const updated = prev.map((m) => {
        if (m.proposal && (m.proposal.id === id || m.proposal.messageId === id)) {
          changed = true;
          return {
            ...m,
            proposal: {
              ...m.proposal,
              status,
            },
          };
        }
        return m;
      });
      return changed ? updated : prev;
    });
  }, [proposalStatusUpdate]);

  // Auto-scroll ONLY when new messages are added, preserving scroll position when reading history or updating proposal status
  useEffect(() => {
    const prevLen = prevMessagesLengthRef.current;
    prevMessagesLengthRef.current = messages.length;

    if (messages.length > prevLen) {
      const latestMsg = messages[messages.length - 1];
      if (latestMsg?.from === "user" || isAtBottomRef.current) {
        setTimeout(() => scrollToBottom(true), 50);
      } else {
        setUnreadCount((c) => c + 1);
      }
    }
  }, [messages.length]);

  const handleApplyMessageProposal = async (msgIndex: number, prop: ProposalData) => {
    onApplyProposal(prop);
    setActiveProposal(null);
    try {
      localStorage.removeItem(proposalStorageKey);
    } catch {}

    setMessages((prev) => {
      const next = [...prev];
      if (next[msgIndex] && next[msgIndex].proposal) {
        next[msgIndex] = {
          ...next[msgIndex],
          proposal: {
            ...next[msgIndex].proposal!,
            status: "applied",
          },
        };
      }
      return next;
    });

    const msgId = prop.messageId || prop.id;
    if (msgId && token && !msgId.startsWith("prop_")) {
      try {
        const backendUrl =
          (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
          "http://localhost:8000";
        await authenticatedFetch(`${backendUrl}/api/v1/agents/chat-messages/${msgId}/status`, {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ status: "applied" }),
        });
      } catch (e) {
        console.error("Error updating proposal status to applied:", e);
      }
    }
  };

  const handleDiscardMessageProposal = async (msgIndex: number, prop: ProposalData) => {
    setActiveProposal(null);
    try {
      localStorage.removeItem(proposalStorageKey);
    } catch {}

    setMessages((prev) => {
      const next = [...prev];
      if (next[msgIndex] && next[msgIndex].proposal) {
        next[msgIndex] = {
          ...next[msgIndex],
          proposal: {
            ...next[msgIndex].proposal!,
            status: "discarded",
          },
        };
      }
      return next;
    });

    const msgId = prop.messageId || prop.id;
    if (msgId && token && !msgId.startsWith("prop_")) {
      try {
        const backendUrl =
          (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_BACKEND_URL ??
          "http://localhost:8000";
        await authenticatedFetch(`${backendUrl}/api/v1/agents/chat-messages/${msgId}/status`, {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ status: "discarded" }),
        });
      } catch (e) {
        console.error("Error updating proposal status to discarded:", e);
      }
    }
  };

  const handleClearHistory = () => {
    if (confirm(t("chat.resetConfirmation"))) {
      const reset = [initialGreeting];
      setMessages(reset);
      setActiveProposal(null);
      try {
        localStorage.removeItem(chatStorageKey);
        localStorage.removeItem(proposalStorageKey);
      } catch {}
    }
  };

  const send = async (text?: string) => {
    const query = (text ?? input).trim();
    if (!query || busy || !projectId) return;

    if (!token) {
      alert(t("chat.signInRequired"));
      return;
    }

    const userMsg: Msg = { from: "user", text: query };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setBusy(true);
    setStreamingText("");
    setLiveLogs([t("chat.startingAnalysis")]);

    if (streamAbortRef.current) {
      try {
        streamAbortRef.current.abort();
      } catch {}
    }

    setTimeout(() => scrollToBottom(true), 50);

    const controller = streamChatMessage(
      token,
      projectId,
      docKey,
      query,
      currentContent,
      specId,
      // onChunk
      (chunk: string) => {
        setStreamingText((prev) => prev + chunk);
        if (feedRef.current && isAtBottomRef.current) {
          feedRef.current.scrollTo({
            top: feedRef.current.scrollHeight,
            behavior: "auto",
          });
        }
      },
      // onComplete
      (data: {
        reply_text?: string;
        has_proposal?: boolean;
        proposal?: ProposalData;
        architecture_alert?: ArchitectureAlertData;
        downstream_impacts?: unknown[];
      }) => {
        setStreamingText("");
        setRawStreamText("");
        setLiveLogs([]);
        setBusy(false);

        const replyText =
          data.reply_text || t("chat.processedSuccessfully", "Procesado correctamente.");
        const hasProposal = Boolean(data.has_proposal && data.proposal);
        const archAlert = data.architecture_alert || undefined;

        let propObj: ProposalData | undefined = undefined;
        if (hasProposal && data.proposal) {
          const downstreamImpacts =
            data.proposal.downstream_impacts || data.downstream_impacts || [];
          propObj = {
            id: data.proposal.id || data.proposal.messageId || `prop_${Date.now()}`,
            messageId: data.proposal.messageId || data.proposal.id,
            summary:
              data.proposal.summary ||
              t("chat.proposalChangesForPhase", {
                phase: currentPhaseLabel,
                defaultValue: `Propuesta de Cambios en ${currentPhaseLabel}`,
              }),
            doc_key: docKey || data.proposal.doc_key || "brief",
            spec_id: specId || data.proposal.spec_id || null,
            spec_name: specName || data.proposal.spec_name || undefined,
            changes: data.proposal.changes || [],
            proposed_content: data.proposal.proposed_content || currentContent,
            status: "pending",
            downstream_impacts: downstreamImpacts as ProposalData["downstream_impacts"],
          };
          setActiveProposal(propObj);
        }

        setMessages((prev) => [
          ...prev,
          {
            from: "agent",
            agent: undefined,
            text: replyText,
            proposal: propObj,
            architecture_alert: archAlert,
          },
        ]);
        setTimeout(() => scrollToBottom(true), 50);
      },
      // onError
      (err: unknown) => {
        setStreamingText("");
        setRawStreamText("");
        setLiveLogs([]);
        setBusy(false);
        const formatted = formatLLMError(err, t, i18n.language);
        let errMsg = `⚠️ **${formatted.title}**\n\n${formatted.description}`;
        if (formatted.technicalDetail) {
          errMsg += `\n\n> ${formatted.technicalDetail}`;
        }
        setMessages((prev) => [
          ...prev,
          {
            from: "agent",
            agent: `Asistente de ${docMeta.label}`,
            text: errMsg,
          },
        ]);
        setTimeout(() => scrollToBottom(true), 50);
      },
      // onLog
      (log: string) => {
        setLiveLogs((prev) => {
          if (prev.length > 0 && prev[prev.length - 1] === log) return prev;
          return [...prev, log];
        });
        setTimeout(() => {
          logBoxRef.current?.scrollTo({
            top: logBoxRef.current.scrollHeight,
            behavior: "smooth",
          });
        }, 20);
      },
      // onRawChunk
      (rawChunk: string) => {
        setRawStreamText((prev) => prev + rawChunk);
        setTimeout(() => {
          logBoxRef.current?.scrollTo({
            top: logBoxRef.current.scrollHeight,
            behavior: "auto",
          });
        }, 10);
      },
    );

    streamAbortRef.current = controller;
  };

  return (
    <aside className="relative flex w-[380px] shrink-0 flex-col bg-slate-50 dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 shadow-xl z-20 transition-colors h-full min-h-0 overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-2.5 px-4 py-3 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shrink-0">
        <div
          className={`grid h-8 w-8 place-items-center rounded-lg ${stageTheme.iconBg} shadow-xs`}
        >
          <Sparkles className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-slate-900 dark:text-slate-100 leading-tight">
            {t("chat.phaseCopilot")}
          </div>
          <div className={`text-[11px] font-medium ${stageTheme.text} dark:text-slate-300`}>
            {t("chat.agentForPhase", { phase: t(`workspace.${docKey}`, docMeta.label) })}
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={handleClearHistory}
            title={t("chat.clearConversation")}
            className="grid h-7 w-7 place-items-center rounded-md text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 transition"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={onClose}
            title={t("chat.closeAssistant")}
            className="grid h-7 w-7 place-items-center rounded-md text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 transition"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Messages Feed */}
      <div
        ref={feedRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto p-4 space-y-4 kosmo-scroll relative min-h-0"
      >
        {messages.map((m, i) => (
          <div key={i} className={m.from === "user" ? "flex justify-end" : "space-y-2"}>
            {/* Bubble */}
            <div
              className={`max-w-[90%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed shadow-2xs break-words whitespace-pre-wrap overflow-hidden ${
                m.from === "user"
                  ? "bg-indigo-600 dark:bg-indigo-600 text-white"
                  : "bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-100"
              }`}
            >
              {m.from === "agent" && (
                <div
                  className={`mb-1.5 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${stageTheme.iconBg}`}
                >
                  <Bot className="h-3 w-3" />
                  <span>
                    {m.agent ||
                      t("chat.assistantForPhase", {
                        phase: t(`workspace.${docKey}`, docMeta.label),
                      })}
                  </span>
                </div>
              )}
              <div
                className={`text-xs leading-relaxed [&_p]:my-0.5 [&_p]:leading-relaxed [&_strong]:font-bold [&_ul]:my-1 [&_ul]:pl-4 [&_ol]:my-1 [&_ol]:pl-4 [&_li]:my-0.5 [&_table]:w-full [&_table]:overflow-x-auto [&_table]:block [&_pre]:overflow-x-auto [&_pre]:max-w-full [&_pre]:rounded-lg [&_pre]:p-2.5 [&_pre]:my-2 [&_pre]:bg-slate-900 [&_pre]:text-slate-100 [&_code]:break-words ${
                  m.from === "user"
                    ? "text-white [&_strong]:text-white"
                    : "text-slate-800 dark:text-slate-100"
                }`}
                dangerouslySetInnerHTML={{ __html: formatChatMessage(m.text) }}
              />
            </div>

            {/* Architecture Alert Card */}
            {m.architecture_alert && onOpenAuditModal && (
              <div className="rounded-xl border border-amber-300 dark:border-amber-700/60 bg-amber-50/90 dark:bg-amber-950/40 p-3.5 shadow-xs space-y-2 text-xs animate-in fade-in duration-300 break-words overflow-hidden">
                <div className="flex items-center gap-2 font-bold text-amber-900 dark:text-amber-200">
                  <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                  <span>
                    {m.architecture_alert.title ||
                      t("chat.conflictDetected", "Conflicto Detectado en la Solicitud")}
                  </span>
                </div>

                <p className="text-[11px] text-amber-800 dark:text-amber-300 leading-snug">
                  {m.architecture_alert.conflict || m.architecture_alert.impact}
                </p>

                <button
                  onClick={() => onOpenAuditModal(m.architecture_alert!)}
                  className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 dark:bg-amber-700 dark:hover:bg-amber-600 text-white py-1.5 text-xs font-semibold shadow-2xs transition-colors cursor-pointer"
                >
                  <ShieldAlert className="h-3.5 w-3.5" />{" "}
                  {t("chat.reviewArchitectureAudit", "Revisar Auditoría de Arquitectura")}
                </button>
              </div>
            )}

            {/* Proposal Card Attached to Agent Message */}
            {m.proposal && (
              <div
                className={`rounded-xl border p-3.5 shadow-xs space-y-2 text-xs animate-in fade-in duration-300 break-words overflow-hidden ${
                  m.proposal.status === "applied"
                    ? "bg-emerald-50/90 border-emerald-300 dark:bg-emerald-950/40 dark:border-emerald-700/60"
                    : m.proposal.status === "discarded"
                      ? "bg-slate-100/90 border-slate-300 dark:bg-slate-800/80 dark:border-slate-700 opacity-80"
                      : `${stageTheme.bg} ${stageTheme.border} dark:bg-slate-800/90 dark:border-slate-700`
                }`}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-slate-100">
                    <FileDiff
                      className={`h-4 w-4 ${
                        m.proposal.status === "applied"
                          ? "text-emerald-600 dark:text-emerald-400"
                          : m.proposal.status === "discarded"
                            ? "text-slate-400"
                            : `${stageTheme.text} dark:text-indigo-400`
                      }`}
                    />
                    <span>
                      {m.proposal.status === "applied"
                        ? t("chat.proposalApplied", "Propuesta Aplicada")
                        : m.proposal.status === "discarded"
                          ? t("chat.proposalDiscarded", "Propuesta Descartada")
                          : t("chat.proposalReady", "Propuesta de Cambios Lista")}
                    </span>
                  </div>

                  {m.proposal.status === "applied" ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 dark:bg-emerald-900/60 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 dark:text-emerald-300">
                      <Check className="h-3 w-3 text-emerald-600 dark:text-emerald-400" />{" "}
                      {t("chat.applied", "Aplicada")}
                    </span>
                  ) : m.proposal.status === "discarded" ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-slate-200 dark:bg-slate-700 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:text-slate-300">
                      <X className="h-3 w-3 text-slate-400" /> {t("chat.discarded", "Descartada")}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 dark:bg-amber-900/60 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:text-amber-300">
                      {t("chat.pending", "Pendiente")}
                    </span>
                  )}
                </div>

                <p className="text-[11px] text-slate-600 dark:text-slate-300 leading-snug">
                  {m.proposal.summary}
                </p>

                <div className="flex flex-col gap-1.5 pt-1">
                  <button
                    onClick={() => onOpenDiffModal(m.proposal!)}
                    className={`flex w-full items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-semibold shadow-2xs transition ${
                      m.proposal.status === "applied"
                        ? "bg-emerald-700 hover:bg-emerald-800 text-white"
                        : m.proposal.status === "discarded"
                          ? "bg-slate-600 hover:bg-slate-700 text-white"
                          : "bg-indigo-600 hover:bg-indigo-700 text-white"
                    }`}
                  >
                    <FileDiff className="h-3.5 w-3.5" />{" "}
                    {m.proposal.status === "applied"
                      ? t("chat.viewAppliedDiff", "Ver Cambios Realizados (Split-View Diff)")
                      : m.proposal.status === "discarded"
                        ? t("chat.reviewDiscardedProposal", "Revisar Propuesta Descartada")
                        : t("chat.viewDiff", "Ver Cambios (Split-View Diff)")}
                  </button>

                  {(!m.proposal.status || m.proposal.status === "pending") && (
                    <div className="flex items-center gap-1.5">
                      <button
                        onClick={() => handleApplyMessageProposal(i, m.proposal!)}
                        disabled={applyDisabled}
                        title={
                          applyDisabled
                            ? t(
                                "chat.readOnlyDuringCodeGen",
                                "Solo lectura durante la generación de código",
                              )
                            : undefined
                        }
                        className="flex-1 flex items-center justify-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 dark:bg-emerald-950/40 dark:border-emerald-700/60 dark:text-emerald-200 py-1 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 dark:hover:bg-emerald-900/60 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        <Check className="h-3 w-3 text-emerald-600 dark:text-emerald-400" />{" "}
                        {t("chat.apply", "Aplicar")}
                      </button>
                      <button
                        onClick={() => handleDiscardMessageProposal(i, m.proposal!)}
                        className="flex-1 flex items-center justify-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 py-1 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 cursor-pointer"
                      >
                        <X className="h-3 w-3 text-slate-400" /> {t("chat.discard", "Descartar")}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        ))}

        {busy && (
          <div className="space-y-2">
            <div className="max-w-[90%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed shadow-2xs bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-100">
              <div
                className={`mb-1.5 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${stageTheme.iconBg}`}
              >
                <Bot className="h-3 w-3" />
                <span>
                  {t("chat.assistantForPhase", { phase: t(`workspace.${docKey}`, docMeta.label) })}
                </span>
                <span className="inline-flex items-center gap-1 ml-1.5 text-[10px] text-indigo-500 font-mono font-normal">
                  <span className="h-1.5 w-1.5 rounded-full bg-indigo-500 animate-ping" />{" "}
                  {t("chat.typing")}
                </span>
              </div>
              {streamingText ? (
                <div
                  className="text-xs leading-relaxed [&_p]:my-0.5 [&_p]:leading-relaxed [&_strong]:font-bold [&_ul]:my-1 [&_ul]:pl-4 [&_ol]:my-1 [&_ol]:pl-4 [&_li]:my-0.5 [&_table]:w-full [&_table]:overflow-x-auto [&_table]:block [&_pre]:overflow-x-auto [&_pre]:max-w-full [&_pre]:rounded-lg [&_pre]:p-2.5 [&_pre]:my-2 [&_pre]:bg-slate-900 [&_pre]:text-slate-100 [&_code]:break-words text-slate-800 dark:text-slate-100 mb-2"
                  dangerouslySetInnerHTML={{ __html: formatChatMessage(streamingText) }}
                />
              ) : (
                <div className="flex items-center gap-1.5 text-slate-400 text-xs py-0.5 animate-pulse mb-1">
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>{t("chat.analyzingRequest")}</span>
                </div>
              )}

              {/* Real-time Agent Activity / Chunk-by-Chunk Scroll Box */}
              <div className="mt-2 rounded-lg bg-slate-900 border border-slate-800 p-2.5 text-slate-300 font-mono text-[10px] shadow-inner">
                <div className="flex items-center justify-between pb-1 mb-1.5 border-b border-slate-800 text-[9px] text-slate-400 font-semibold uppercase tracking-wider">
                  <span className="flex items-center gap-1">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    {t("chat.liveStreaming")}
                  </span>
                  <span className="text-slate-500 font-normal">
                    {t("chat.outputStream", "output stream")}
                  </span>
                </div>
                <div
                  ref={logBoxRef}
                  className="max-h-36 overflow-y-auto space-y-1.5 pr-1 scroll-smooth kosmo-scroll"
                >
                  {rawStreamText ? (
                    <div className="whitespace-pre-wrap font-mono text-emerald-400/90 leading-relaxed break-words text-[10px]">
                      {rawStreamText}
                      <span className="inline-block h-3 w-1.5 bg-emerald-400 animate-pulse ml-0.5" />
                    </div>
                  ) : (
                    <div className="flex items-start gap-1 text-emerald-400/90 leading-tight">
                      <span className="text-slate-500 shrink-0 select-none">&gt;</span>
                      <span>{t("chat.waitingForModel")}</span>
                    </div>
                  )}

                  {liveLogs.length > 0 && (
                    <div className="pt-1 mt-1 border-t border-slate-800/80 space-y-0.5">
                      {liveLogs.map((log, idx) => (
                        <div
                          key={idx}
                          className="flex items-start gap-1 text-amber-300/90 text-[9.5px] leading-tight animate-in fade-in"
                        >
                          <span className="text-slate-500 shrink-0 select-none">&gt;</span>
                          <span className="break-all">{log}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Scroll End Anchor */}
        <div ref={messagesEndRef} className="h-px shrink-0" />
      </div>

      {/* Floating Scroll to Bottom Indicator Pin (Anchored relative to Input Form) */}
      <div className="relative w-full">
        {!isAtBottom && (
          <button
            onClick={() => scrollToBottom(true)}
            title={t("chat.scrollToLatest")}
            className={`absolute bottom-3 right-4 z-30 flex items-center gap-1.5 rounded-full ${stageTheme.btnBg} text-white px-3 py-1.5 text-[11px] font-semibold shadow-lg transition-all transform hover:scale-105 animate-in fade-in zoom-in duration-200 cursor-pointer`}
          >
            <ChevronDown className="h-3.5 w-3.5" />
            <span>{t("chat.newMessages")}</span>
            {unreadCount > 0 && (
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
              </span>
            )}
          </button>
        )}
      </div>

      {/* Input Form */}
      <div className="p-3 border-t border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shrink-0">
        <div className="flex items-end gap-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 focus-within:ring-2 focus-within:ring-indigo-500/30">
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            disabled={busy}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                if (!busy && input.trim()) {
                  send();
                }
              }
            }}
            placeholder={t("chat.inputPlaceholder", {
              phase: t(`workspace.${docKey}`, docMeta.label),
            })}
            className="flex-1 bg-transparent text-xs text-slate-800 dark:text-slate-100 outline-none placeholder:text-slate-400 dark:placeholder:text-slate-500 disabled:opacity-50 resize-none max-h-40 min-h-[22px] overflow-y-auto kosmo-scroll leading-relaxed py-0.5"
          />
          <button
            onClick={() => send()}
            disabled={busy || !input.trim()}
            className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-40 shadow-xs transition cursor-pointer"
          >
            <Send className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </aside>
  );
}
