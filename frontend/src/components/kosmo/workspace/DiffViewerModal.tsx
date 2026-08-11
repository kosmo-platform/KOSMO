import { useState, useRef } from "react";
import {
  Check,
  X,
  FileDiff,
  Eye,
  Sparkles,
  ArrowLeftRight,
  CheckCircle2,
  CheckCheck,
  Ban,
  ShieldCheck,
  AlertCircle,
} from "lucide-react";
import { mdToHtml } from "@/lib/markdown";

export type DownstreamImpact = {
  doc_key: string;
  spec_id: string | null;
  name: string;
  impact_level: "sin_cambio" | "cambio_menor" | "cambio_mayor";
  reasoning: string;
  proposed_summary: string;
  changes: Array<{
    action: "modify" | "add" | "delete";
    section: string;
    detail: string;
  }>;
  original_content: string;
  proposed_content: string;
};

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
  downstream_impacts?: DownstreamImpact[];
};

type PhaseTab = {
  key: string;
  label: string;
  doc_key: string;
  spec_id: string | null;
  impact_level: "source" | "sin_cambio" | "cambio_menor" | "cambio_mayor";
  reasoning?: string;
  proposed_summary: string;
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }>;
  original_content: string;
  proposed_content: string;
};

export type ChangeDecision = "accepted" | "rejected" | "pending";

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
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }> = [],
  decisionsMap: Record<number, ChangeDecision> = {}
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

    // Build reference text set from original content (strip empty text)
    const refTexts = new Set(
      Array.from(refDoc.body.querySelectorAll("h1, h2, h3, h4, p, li, blockquote"))
        .map((el) => el.textContent?.trim())
        .filter(Boolean)
    );

    // If mode is "current" (left pane): strikethrough for removed items
    if (mode === "current") {
      const elements = doc.body.querySelectorAll("p, li, blockquote");
      elements.forEach((el) => {
        const txt = el.textContent?.trim() || "";
        if (txt && !refTexts.has(txt)) {
          el.classList.add("bg-slate-100", "text-slate-500", "line-through", "opacity-75");
        }
      });
      return doc.body.innerHTML;
    }

    // For "proposed" (right pane): Clean, unified Module-Level Block Highlighting & Guaranteed Single Action Toolbar per Section
    const extractNum = (str: string, detail: string = "") => {
      const m1 = str.match(/^#?\s*(\d+)/) || str.match(/módul?o\s*(\d+)/i) || str.match(/#(\d+)/);
      if (m1) return m1[1];
      const m2 = detail.match(/módul?o\s*(\d+)/i) || detail.match(/#(\d+)/);
      return m2 ? m2[1] : "";
    };

    const allElements = Array.from(
      doc.body.querySelectorAll("h1, h2, h3, h4, p, li, blockquote, table")
    ) as HTMLElement[];

    // Group changes by section / module number to ensure exactly 1 Toolbar per Module Section!
    const changeGroups: Array<{
      groupIdx: number;
      changeIndices: number[];
      section: string;
      detail: string;
      num: string;
    }> = [];

    const getCoreSubject = (section: string, detail: string = "") => {
      const mMatch = detail.match(/módul?o\s*\d+\s*[\:\-]?\s*([^,\.\n]+)/i) ||
                     section.match(/módul?o\s*\d+\s*[\:\-]?\s*([^,\.\n]+)/i) ||
                     section.match(/\d+[\.\)]\s*([^,\.\n]+)/i);
      let subject = mMatch ? mMatch[1] : section;
      return subject
        .toLowerCase()
        .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
        .replace(/\bmódul?o\b\s*\d*/gi, "")
        .replace(/^#?\s*\d+[\.\)]\s*/g, "")
        .replace(/[^\w\s]/gi, " ")
        .replace(/\s+/g, " ")
        .trim();
    };

    changes.forEach((c, changeIdx) => {
      let resolvedSection = c.section.trim();
      const num = extractNum(c.section, c.detail);

      if (
        resolvedSection.toLowerCase().includes("módulos (specs)") ||
        resolvedSection.toLowerCase().includes("módulos identificados") ||
        resolvedSection === "Módulos"
      ) {
        const detailMatch = c.detail.match(/(?:módul?o\s*\d+\s*[\:\-]?\s*[^,\.\n]+)/i);
        if (detailMatch) {
          resolvedSection = detailMatch[0].trim();
        }
      }

      const subjectA = getCoreSubject(resolvedSection, c.detail);

      const existingGroup = changeGroups.find((g) => {
        if (num && g.num && num === g.num) return true;
        const subjectB = getCoreSubject(g.section, g.detail);
        return subjectA.length > 3 && subjectB.length > 3 && (subjectA === subjectB || subjectA.includes(subjectB) || subjectB.includes(subjectA));
      });

      if (existingGroup) {
        existingGroup.changeIndices.push(changeIdx);
      } else {
        changeGroups.push({
          groupIdx: changeGroups.length,
          changeIndices: [changeIdx],
          section: resolvedSection,
          detail: c.detail,
          num: num,
        });
      }
    });

    changeGroups.forEach((g) => {
      const primaryIdx = g.changeIndices[0];
      const decision = decisionsMap[primaryIdx] || "pending";
      const isAccepted = decision === "accepted";
      const isRejected = decision === "rejected";

      const numC = g.num;
      const groupSubject = getCoreSubject(g.section, g.detail);

      // Pass 1: Search HEADINGS ONLY (h1-h6) first to guarantee matching the exact module title
      const headingCandidates = Array.from(doc.body.querySelectorAll("h1, h2, h3, h4, h5, h6")) as HTMLElement[];

      let targetEl: HTMLElement | null = headingCandidates.find((el) => {
        if (el.hasAttribute("data-change-idx")) return false;
        const txt = (el.textContent || "").trim();
        const txtLower = txt.toLowerCase();

        if (numC && (txtLower.includes("módulos (specs)") || txtLower.includes("módulos identificados") || txtLower.includes("visión y estrategia"))) {
          return false;
        }

        const numH = extractNum(txt);
        if (numC && numH && numC === numH) return true;

        const elSubject = getCoreSubject(txt, "");
        if (groupSubject.length > 3 && elSubject.length > 3) {
          if (groupSubject === elSubject || groupSubject.includes(elSubject) || elSubject.includes(groupSubject)) {
            return true;
          }
        }

        return false;
      }) || null;

      // Pass 2: Search Table / Table Elements (for Matriz de Dependencias)
      if (!targetEl) {
        const tableCandidates = Array.from(doc.body.querySelectorAll("table, th, td")) as HTMLElement[];
        targetEl = tableCandidates.find((el) => {
          if (el.hasAttribute("data-change-idx")) return false;
          const txtLower = (el.textContent || "").toLowerCase();
          const cleanS = groupSubject;
          return cleanS.length > 3 && txtLower.includes(cleanS);
        }) || null;
      }

      // Pass 3: Fallback for generic body elements (li, p)
      if (!targetEl) {
        const bodyCandidates = Array.from(doc.body.querySelectorAll("li, p")) as HTMLElement[];
        targetEl = bodyCandidates.find((el) => {
          if (el.hasAttribute("data-change-idx")) return false;
          const txt = (el.textContent || "").trim();
          const numH = extractNum(txt);
          if (numC && numH && numC === numH) return true;
          const elSubject = getCoreSubject(txt, "");
          return groupSubject.length > 3 && elSubject.length > 3 && (groupSubject === elSubject || elSubject.includes(groupSubject));
        }) || null;
      }

      if (targetEl) {
        // Enforce Heading target (H1-H6) to prevent inserting cards inside paragraphs or dependency lists
        const headingEl = (
          targetEl.tagName.match(/^H[1-6]$/i)
            ? targetEl
            : (targetEl.closest("h1, h2, h3, h4, h5, h6") as HTMLElement) || targetEl
        );

        const insertTarget = headingEl.closest("table") || headingEl;
        if (!insertTarget.parentNode) return;

        g.changeIndices.forEach((idx) => {
          targetEl!.setAttribute(`id`, `change-idx-${idx}`);
        });
        targetEl.setAttribute("data-change-idx", String(primaryIdx));

        const toolbarContainer = doc.createElement("div");
        toolbarContainer.className =
          "not-prose my-2.5 flex items-center justify-between gap-2 rounded-xl bg-white px-3.5 py-2 border border-slate-200 shadow-md text-xs font-sans not-italic font-normal text-slate-800";

        // Clean & truncate long section titles for display badge
        const rawTitle = g.section.trim();
        let shortTitle = rawTitle.split(/\s+para\s+/i)[0].split(/\s+por\s+/i)[0].trim();
        if (shortTitle.length > 55) {
          shortTitle = shortTitle.slice(0, 52) + "...";
        }

        let statusBadgeHtml = "";
        if (isAccepted) {
          statusBadgeHtml = `
            <div class="flex items-center gap-1.5 text-emerald-700 font-bold text-[11px] min-w-0">
              <span class="inline-flex items-center justify-center h-4.5 w-4.5 shrink-0 rounded-full bg-emerald-600 text-white text-[10px]">✓</span>
              <span class="truncate max-w-[300px]" title="${rawTitle}">Cambio Aceptado: ${shortTitle}</span>
            </div>
          `;
        } else if (isRejected) {
          statusBadgeHtml = `
            <div class="flex items-center gap-1.5 text-rose-700 font-bold text-[11px] min-w-0">
              <span class="inline-flex items-center justify-center h-4.5 w-4.5 shrink-0 rounded-full bg-rose-600 text-white text-[10px]">✕</span>
              <span class="truncate max-w-[300px]" title="${rawTitle}">Cambio Rechazado: ${shortTitle}</span>
            </div>
          `;
        } else {
          statusBadgeHtml = `
            <div class="flex items-center gap-1.5 text-amber-800 font-semibold text-[11px] min-w-0">
              <span class="h-2.5 w-2.5 shrink-0 rounded-full bg-amber-500 animate-pulse"></span>
              <span class="truncate max-w-[300px]" title="${rawTitle}">Cambio Propuesto: ${shortTitle}</span>
            </div>
          `;
        }

        toolbarContainer.innerHTML = `
          ${statusBadgeHtml}
          <div class="flex items-center gap-1.5 shrink-0">
            <button data-action="accept" data-idx="${primaryIdx}" class="inline-flex items-center gap-1 rounded-lg px-3 py-1 text-[11px] font-bold transition cursor-pointer ${
              isAccepted
                ? "bg-emerald-600 text-white shadow-2xs ring-2 ring-emerald-500/50"
                : "bg-slate-100 text-slate-700 hover:bg-emerald-600 hover:text-white"
            }">
              ✓ Aceptar Módulo
            </button>

            <button data-action="reject" data-idx="${primaryIdx}" class="inline-flex items-center gap-1 rounded-lg px-3 py-1 text-[11px] font-bold transition cursor-pointer ${
              isRejected
                ? "bg-rose-600 text-white shadow-2xs ring-2 ring-rose-500/50"
                : "bg-slate-100 text-slate-700 hover:bg-rose-600 hover:text-white"
            }">
              ✕ Rechazar
            </button>

            ${
              decision !== "pending"
                ? `<button data-action="reset" data-idx="${primaryIdx}" title="Restablecer estado" class="inline-flex items-center justify-center h-6 w-6 rounded-md bg-slate-100 text-slate-500 hover:bg-slate-200 hover:text-slate-800 transition cursor-pointer">
                    ↺
                  </button>`
                : ""
            }
          </div>
        `;

        targetEl.classList.add(
          isAccepted ? "bg-emerald-50/90" : isRejected ? "bg-rose-50/90" : "bg-amber-50/90",
          "border-l-4",
          isAccepted ? "border-emerald-500" : isRejected ? "border-rose-400" : "border-amber-500",
          isAccepted ? "text-emerald-950" : isRejected ? "text-rose-950" : "text-slate-900",
          "pl-4",
          "pr-3",
          "py-2",
          "my-2",
          "rounded-r-xl",
          "transition-all"
        );
        if (isRejected) targetEl.classList.add("line-through", "opacity-75");

        insertTarget.parentNode.insertBefore(toolbarContainer, insertTarget);

        // Highlight sibling elements under section heading
        if (["H1", "H2", "H3", "H4"].includes(targetEl.tagName)) {
          let curr = targetEl.nextElementSibling;
          while (curr && !["H1", "H2", "H3", "H4"].includes(curr.tagName)) {
            if (!curr.classList.contains("not-prose")) {
              curr.classList.add(
                isAccepted ? "bg-emerald-50/90" : isRejected ? "bg-rose-50/90" : "bg-amber-50/90",
                "border-l-4",
                isAccepted ? "border-emerald-500" : isRejected ? "border-rose-400" : "border-amber-500",
                isAccepted ? "text-emerald-950" : isRejected ? "text-rose-950" : "text-slate-900",
                "pl-4",
                "pr-3",
                "py-2",
                "my-2",
                "rounded-r-xl",
                "transition-all"
              );
              if (isRejected) curr.classList.add("line-through", "opacity-75");
            }
            curr = curr.nextElementSibling;
          }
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
  const [viewMode, setViewMode] = useState<"split" | "proposed">("split");
  const leftPaneRef = useRef<HTMLDivElement>(null);
  const rightPaneRef = useRef<HTMLDivElement>(null);
  const isSyncingRef = useRef<boolean>(false);

  const isProposalApplied = proposal?.status === "applied";

  // Build Phase Tabs array
  const getDocLabel = (docKey: string) => {
    switch (docKey) {
      case "roadmap":
        return "Roadmap Maestro";
      case "specs":
        return "Especificaciones de Módulos";
      case "brief":
      case "discovery":
        return "Discovery Brief";
      case "overview":
        return "Visión General";
      case "architecture":
        return "Arquitectura";
      case "tasks":
        return "Plan de Trabajo";
      default:
        return "Documento Maestro";
    }
  };

  const primaryDocKey = proposal?.doc_key || "roadmap";
  const phaseTabs: PhaseTab[] = [
    {
      key: primaryDocKey,
      label: getDocLabel(primaryDocKey),
      doc_key: primaryDocKey,
      spec_id: null,
      impact_level: "source",
      proposed_summary: proposal?.summary || "Propuesta de cambios",
      changes: proposal?.changes || [],
      original_content: isProposalApplied ? (proposal?.proposed_content || "") : (currentContent || ""),
      proposed_content: proposal?.proposed_content || "",
    },
    ...(proposal?.downstream_impacts || []).map((imp) => ({
      key: `${imp.doc_key}_${imp.spec_id || "global"}`,
      label: imp.name || getDocLabel(imp.doc_key),
      doc_key: imp.doc_key,
      spec_id: imp.spec_id,
      impact_level: imp.impact_level,
      reasoning: imp.reasoning,
      proposed_summary: imp.proposed_summary,
      changes: imp.changes || [],
      original_content: isProposalApplied ? (imp.proposed_content || "") : (imp.original_content || ""),
      proposed_content: imp.proposed_content || "",
    })),
  ];

  const [activePhaseKey, setActivePhaseKey] = useState<string>(primaryDocKey);
  const activePhase = phaseTabs.find((t) => t.key === activePhaseKey) || phaseTabs[0];

  // Granular Item Decisions State per Phase: Record<phaseKey, Record<changeIndex, 'accepted' | 'rejected' | 'pending'>>
  const [decisions, setDecisions] = useState<Record<string, Record<number, ChangeDecision>>>(() => {
    const initial: Record<string, Record<number, ChangeDecision>> = {};
    phaseTabs.forEach((tab) => {
      initial[tab.key] = {};
      (tab.changes || []).forEach((_, idx) => {
        initial[tab.key][idx] = "pending";
      });
    });
    return initial;
  });

  if (!isOpen || !proposal) return null;

  // Smart Proportional Scroll Synchronization Handlers
  const handleScrollLeft = () => {
    if (isSyncingRef.current) return;
    const left = leftPaneRef.current;
    const right = rightPaneRef.current;
    if (!left || !right) return;

    const maxLeft = left.scrollHeight - left.clientHeight;
    const maxRight = right.scrollHeight - right.clientHeight;

    if (maxLeft <= 0 || maxRight <= 0) return;

    isSyncingRef.current = true;
    const ratio = left.scrollTop / maxLeft;
    right.scrollTop = ratio * maxRight;

    requestAnimationFrame(() => {
      isSyncingRef.current = false;
    });
  };

  const handleScrollRight = () => {
    if (isSyncingRef.current) return;
    const left = leftPaneRef.current;
    const right = rightPaneRef.current;
    if (!left || !right) return;

    const maxLeft = left.scrollHeight - left.clientHeight;
    const maxRight = right.scrollHeight - right.clientHeight;

    if (maxLeft <= 0 || maxRight <= 0) return;

    isSyncingRef.current = true;
    const ratio = right.scrollTop / maxRight;
    left.scrollTop = ratio * maxLeft;

    requestAnimationFrame(() => {
      isSyncingRef.current = false;
    });
  };

  // Helper to set decision with Module-Level Cascading Auto-Resolution
  const setItemDecision = (phaseKey: string, changeIndex: number, decision: ChangeDecision) => {
    const targetPhase = phaseTabs.find((t) => t.key === phaseKey);
    if (!targetPhase) return;

    const changes = targetPhase.changes || [];
    const targetChange = changes[changeIndex];
    if (!targetChange) return;

    const extractNum = (str: string, detail: string = "") => {
      const m1 = str.match(/^#?\s*(\d+)/) || str.match(/módul?o\s*(\d+)/i) || str.match(/#(\d+)/);
      if (m1) return m1[1];
      const m2 = detail.match(/módul?o\s*(\d+)/i) || detail.match(/#(\d+)/);
      return m2 ? m2[1] : "";
    };
    const cleanStr = (str: string) => str.toLowerCase().replace(/^#?\s*\d+[\.\)]\s*/, "").replace(/[^\w\s]/gi, "").trim();

    const targetNum = extractNum(targetChange.section, targetChange.detail);
    const targetClean = cleanStr(targetChange.section);

    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      nextPhaseMap[changeIndex] = decision;

      changes.forEach((c, idx) => {
        const cNum = extractNum(c.section, c.detail);
        const cClean = cleanStr(c.section);

        // 1. Strict Module Number Isolation: If both have module numbers, ONLY match if numbers are identical!
        if (targetNum && cNum) {
          if (targetNum === cNum) {
            nextPhaseMap[idx] = decision;
          }
          return; // STOP! Do not fall through to loose string matching!
        }

        // 2. Match ONLY by exact clean section title (no loose includes)
        if (targetClean && cClean && targetClean === cClean) {
          nextPhaseMap[idx] = decision;
        }
      });

      return {
        ...prev,
        [phaseKey]: nextPhaseMap,
      };
    });
  };

  // Bulk actions
  const handleAcceptAllInPhase = (phaseKey: string) => {
    const targetPhase = phaseTabs.find((t) => t.key === phaseKey);
    if (!targetPhase) return;
    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      (targetPhase.changes || []).forEach((_, idx) => {
        nextPhaseMap[idx] = "accepted";
      });
      return { ...prev, [phaseKey]: nextPhaseMap };
    });
  };

  const handleRejectAllInPhase = (phaseKey: string) => {
    const targetPhase = phaseTabs.find((t) => t.key === phaseKey);
    if (!targetPhase) return;
    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      (targetPhase.changes || []).forEach((_, idx) => {
        nextPhaseMap[idx] = "rejected";
      });
      return { ...prev, [phaseKey]: nextPhaseMap };
    });
  };

  const handleAcceptAllGlobal = () => {
    setDecisions(() => {
      const globalNext: Record<string, Record<number, ChangeDecision>> = {};
      phaseTabs.forEach((tab) => {
        globalNext[tab.key] = {};
        (tab.changes || []).forEach((_, idx) => {
          globalNext[tab.key][idx] = "accepted";
        });
      });
      return globalNext;
    });
  };

  // Click delegation for inline action buttons inside the proposed document
  const handleRightPaneClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const btn = (e.target as HTMLElement).closest("button[data-action]");
    if (!btn) return;

    const action = btn.getAttribute("data-action");
    const idxStr = btn.getAttribute("data-idx");
    if (!action || idxStr === null) return;

    const idx = parseInt(idxStr, 10);
    if (isNaN(idx)) return;

    if (action === "accept") {
      setItemDecision(activePhase.key, idx, "accepted");
    } else if (action === "reject") {
      setItemDecision(activePhase.key, idx, "rejected");
    } else if (action === "reset") {
      setItemDecision(activePhase.key, idx, "pending");
    }
  };

  // Scroll to section when pill is clicked
  const handleScrollToChange = (changeIdx: number) => {
    if (!rightPaneRef.current) return;
    const targetEl = rightPaneRef.current.querySelector(`#change-idx-${changeIdx}`);
    if (targetEl) {
      targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  // Metrics for active phase — Strictly bounded to `activePhase.changes.length`
  const activeChanges = activePhase.changes || [];
  const activeDecisionsMap = decisions[activePhase.key] || {};
  let activeAcceptedCount = 0;
  let activeRejectedCount = 0;

  activeChanges.forEach((_, idx) => {
    const dec = activeDecisionsMap[idx] || "pending";
    if (dec === "accepted") activeAcceptedCount++;
    else if (dec === "rejected") activeRejectedCount++;
  });

  const activePendingCount = Math.max(0, activeChanges.length - activeAcceptedCount - activeRejectedCount);

  // Global metrics across all phases with changes
  let totalChangesGlobal = 0;
  let totalAcceptedGlobal = 0;
  let totalRejectedGlobal = 0;
  let totalPendingGlobal = 0;

  phaseTabs.forEach((tab) => {
    if (tab.impact_level === "sin_cambio") return;
    const tabChanges = tab.changes || [];
    const tabDecisions = decisions[tab.key] || {};
    totalChangesGlobal += tabChanges.length;

    let tAcc = 0;
    let tRej = 0;

    tabChanges.forEach((_, idx) => {
      const dec = tabDecisions[idx] || "pending";
      if (dec === "accepted") tAcc++;
      else if (dec === "rejected") tRej++;
    });

    totalAcceptedGlobal += tAcc;
    totalRejectedGlobal += tRej;
    totalPendingGlobal += Math.max(0, tabChanges.length - tAcc - tRej);
  });

  const isAllGlobalResolved = totalPendingGlobal === 0;
  const isNoChange = activePhase.impact_level === "sin_cambio";

  const leftHtml = isNoChange
    ? formatToHtml(activePhase.original_content)
    : diffHighlightHtml(activePhase.original_content, activePhase.proposed_content, "current", activeChanges, activeDecisionsMap);

  const rightHtml = isNoChange
    ? ""
    : diffHighlightHtml(activePhase.proposed_content, activePhase.original_content, "proposed", activeChanges, activeDecisionsMap);

  // Final apply handler
  const handleFinalApplySubmit = () => {
    // 1. Primary document (e.g. "roadmap", "brief", "specs")
    const primaryDecisionsMap = decisions[primaryDocKey] || {};
    const primaryChanges = proposal.changes || [];
    const primaryAccepted = primaryChanges.filter((_, idx) => (primaryDecisionsMap[idx] || "pending") === "accepted");
    const primaryAllRejected = primaryChanges.length > 0 && primaryAccepted.length === 0;

    const synthesizedPrimaryContent = primaryAllRejected
      ? currentContent
      : proposal.proposed_content;

    // 2. Downstream Impacts
    const synthesizedImpacts: DownstreamImpact[] = (proposal.downstream_impacts || []).map((imp) => {
      const phaseKey = `${imp.doc_key}_${imp.spec_id || "global"}`;
      const impDecisionsMap = decisions[phaseKey] || {};
      const impChanges = imp.changes || [];
      const impAccepted = impChanges.filter((_, idx) => (impDecisionsMap[idx] || "pending") === "accepted");
      const impAllRejected = impChanges.length > 0 && impAccepted.length === 0;

      return {
        ...imp,
        impact_level: impAllRejected ? "sin_cambio" : imp.impact_level,
        changes: impAccepted,
        proposed_content: impAllRejected ? imp.original_content : imp.proposed_content,
      };
    });

    const finalSynthesizedProposal: ProposalData = {
      ...proposal,
      changes: primaryAccepted,
      proposed_content: synthesizedPrimaryContent,
      downstream_impacts: synthesizedImpacts,
    };

    onApply(finalSynthesizedProposal);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-3 sm:p-5 animate-in fade-in duration-200">
      {/* Custom Ultra-Thin Scrollbar CSS */}
      <style>{`
        .custom-thin-scroll::-webkit-scrollbar {
          height: 4px;
          width: 4px;
        }
        .custom-thin-scroll::-webkit-scrollbar-track {
          background: transparent;
        }
        .custom-thin-scroll::-webkit-scrollbar-thumb {
          background: #cbd5e1;
          border-radius: 9999px;
        }
        .custom-thin-scroll::-webkit-scrollbar-thumb:hover {
          background: #94a3b8;
        }
      `}</style>

      <div className="flex h-[92vh] w-[95vw] max-w-[1440px] flex-col rounded-2xl bg-white shadow-2xl overflow-hidden border border-slate-300/80">
        {/* Header - Fixed Height & Protected Against Text Overflows */}
        <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-50/95 px-6 py-3 shrink-0 gap-4">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-indigo-600 text-white shadow-xs">
              <FileDiff className="h-4.5 w-4.5 shrink-0" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2.5">
                <h3 className="text-sm font-bold text-slate-900 tracking-tight shrink-0">
                  Revisión de Propuesta Multi-Fase
                </h3>
                <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 border border-indigo-200/60 shrink-0">
                  {activePhase.label}
                </span>
              </div>
              <p
                className="text-xs text-slate-500 font-normal mt-0.5 leading-snug line-clamp-1 max-w-2xl"
                title={activePhase.proposed_summary}
              >
                {activePhase.proposed_summary}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {/* Global Bulk Shortcut */}
            <button
              onClick={handleAcceptAllGlobal}
              className="flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50/90 px-3.5 py-1.5 text-xs font-bold text-indigo-800 shadow-2xs hover:bg-indigo-600 hover:text-white transition-all cursor-pointer whitespace-nowrap shrink-0"
              title="Aceptar todos los cambios en todas las fases con un clic"
            >
              <CheckCheck className="h-3.5 w-3.5 shrink-0" /> Aceptar Todo en Todas las Fases
            </button>

            {!isNoChange && (
              <div className="flex items-center rounded-xl bg-slate-200/60 p-1 text-xs font-medium text-slate-600 shrink-0">
                <button
                  onClick={() => setViewMode("split")}
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 transition-all whitespace-nowrap ${
                    viewMode === "split"
                      ? "bg-white text-slate-900 shadow-xs font-semibold"
                      : "hover:text-slate-900 text-slate-500"
                  }`}
                >
                  <ArrowLeftRight className="h-3.5 w-3.5" /> Split-View
                </button>
                <button
                  onClick={() => setViewMode("proposed")}
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 transition-all whitespace-nowrap ${
                    viewMode === "proposed"
                      ? "bg-white text-slate-900 shadow-xs font-semibold"
                      : "hover:text-slate-900 text-slate-500"
                  }`}
                >
                  <Eye className="h-3.5 w-3.5" /> Vista Previa
                </button>
              </div>
            )}

            <button
              onClick={onClose}
              className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-200/60 hover:text-slate-700 transition shrink-0"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Multi-Phase Navigation Tabs */}
        {phaseTabs.length > 1 && (
          <div className="border-b border-slate-200 bg-slate-100/70 px-6 pt-2 pb-0 flex items-center gap-1.5 overflow-x-auto shrink-0 custom-thin-scroll">
            <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider mr-2 shrink-0">
              Fases Impactadas:
            </span>
            {phaseTabs.map((tab) => {
              const isActive = activePhaseKey === tab.key;
              const tabChanges = tab.changes || [];
              const tabDecisionsMap = decisions[tab.key] || {};
              let tAcc = 0;
              let tRej = 0;
              tabChanges.forEach((_, idx) => {
                const dec = tabDecisionsMap[idx] || "pending";
                if (dec === "accepted") tAcc++;
                else if (dec === "rejected") tRej++;
              });
              const tPend = Math.max(0, tabChanges.length - tAcc - tRej);
              const isTabResolved = tabChanges.length > 0 && tPend === 0;

              return (
                <button
                  key={tab.key}
                  onClick={() => setActivePhaseKey(tab.key)}
                  className={`flex items-center gap-2 px-3.5 py-2 text-xs font-semibold rounded-t-xl border-t border-x transition-all shrink-0 cursor-pointer ${
                    isActive
                      ? "bg-white border-slate-300 text-indigo-950 shadow-2xs font-bold border-b-white -mb-[1px]"
                      : "bg-slate-200/50 border-transparent text-slate-600 hover:bg-slate-200/80 hover:text-slate-900"
                  }`}
                >
                  {tab.impact_level === "source" && (
                    <span className="h-2 w-2 rounded-full bg-indigo-600 shadow-2xs" />
                  )}
                  {tab.impact_level === "cambio_mayor" && (
                    <span className="h-2 w-2 rounded-full bg-rose-500 shadow-2xs animate-pulse" />
                  )}
                  {tab.impact_level === "cambio_menor" && (
                    <span className="h-2 w-2 rounded-full bg-amber-500 shadow-2xs" />
                  )}
                  {tab.impact_level === "sin_cambio" && (
                    <span className="h-2 w-2 rounded-full bg-slate-400" />
                  )}

                  <span>{tab.label}</span>

                  {tab.impact_level === "sin_cambio" ? (
                    <span className="rounded-full bg-slate-200/80 px-2 py-0.2 text-[10px] font-medium text-slate-500">
                      Sin cambios
                    </span>
                  ) : isTabResolved ? (
                    <span className="rounded-full bg-emerald-100 px-2 py-0.2 text-[10px] font-bold text-emerald-800 border border-emerald-200/60 flex items-center gap-1">
                      <Check className="h-3 w-3 text-emerald-600" /> {tAcc}/{tabChanges.length} OK
                    </span>
                  ) : (
                    <span className="rounded-full bg-amber-100 px-2 py-0.2 text-[10px] font-bold text-amber-800 border border-amber-200/60 flex items-center gap-1">
                      <AlertCircle className="h-3 w-3 text-amber-600" /> {tPend} pend.
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        )}

        {/* Clean 2-Row Top Bar */}
        {!isNoChange && activeChanges.length > 0 && (
          <div className="border-b border-slate-200/80 bg-slate-50/70 px-6 py-2.5 flex flex-col gap-2 shrink-0 text-xs">
            {/* Row 1: Header title & Bulk Actions */}
            <div className="flex items-center justify-between gap-4">
              <div className="flex items-center gap-2 font-semibold text-slate-800 text-xs">
                <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                <span className="font-bold text-slate-900">Secciones Afectadas ({activePhase.label}):</span>
                <span className="text-[11px] text-slate-500 font-normal">
                  ({activeAcceptedCount} Aceptados · {activeRejectedCount} Rechazados ·{" "}
                  <span className={activePendingCount > 0 ? "font-bold text-amber-600" : "text-slate-500"}>
                    {activePendingCount} Pendientes
                  </span>
                  )
                </span>
              </div>

              {/* Bulk Actions for Active Phase */}
              <div className="flex items-center gap-2 shrink-0">
                <button
                  onClick={() => handleAcceptAllInPhase(activePhase.key)}
                  className="flex items-center gap-1 px-3 py-1 rounded-xl bg-emerald-50 text-emerald-800 border border-emerald-200/90 hover:bg-emerald-600 hover:text-white font-bold transition cursor-pointer text-[11px] shadow-2xs"
                >
                  <CheckCheck className="h-3.5 w-3.5" /> Aceptar Todos en esta fase
                </button>
                <button
                  onClick={() => handleRejectAllInPhase(activePhase.key)}
                  className="flex items-center gap-1 px-3 py-1 rounded-xl bg-rose-50 text-rose-800 border border-rose-200/90 hover:bg-rose-600 hover:text-white font-bold transition cursor-pointer text-[11px] shadow-2xs"
                >
                  <Ban className="h-3.5 w-3.5" /> Rechazar Todos en esta fase
                </button>
              </div>
            </div>

            {/* Row 2: Section Pills Container with Custom Thin Scrollbar */}
            <div className="flex items-center gap-1.5 overflow-x-auto pb-1.5 custom-thin-scroll">
              {activeChanges.map((c, i) => {
                const dec = activeDecisionsMap[i] || "pending";
                return (
                  <button
                    key={i}
                    onClick={() => handleScrollToChange(i)}
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-lg text-[11px] font-medium border transition cursor-pointer shrink-0 shadow-2xs ${
                      dec === "accepted"
                        ? "bg-emerald-100 text-emerald-900 border-emerald-300 font-bold"
                        : dec === "rejected"
                        ? "bg-rose-100 text-rose-900 border-rose-300 line-through opacity-75"
                        : "bg-white text-slate-800 border-amber-200/90 hover:border-indigo-300"
                    }`}
                    title="Hacer clic para ir directamente al texto en el documento"
                  >
                    <span className="font-bold font-mono text-[9px] uppercase tracking-wider px-1.5 py-0.2 rounded-md bg-slate-100">
                      {c.action}
                    </span>
                    <span className="font-semibold text-slate-800">{c.section}</span>
                    {dec === "accepted" && <span className="text-emerald-700 font-bold ml-0.5">✓</span>}
                    {dec === "rejected" && <span className="text-rose-700 font-bold ml-0.5">✕</span>}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Main Body Content */}
        <div className="flex-1 overflow-hidden bg-slate-50/30">
          {isNoChange ? (
            /* Single Left View when NO CHANGE is required for active phase */
            <div className="flex flex-col h-full overflow-hidden bg-white">
              <div className="bg-slate-100/90 border-b border-slate-200 px-6 py-3 text-xs font-bold text-slate-700 flex items-center justify-between shrink-0">
                <div className="flex items-center gap-2 text-slate-700">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span>Contenido Actual de {activePhase.label} — Sin Cambios Necesarios</span>
                </div>
                <span className="text-[11px] text-slate-500 font-medium bg-slate-200/70 px-2.5 py-0.5 rounded-md">
                  Evaluado por IA como Compatible
                </span>
              </div>

              {activePhase.reasoning && (
                <div className="bg-slate-50 border-b border-slate-200/70 px-6 py-2.5 text-xs text-slate-600 italic">
                  💡 {activePhase.reasoning}
                </div>
              )}

              <div className="flex-1 overflow-y-auto p-8 kosmo-scroll">
                <div
                  className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                  dangerouslySetInnerHTML={{ __html: leftHtml }}
                />
              </div>
            </div>
          ) : viewMode === "split" ? (
            /* Split View when active phase HAS changes */
            <div className="grid h-full grid-cols-[1fr_auto_1fr] overflow-hidden">
              {/* Left Pane: Current Version */}
              <div className="flex flex-col h-full overflow-hidden bg-white">
                <div className="bg-slate-100/90 border-b border-slate-200/90 px-6 py-2.5 text-xs font-bold text-slate-700 flex items-center justify-between shrink-0">
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full bg-slate-400" />
                    <span className="font-bold text-slate-800">Versión Actual ({activePhase.label})</span>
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

              {/* Center Divider */}
              <div className="w-[3px] bg-slate-300/90 relative flex items-center justify-center shrink-0">
                <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 left-1/2 z-10 grid h-7 w-7 place-items-center rounded-full bg-white border border-slate-300 shadow-xs text-slate-500">
                  <ArrowLeftRight className="h-3.5 w-3.5 text-indigo-600" />
                </div>
              </div>

              {/* Right Pane: Proposed Version with Inline Action Controls */}
              <div className="flex flex-col h-full overflow-hidden bg-white">
                <div className="bg-emerald-50/60 border-b border-emerald-100 px-6 py-2.5 text-xs font-bold text-emerald-950 flex items-center justify-between shrink-0">
                  <div className="flex items-center gap-2">
                    <span className="h-2.5 w-2.5 rounded-full bg-emerald-600" />
                    <span className="font-bold text-emerald-950">Versión Propuesta ({activePhase.label})</span>
                  </div>
                  <span className="text-[11px] text-slate-700 bg-white border border-slate-200 px-2.5 py-0.5 rounded-md flex items-center gap-2 font-medium">
                    <span className="text-amber-700 font-bold">● Resuelve los cambios directamente en el texto</span>
                  </span>
                </div>

                <div
                  ref={rightPaneRef}
                  onScroll={handleScrollRight}
                  onClick={handleRightPaneClick}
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
                  Vista previa del documento {activePhase.label} con los cambios aceptados.
                </span>
              </div>
              <div
                className="markdown-body prose max-w-none bg-white p-10 rounded-2xl border border-slate-200/90 shadow-sm w-full"
                dangerouslySetInnerHTML={{ __html: formatToHtml(activePhase.proposed_content) }}
              />
            </div>
          )}
        </div>

        {/* Footer Actions & Gatekeeping Button */}
        <div className="flex items-center justify-between border-t border-slate-200/80 bg-slate-50/95 px-6 py-3.5 shrink-0">
          <button
            onClick={() => {
              if (onDiscard) onDiscard(proposal);
              onClose();
            }}
            className="flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50/80 px-4 py-2 text-xs font-semibold text-rose-700 shadow-2xs hover:bg-rose-600 hover:text-white hover:border-rose-600 transition-all duration-200 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" /> Descartar Toda la Propuesta
          </button>

          <div className="flex items-center gap-3">
            {/* Gatekeeping apply button */}
            {!isAllGlobalResolved ? (
              <div className="flex items-center gap-3">
                <span className="text-xs text-amber-700 font-semibold bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-xl flex items-center gap-1.5">
                  <AlertCircle className="h-4 w-4 text-amber-600 animate-pulse" />
                  Resuelve todos los cambios en el texto ({totalPendingGlobal} pendientes)
                </span>
                <button
                  disabled
                  className="flex items-center gap-2 rounded-xl bg-slate-300 px-6 py-2 text-xs font-bold text-slate-500 shadow-none cursor-not-allowed opacity-70"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Aplicar Propuesta Final
                </button>
              </div>
            ) : (
              <button
                onClick={handleFinalApplySubmit}
                className="flex items-center gap-2 rounded-xl bg-emerald-600 px-6 py-2.5 text-xs font-bold text-white shadow-md hover:bg-emerald-700 active:scale-98 transition-all duration-150 cursor-pointer"
              >
                <Check className="h-4 w-4" />
                Aplicar Propuesta Final ({totalAcceptedGlobal} Aceptados / {totalRejectedGlobal} Rechazados)
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
