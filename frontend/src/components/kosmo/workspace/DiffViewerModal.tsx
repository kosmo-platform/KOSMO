import { useState, useRef } from "react";
import { Check, X, FileDiff, Eye, Sparkles, ArrowLeftRight } from "lucide-react";
import { mdToHtml } from "@/lib/markdown";

export type ProposalData = {
  id: string;
  messageId?: string;
  summary: string;
  changes: Array<{
    action: "modify" | "add" | "delete";
    section: string;
    detail: string;
  }>;
  proposed_content: string;
  status?: "pending" | "applied" | "discarded";
};

function formatToHtml(content: string): string {
  if (!content || !content.trim()) return "";
  const trimmed = content.trim();
  if (trimmed.startsWith("<")) {
    return trimmed;
  }
  return mdToHtml(trimmed);
}

function diffHighlightHtml(
  content: string,
  referenceText: string,
  mode: "proposed" | "current",
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }> = []
): string {
  const html = formatToHtml(content);
  const refHtml = formatToHtml(referenceText);

  if (typeof window === "undefined" || typeof DOMParser === "undefined") {
    return html;
  }

  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(html, "text/html");
    const refDoc = parser.parseFromString(refHtml, "text/html");

    const refTexts = new Set(
      Array.from(refDoc.body.querySelectorAll("h1, h2, h3, h4, p, li, blockquote"))
        .map((el) => el.textContent?.trim())
        .filter(Boolean)
    );

    const modifyTerms = changes
      .filter((c) => c.action === "modify")
      .flatMap((c) => [c.section, c.detail])
      .map((s) => s.toLowerCase().trim())
      .filter(Boolean);

    const elements = doc.body.querySelectorAll("h1, h2, h3, h4, p, li, blockquote");
    elements.forEach((el) => {
      const txt = el.textContent?.trim() || "";
      if (txt && !refTexts.has(txt)) {
        if (mode === "proposed") {
          const lowerTxt = txt.toLowerCase();

          // 1. Matches modify term in proposal.changes
          const isModifyFromProposal = modifyTerms.some(
            (term) => lowerTxt.includes(term) || (term.length > 5 && lowerTxt.includes(term.slice(0, 20)))
          );

          // 2. Or title / first words exist in reference text (indicates modified item)
          const firstWords = lowerTxt.split(":")[0]?.trim() || lowerTxt.split(" ").slice(0, 3).join(" ");
          const existsInLeftPartial =
            firstWords.length > 4 &&
            Array.from(refTexts).some((rt) => rt.toLowerCase().includes(firstWords));

          const isModify = isModifyFromProposal || existsInLeftPartial;

          if (isModify) {
            // Elegant Amber Highlight for Modifications
            el.classList.add(
              "bg-amber-50/90",
              "border-l-3",
              "border-amber-500",
              "text-amber-950",
              "pl-3.5",
              "pr-2",
              "py-1.5",
              "my-2",
              "rounded-r-md",
              "transition-colors"
            );
          } else {
            // Elegant Emerald Highlight for New Additions
            el.classList.add(
              "bg-emerald-50/90",
              "border-l-3",
              "border-emerald-500",
              "text-emerald-950",
              "pl-3.5",
              "pr-2",
              "py-1.5",
              "my-2",
              "rounded-r-md",
              "transition-colors"
            );
          }
        } else {
          // Deletion -> Rose Highlight
          el.classList.add(
            "bg-rose-50/75",
            "border-l-3",
            "border-rose-400",
            "text-rose-950",
            "line-through",
            "pl-3.5",
            "pr-2",
            "py-1.5",
            "my-2",
            "rounded-r-md",
            "opacity-75"
          );
        }
      }
    });

    return doc.body.innerHTML;
  } catch {
    return html;
  }
}

