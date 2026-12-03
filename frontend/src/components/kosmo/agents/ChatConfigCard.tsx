import { useState } from "react";
import { MessageSquare, ArrowRight, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { AgentSpec, AgentsConfig, ApiKeys } from "@/lib/types";
import { AgentConfigCard } from "./AgentConfigCard";
import { PhaseNodeCard } from "./PhaseNodeCard";

export function ChatAgentCard({
  spec,
  keys,
  onChange,
  onOpenApiKeys,
}: {
  spec: AgentSpec;
  keys: ApiKeys;
  onChange: (patch: Partial<AgentSpec>) => void;
  onOpenApiKeys: () => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const configured = !!spec?.provider && !!spec?.model && !!keys[spec.provider];

  return (
    <>
      <div className="grid gap-5 sm:grid-cols-[minmax(210px,300px)_1fr] sm:items-center">
        <PhaseNodeCard
          phaseKey="chat"
          title={t("agentFlow.chatAgentTitle", "Agente de chat")}
          subtitle={spec?.model || t("translation.selectModel")}
          icon={MessageSquare}
          status={configured ? "configured" : spec?.provider ? "partial" : "pending"}
          statusLabel={t(
            configured
              ? "globalSettings.configured"
              : spec?.provider
                ? "globalSettings.inProgress"
                : "globalSettings.pending",
          )}
          isSelected={open}
          onClick={() => setOpen(true)}
          theme={{
            iconBgIdle: "bg-indigo-100 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300",
            iconBgActive: "bg-indigo-600 text-white",
          }}
        />
        <div className="flex items-start gap-3 min-w-0">
          <ArrowRight className="hidden sm:block h-4 w-4 mt-1 text-indigo-400 shrink-0" />
          <div>
            <p className="text-xs leading-relaxed text-muted-foreground">
              {t(
                "agentFlow.chatCanvasDescription",
                "Asistente interactivo dentro de las fases SDD para aclarar dudas y proponer ajustes controlados al documento actual.",
              )}
            </p>
          </div>
        </div>
      </div>

      {open && (
        <div
          className="fixed inset-0 z-[10000] flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-sm animate-in fade-in duration-200"
          onKeyDown={(event) => {
            if (event.key === "Escape") setOpen(false);
          }}
        >
          <div className="absolute inset-0" onClick={() => setOpen(false)} aria-hidden="true" />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="chat-agent-config-title"
            className="relative w-full max-w-xl rounded-3xl border border-border/90 bg-card shadow-2xl overflow-visible animate-in zoom-in-95 duration-200"
          >
            <header className="rounded-t-3xl px-6 pt-5 pb-4 border-b border-border/80 bg-slate-50/60 dark:bg-slate-900/40">
              <div className="flex justify-between items-center gap-3">
                <span className="text-[11px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                  {t("translation.agentConfiguration")}
                </span>
                <button
                  type="button"
                  autoFocus
                  aria-label={t("common.close")}
                  onClick={() => setOpen(false)}
                  className="grid h-8 w-8 place-items-center rounded-xl hover:bg-muted text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="flex gap-3 mt-2 items-center">
                <span className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-indigo-100 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300 border border-indigo-200/70 dark:border-indigo-800">
                  <MessageSquare className="h-5 w-5" />
                </span>
                <div>
                  <h2 id="chat-agent-config-title" className="text-xl font-bold tracking-tight">
                    {t("agentFlow.chatAgentTitle", "Agente de chat")}
                  </h2>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {t(
                      "agentFlow.chatAgentSubtitle",
                      "Responde consultas y propone cambios sobre la fase abierta.",
                    )}
                  </p>
                </div>
              </div>
            </header>
            <div className="p-6 space-y-4">
              <AgentConfigCard
                roleTitle={t("agentFlow.chatAgentTitle", "Agente de chat")}
                roleIcon={MessageSquare}
                iconBgColor="bg-indigo-100 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300"
                description={t(
                  "agentFlow.chatAgentDescription",
                  "Utilizado en el panel de chat lateral de cada documento SDD.",
                )}
                spec={spec}
                keys={keys}
                onChange={onChange}
                onOpenApiKeys={onOpenApiKeys}
              />
            </div>
            <footer className="rounded-b-3xl flex items-center justify-between border-t border-border/80 px-6 py-3.5 bg-slate-50/50 dark:bg-slate-900/40">
              <span className="text-xs text-muted-foreground">{t("agentFlow.autoSaveHint")}</span>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded-xl bg-violet-600 hover:bg-violet-700 text-white font-medium text-xs px-5 py-2 transition-colors cursor-pointer shadow-xs"
              >
                {t("common.done")}
              </button>
            </footer>
          </section>
        </div>
      )}
    </>
  );
}

export function updateChatAgent(
  agents: AgentsConfig,
  setAgents: (next: AgentsConfig) => void,
  patch: Partial<AgentSpec>,
) {
  setAgents({
    ...agents,
    chat: { ...agents.chat, ...patch },
    configured: true,
  });
}