export function DiffViewerModal({
  isOpen,
  onClose,
  currentContent,
  proposal,
  onApply,
  onDiscard,
}: {
  isOpen: boolean;
  onClose: () => void;
  currentContent: string;
  proposal: ProposalData;
  onApply: (proposal: ProposalData) => void;
  onDiscard?: (proposal: ProposalData) => void;
}) {
  const [activeTab, setActiveTab] = useState<"split" | "proposed">("split");
  const leftPaneRef = useRef<HTMLDivElement>(null);
  const rightPaneRef = useRef<HTMLDivElement>(null);
  const isSyncingRef = useRef<boolean>(false);

  if (!isOpen || !proposal) return null;

  // Synchronized scroll handlers
  const handleScrollLeft = () => {
    if (isSyncingRef.current) return;
    if (leftPaneRef.current && rightPaneRef.current) {
      isSyncingRef.current = true;
      rightPaneRef.current.scrollTop = leftPaneRef.current.scrollTop;
      requestAnimationFrame(() => {
        isSyncingRef.current = false;
      });
    }
  };

  const handleScrollRight = () => {
    if (isSyncingRef.current) return;
    if (leftPaneRef.current && rightPaneRef.current) {
      isSyncingRef.current = true;
      leftPaneRef.current.scrollTop = rightPaneRef.current.scrollTop;
      requestAnimationFrame(() => {
        isSyncingRef.current = false;
      });
    }
  };

  const changes = proposal.changes || [];
  const leftHtml = diffHighlightHtml(currentContent, proposal.proposed_content, "current", changes);
  const rightHtml = diffHighlightHtml(proposal.proposed_content, currentContent, "proposed", changes);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4 sm:p-6 animate-in fade-in duration-200">
      <div className="flex h-[86vh] w-[92vw] max-w-[1400px] flex-col rounded-2xl bg-white shadow-2xl overflow-hidden border border-slate-300/80">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-50/90 px-6 py-3.5 shrink-0">
          <div className="flex items-center gap-3">
            <div className="grid h-9 w-9 place-items-center rounded-xl bg-indigo-600 text-white shadow-xs">
              <FileDiff className="h-4.5 w-4.5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-bold text-slate-900 tracking-tight">
                  Revisión de Propuesta de Cambios
                </h3>
                <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-medium text-indigo-700 border border-indigo-200/60">
                  Discovery Brief
                </span>
              </div>
              <p className="text-xs text-slate-500 font-normal mt-0.5 leading-tight">{proposal.summary}</p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* View Toggle */}
            <div className="flex items-center rounded-xl bg-slate-200/60 p-1 text-xs font-medium text-slate-600">
              <button
                onClick={() => setActiveTab("split")}
                className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-all ${
                  activeTab === "split"
                    ? "bg-white text-slate-900 shadow-xs font-semibold"
                    : "hover:text-slate-900 text-slate-500"
                }`}
              >
                <ArrowLeftRight className="h-3.5 w-3.5" /> Comparación Split-View
              </button>
              <button
                onClick={() => setActiveTab("proposed")}
                className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition-all ${
                  activeTab === "proposed"
                    ? "bg-white text-slate-900 shadow-xs font-semibold"
                    : "hover:text-slate-900 text-slate-500"
                }`}
              >
                <Eye className="h-3.5 w-3.5" /> Vista Previa Completa
              </button>
            </div>

            <button
              onClick={onClose}
              className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-200/60 hover:text-slate-700 transition"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Affected Sections Summary Pill Bar */}
        {proposal.changes && proposal.changes.length > 0 && (
          <div className="border-b border-slate-200/80 bg-slate-50/50 px-6 py-2.5 flex items-center gap-3 overflow-x-auto text-xs shrink-0">
            <span className="font-semibold text-slate-600 whitespace-nowrap flex items-center gap-1.5 shrink-0 text-[11px]">
              <Sparkles className="h-3.5 w-3.5 text-indigo-500" />
              Secciones Afectadas:
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              {proposal.changes.map((c, i) => (
                <span
                  key={i}
                  className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-[11px] font-medium border ${
                    c.action === "add"
                      ? "bg-emerald-50/80 text-emerald-800 border-emerald-200/80"
                      : c.action === "delete"
                      ? "bg-rose-50/80 text-rose-800 border-rose-200/80"
                      : "bg-amber-50/80 text-amber-800 border-amber-200/80"
                  }`}
                >
                  <span className="font-bold font-mono text-[9px] uppercase tracking-wider">
                    {c.action}
                  </span>
                  <span className="font-semibold text-slate-800">{c.section}:</span>
                  <span className="truncate max-w-xs text-slate-600">{c.detail}</span>
                </span>
              ))}
            </div>
          </div>
        )}

        {/* Main Body Content */}
        <div className="flex-1 overflow-hidden bg-slate-50/30">
          {activeTab === "split" ? (
            <div className="grid h-full grid-cols-[1fr_auto_1fr] overflow-hidden">
              {/* Left Pane: Current Version */}
              <div className="flex flex-col h-full overflow-hidden bg-white">
                <div className="bg-slate-100/90 border-b border-slate-200/90 px-6 py-2.5 text-xs font-bold text-slate-700 flex items-center justify-between shrink-0">
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full bg-slate-400" />
                    <span className="font-bold text-slate-800">Versión Actual</span>
                  </div>
                  <span className="text-[11px] text-slate-500 font-medium bg-slate-200/70 px-2.5 py-0.5 rounded-md">
                    Base de Datos
                  </span>
                </div>
                <div
                  ref={leftPaneRef}
                  onScroll={handleScrollLeft}
                  className="flex-1 overflow-y-auto p-8 kosmo-scroll"
                >
                  <div
                    className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                    dangerouslySetInnerHTML={{ __html: leftHtml }}
                  />
                </div>
              </div>

              {/* Distinct Center Divider Line with Badge */}
              <div className="w-[3px] bg-slate-300/90 relative flex items-center justify-center shrink-0">
                <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 left-1/2 z-10 grid h-7 w-7 place-items-center rounded-full bg-white border border-slate-300 shadow-xs text-slate-500">
                  <ArrowLeftRight className="h-3.5 w-3.5 text-indigo-600" />
                </div>
              </div>

              {/* Right Pane: Proposed Version */}
              <div className="flex flex-col h-full overflow-hidden bg-white">
                <div className="bg-emerald-50/60 border-b border-emerald-100 px-6 py-2.5 text-xs font-bold text-emerald-950 flex items-center justify-between shrink-0">
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full bg-emerald-600" />
                    <span className="font-bold text-emerald-950">Versión Propuesta (Sugerida por IA)</span>
                  </div>
                  <span className="text-[11px] text-slate-700 bg-white border border-slate-200 px-2.5 py-0.5 rounded-md flex items-center gap-2 font-medium">
                    <span className="text-amber-700 font-bold">● Ámbar = Modificación</span>
                    <span>·</span>
                    <span className="text-emerald-700 font-bold">● Verde = Nuevo</span>
                  </span>
                </div>
                <div
                  ref={rightPaneRef}
                  onScroll={handleScrollRight}
                  className="flex-1 overflow-y-auto p-8 kosmo-scroll"
                >
                  <div
                    className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                    dangerouslySetInnerHTML={{ __html: rightHtml }}
                  />
                </div>
              </div>
            </div>
          ) : (
            /* Full Preview Tab */
            <div className="h-full overflow-y-auto p-8 w-full kosmo-scroll">
              <div className="mb-6 p-4 bg-indigo-50/70 border border-indigo-200/80 rounded-xl text-xs font-medium text-indigo-900 flex items-center gap-2.5 shadow-2xs">
                <Eye className="h-4.5 w-4.5 shrink-0 text-indigo-600" />
                <span>
                  Vista previa completa de cómo se renderizará el documento en la pantalla de edición al aplicar la propuesta.
                </span>
              </div>
              <div
                className="markdown-body prose max-w-none bg-white p-10 rounded-2xl border border-slate-200/90 shadow-sm w-full"
                dangerouslySetInnerHTML={{ __html: formatToHtml(proposal.proposed_content) }}
              />
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-between border-t border-slate-200/80 bg-slate-50/90 px-6 py-3.5 shrink-0">
          <button
            onClick={() => {
              if (onDiscard) onDiscard(proposal);
              onClose();
            }}
            className="flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50/80 px-4 py-2 text-xs font-semibold text-rose-700 shadow-2xs hover:bg-rose-600 hover:text-white hover:border-rose-600 transition-all duration-200 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" /> Descartar Propuesta
          </button>

          <div className="flex items-center gap-3">
            <button
              onClick={() => {
                onApply(proposal);
                onClose();
              }}
              className="flex items-center gap-2 rounded-xl bg-emerald-600 px-6 py-2 text-xs font-bold text-white shadow-xs hover:bg-emerald-700 active:scale-98 transition-all duration-150 cursor-pointer"
            >
              <Check className="h-3.5 w-3.5" /> Aceptar y Aplicar Cambios al Documento
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
