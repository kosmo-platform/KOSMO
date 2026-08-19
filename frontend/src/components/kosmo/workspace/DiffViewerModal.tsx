import { useState, useRef, useEffect, useCallback, useMemo } from "react";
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
  Layers,
  ChevronDown,
  ChevronRight,
  FolderTree,
  GripHorizontal,
  GripVertical,
} from "lucide-react";
import { mdToHtml } from "@/lib/markdown";
import type { SpecRef } from "@/lib/types";

export type DownstreamImpact = {
  doc_key: string;
  spec_id: string | null;
  spec_name?: string;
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
  doc_key?: string;
  spec_id?: string | null;
  spec_name?: string;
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
  spec_name?: string;
  category: "global" | "spec";
  impact_level: "source" | "sin_cambio" | "cambio_menor" | "cambio_mayor";
  reasoning?: string;
  proposed_summary: string;
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }>;
  original_content: string;
  proposed_content: string;
};

export type ChangeDecision = "accepted" | "rejected" | "pending";

const SUBPHASE_LABELS: Record<string, string> = {
  overview: "Overview",
  requirements: "Requerimientos",
  design: "Diseño",
  tasks: "Tareas",
  code: "Código",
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
  changes: Array<{ action: "modify" | "add" | "delete"; section: string; detail: string }> = [],
  decisionsMap: Record<number, ChangeDecision> = {},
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
        .filter(Boolean),
    );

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

    const extractNum = (str: string, detail: string = "") => {
      const m1 = str.match(/^#?\s*(\d+)/) || str.match(/módul?o\s*(\d+)/i) || str.match(/#(\d+)/);
      if (m1) return m1[1];
      const m2 = detail.match(/módul?o\s*(\d+)/i) || detail.match(/#(\d+)/);
      return m2 ? m2[1] : "";
    };

    const changeGroups: Array<{
      groupIdx: number;
      changeIndices: number[];
      section: string;
      detail: string;
      action: "modify" | "add" | "delete";
      num: string;
    }> = [];

    const getCoreSubject = (section: string, detail: string = "") => {
      const mMatch =
        detail.match(/módul?o\s*\d+\s*[:-]?\s*([^,.\n]+)/i) ||
        section.match(/módul?o\s*\d+\s*[:-]?\s*([^,.\n]+)/i) ||
        section.match(/\d+[.)]\s*([^,.\n]+)/i);
      const subject = mMatch ? mMatch[1] : section;
      return subject
        .toLowerCase()
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/\bmódul?o\b\s*\d*/gi, "")
        .replace(/^#?\s*\d+[.)]\s*/g, "")
        .replace(/[^\w\s]/gi, " ")
        .replace(/\s+/g, " ")
        .trim();
    };

    changes.forEach((c, changeIdx) => {
      const num = extractNum(c.section, c.detail);
      const resolvedSection = c.section || c.detail || "Módulo";
      const subject = getCoreSubject(resolvedSection, c.detail);

      const group = changeGroups.find((g) => {
        if (num && g.num) return num === g.num;
        if (subject.length > 3 && g.section.length > 3) {
          const gSubject = getCoreSubject(g.section, g.detail);
          return subject === gSubject || subject.includes(gSubject) || gSubject.includes(subject);
        }
        return false;
      });

      if (group) {
        group.changeIndices.push(changeIdx);
      } else {
        changeGroups.push({
          groupIdx: changeGroups.length,
          changeIndices: [changeIdx],
          section: resolvedSection,
          detail: c.detail,
          action: c.action || "modify",
          num: num,
        });
      }
    });

    changeGroups.forEach((g) => {
      const primaryIdx = g.changeIndices[0];
      const decision = decisionsMap[primaryIdx] || "pending";
      const isAccepted = decision === "accepted";
      const isRejected = decision === "rejected";

      // Pass 1: Headings (H1-H6)
      const headingCandidates = Array.from(
        doc.body.querySelectorAll("h1, h2, h3, h4, h5, h6"),
      ) as HTMLElement[];
      let targetEl =
        headingCandidates.find((el) => {
          if (el.hasAttribute("data-change-idx")) return false;
          const txt = (el.textContent || "").trim();
          const numH = extractNum(txt);
          if (g.num && numH && g.num === numH) return true;
          const elSubject = getCoreSubject(txt, "");
          const groupSubject = getCoreSubject(g.section, g.detail);
          return (
            groupSubject.length > 3 &&
            elSubject.length > 3 &&
            (groupSubject === elSubject ||
              groupSubject.includes(elSubject) ||
              elSubject.includes(groupSubject))
          );
        }) || null;

      // Pass 2: Tables & Table Cells
      if (!targetEl) {
        const tableCandidates = Array.from(
          doc.body.querySelectorAll("tr, td, th"),
        ) as HTMLElement[];
        targetEl =
          tableCandidates.find((el) => {
            if (el.hasAttribute("data-change-idx")) return false;
            const txt = (el.textContent || "").toLowerCase();
            const groupSubject = getCoreSubject(g.section, g.detail);
            return groupSubject.length > 3 && txt.includes(groupSubject);
          }) || null;
      }

      // Pass 3: List Items & Paragraphs
      if (!targetEl) {
        const bodyCandidates = Array.from(
          doc.body.querySelectorAll("li, p, blockquote"),
        ) as HTMLElement[];
        targetEl =
          bodyCandidates.find((el) => {
            if (el.hasAttribute("data-change-idx")) return false;
            const txt = (el.textContent || "").trim();
            const numH = extractNum(txt);
            if (g.num && numH && g.num === numH) return true;
            const elSubject = getCoreSubject(txt, "");
            const groupSubject = getCoreSubject(g.section, g.detail);
            return (
              groupSubject.length > 3 &&
              elSubject.length > 3 &&
              (groupSubject === elSubject ||
                groupSubject.includes(elSubject) ||
                elSubject.includes(groupSubject))
            );
          }) || null;
      }

      if (targetEl) {
        const insertTarget = targetEl.tagName.match(/^(TD|TH|TR)$/i)
          ? targetEl.closest("table") || targetEl
          : targetEl;

        g.changeIndices.forEach((idx) => {
          targetEl!.setAttribute("id", `change-idx-${idx}`);
        });
        targetEl.setAttribute("data-change-idx", String(primaryIdx));

        const toolbarContainer = doc.createElement("div");
        toolbarContainer.className =
          "not-prose my-3 flex items-center justify-between gap-2 rounded-xl bg-white px-3.5 py-2 border border-slate-200/90 shadow-sm text-xs font-sans not-italic font-normal text-slate-800";

        const rawTitle = g.section.trim();
        let shortTitle = rawTitle
          .split(/\s+para\s+/i)[0]
          .split(/\s+por\s+/i)[0]
          .trim();
        if (shortTitle.length > 50) {
          shortTitle = shortTitle.slice(0, 47) + "...";
        }

        const actionTag = g.action === "add" ? "ADD" : g.action === "delete" ? "DEL" : "EDIT";
        const actionBadgeClass =
          g.action === "add"
            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
            : g.action === "delete"
              ? "bg-rose-50 text-rose-700 border-rose-200"
              : "bg-indigo-50 text-indigo-700 border-indigo-200";

        const actionVerb =
          g.action === "add"
            ? "Nuevo Módulo"
            : g.action === "delete"
              ? "Módulo Eliminado"
              : "Módulo Modificado";

        let statusBadgeHtml = "";
        if (isAccepted) {
          statusBadgeHtml = `
            <div class="flex items-center gap-2 text-emerald-700 font-semibold text-[11px] min-w-0">
              <span class="inline-flex items-center justify-center h-4 w-4 shrink-0 rounded-full bg-emerald-600 text-white text-[9px] font-bold">✓</span>
              <span class="inline-block px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase border ${actionBadgeClass}">${actionTag}</span>
              <span class="truncate max-w-[280px]" title="${rawTitle} — ${g.detail}">${actionVerb}: ${shortTitle}</span>
            </div>
          `;
        } else if (isRejected) {
          statusBadgeHtml = `
            <div class="flex items-center gap-2 text-rose-700 font-semibold text-[11px] min-w-0">
              <span class="inline-flex items-center justify-center h-4 w-4 shrink-0 rounded-full bg-rose-600 text-white text-[9px] font-bold">✕</span>
              <span class="inline-block px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase border ${actionBadgeClass}">${actionTag}</span>
              <span class="truncate max-w-[280px]" title="${rawTitle} — ${g.detail}">Rechazado: ${shortTitle}</span>
            </div>
          `;
        } else {
          statusBadgeHtml = `
            <div class="flex items-center gap-2 text-slate-700 font-medium text-[11px] min-w-0">
              <span class="h-2 w-2 shrink-0 rounded-full bg-amber-500 animate-pulse"></span>
              <span class="inline-block px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase border ${actionBadgeClass}">${actionTag}</span>
              <span class="truncate max-w-[280px]" title="${rawTitle} — ${g.detail}">${actionVerb}: ${shortTitle}</span>
            </div>
          `;
        }

        toolbarContainer.innerHTML = `
          ${statusBadgeHtml}
          <div class="flex items-center gap-1.5 shrink-0">
            <button data-action="accept" data-idx="${primaryIdx}" class="inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition cursor-pointer ${
              isAccepted
                ? "bg-emerald-600 text-white shadow-xs ring-1 ring-emerald-500"
                : "bg-slate-100 text-slate-700 hover:bg-emerald-600 hover:text-white"
            }">
              ✓ Aceptar Módulo
            </button>

            <button data-action="reject" data-idx="${primaryIdx}" class="inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-semibold transition cursor-pointer ${
              isRejected
                ? "bg-rose-600 text-white shadow-xs ring-1 ring-rose-500"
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
          isAccepted ? "bg-emerald-50/70" : isRejected ? "bg-rose-50/70" : "bg-amber-50/70",
          "border-l-3",
          isAccepted ? "border-emerald-500" : isRejected ? "border-rose-400" : "border-amber-500",
          isAccepted ? "text-emerald-950" : isRejected ? "text-rose-950" : "text-slate-900",
          "pl-4",
          "pr-3",
          "py-2",
          "my-2",
          "rounded-r-xl",
          "transition-all",
        );
        if (isRejected) targetEl.classList.add("line-through", "opacity-75");

        insertTarget.parentNode?.insertBefore(toolbarContainer, insertTarget);

        if (["H1", "H2", "H3", "H4"].includes(targetEl.tagName)) {
          let curr = targetEl.nextElementSibling;
          while (curr && !["H1", "H2", "H3", "H4"].includes(curr.tagName)) {
            if (!curr.classList.contains("not-prose")) {
              curr.classList.add(
                isAccepted ? "bg-emerald-50/70" : isRejected ? "bg-rose-50/70" : "bg-amber-50/70",
                "border-l-3",
                isAccepted
                  ? "border-emerald-500"
                  : isRejected
                    ? "border-rose-400"
                    : "border-amber-500",
                isAccepted ? "text-emerald-950" : isRejected ? "text-rose-950" : "text-slate-900",
                "pl-4",
                "pr-3",
                "py-2",
                "my-2",
                "rounded-r-xl",
                "transition-all",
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
  specs = [],
}: {
  isOpen: boolean;
  onClose: () => void;
  currentContent: string;
  proposal: ProposalData;
  onApply: (proposal: ProposalData) => void;
  onDiscard?: (proposal: ProposalData) => void;
  specs?: SpecRef[];
}) {
  const [viewMode, setViewMode] = useState<"split" | "proposed">("split");
  const leftPaneRef = useRef<HTMLDivElement>(null);
  const rightPaneRef = useRef<HTMLDivElement>(null);
  const isSyncingRef = useRef<boolean>(false);

  // Draggable sizing state
  const [sidebarWidth, setSidebarWidth] = useState<number>(330);
  const [topHeightPercent, setTopHeightPercent] = useState<number>(50);
  const isDraggingHorizontal = useRef<boolean>(false);
  const isDraggingVertical = useRef<boolean>(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);

  const isProposalApplied = proposal?.status === "applied";

  // Build Phase Tabs array (Global Phases + Downstream Impacts + Project Specs)
  const getDocLabel = (docKey: string) => {
    switch (docKey) {
      case "roadmap":
        return "Roadmap";
      case "specs":
        return "Specifications";
      case "brief":
      case "discovery":
        return "Discovery";
      case "overview":
        return "Overview";
      case "requirements":
        return "Requerimientos";
      case "design":
        return "Diseño";
      case "tasks":
        return "Tareas";
      case "code":
        return "Código";
      default:
        return "Documento Maestro";
    }
  };

  const primaryDocKey = proposal?.doc_key || "brief";
  const primarySpecId = proposal?.spec_id || null;

  // 1. Build list of phase tabs from proposal & downstream impacts
  const phaseTabs = useMemo<PhaseTab[]>(
    () => [
      {
        key: `${primaryDocKey}_${primarySpecId || "global"}`,
        label: getDocLabel(primaryDocKey),
        doc_key: primaryDocKey,
        spec_id: primarySpecId,
        spec_name: proposal?.spec_name,
        category: primarySpecId ? "spec" : "global",
        impact_level: "source",
        proposed_summary: proposal?.summary || "Propuesta de cambios",
        changes: proposal?.changes || [],
        original_content: isProposalApplied
          ? proposal?.proposed_content || ""
          : currentContent || "",
        proposed_content: proposal?.proposed_content || "",
      },
      ...(proposal?.downstream_impacts || []).map((imp) => ({
        key: `${imp.doc_key}_${imp.spec_id || "global"}`,
        label: imp.name || getDocLabel(imp.doc_key),
        doc_key: imp.doc_key,
        spec_id: imp.spec_id,
        spec_name: imp.spec_name,
        category: (imp.spec_id ? "spec" : "global") as "global" | "spec",
        impact_level: imp.impact_level,
        reasoning: imp.reasoning,
        proposed_summary: imp.proposed_summary,
        changes: imp.changes || [],
        original_content: isProposalApplied
          ? imp.proposed_content || ""
          : imp.original_content || "",
        proposed_content: imp.proposed_content || "",
      })),
    ],
    [primaryDocKey, primarySpecId, proposal, isProposalApplied, currentContent],
  );

  const specSubphaseKeys = ["overview", "requirements", "design", "tasks", "code"];
  const globalTabs = phaseTabs.filter((t) => t.category === "global");

  // Track expanded state for spec modules in the left sidebar tree (closed by default)
  const [expandedSpecs, setExpandedSpecs] = useState<Record<string, boolean>>({});

  const toggleSpecExpand = (specId: string) => {
    setExpandedSpecs((prev) => ({
      ...prev,
      [specId]: !prev[specId],
    }));
  };

  const [activePhaseKey, setActivePhaseKey] = useState<string>(
    `${primaryDocKey}_${primarySpecId || "global"}`,
  );

  const activePhase = phaseTabs.find((t) => t.key === activePhaseKey) || phaseTabs[0];

  // Granular Item Decisions State per Phase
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

  // Re-sync decisions if phaseTabs change
  useEffect(() => {
    setDecisions((prev) => {
      const next = { ...prev };
      phaseTabs.forEach((tab) => {
        if (!next[tab.key]) {
          next[tab.key] = {};
        }
        (tab.changes || []).forEach((_, idx) => {
          if (!next[tab.key][idx]) {
            next[tab.key][idx] = "pending";
          }
        });
      });
      return next;
    });
  }, [phaseTabs]);

  // Resizing mouse listeners
  const handleMouseMove = useCallback((e: MouseEvent) => {
    if (isDraggingHorizontal.current && containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const newWidth = Math.max(260, Math.min(520, e.clientX - rect.left));
      setSidebarWidth(newWidth);
    }
    if (isDraggingVertical.current && sidebarRef.current) {
      const rect = sidebarRef.current.getBoundingClientRect();
      const relativeY = e.clientY - rect.top;
      const newPercent = Math.max(25, Math.min(75, (relativeY / rect.height) * 100));
      setTopHeightPercent(newPercent);
    }
  }, []);

  const handleMouseUp = useCallback(() => {
    isDraggingHorizontal.current = false;
    isDraggingVertical.current = false;
    document.body.style.cursor = "default";
    document.body.style.userSelect = "auto";
  }, []);

  useEffect(() => {
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [handleMouseMove, handleMouseUp]);

  const startHorizontalDrag = () => {
    isDraggingHorizontal.current = true;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  };

  const startVerticalDrag = () => {
    isDraggingVertical.current = true;
    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";
  };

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
    const cleanStr = (str: string) =>
      str
        .toLowerCase()
        .replace(/^#?\s*\d+[.)]\s*/, "")
        .replace(/[^\w\s]/gi, "")
        .trim();

    const targetNum = extractNum(targetChange.section, targetChange.detail);
    const targetClean = cleanStr(targetChange.section);

    setDecisions((prev) => {
      const nextPhaseMap = { ...(prev[phaseKey] || {}) };
      nextPhaseMap[changeIndex] = decision;

      changes.forEach((c, idx) => {
        const cNum = extractNum(c.section, c.detail);
        const cClean = cleanStr(c.section);

        if (targetNum && cNum) {
          if (targetNum === cNum) {
            nextPhaseMap[idx] = decision;
          }
          return;
        }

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

  // Smooth scroll to section in right pane
  const handleScrollToChange = (changeIdx: number) => {
    if (!rightPaneRef.current) return;
    const targetEl = rightPaneRef.current.querySelector(`#change-idx-${changeIdx}`);
    if (targetEl) {
      targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  // Metrics for active phase
  const activeChanges = activePhase.changes || [];
  const activeDecisionsMap = decisions[activePhase.key] || {};
  let activeAcceptedCount = 0;
  let activeRejectedCount = 0;

  activeChanges.forEach((_, idx) => {
    const dec = activeDecisionsMap[idx] || "pending";
    if (dec === "accepted") activeAcceptedCount++;
    else if (dec === "rejected") activeRejectedCount++;
  });

  const activePendingCount = Math.max(
    0,
    activeChanges.length - activeAcceptedCount - activeRejectedCount,
  );

  // Global metrics across all phases with changes
  let totalChangesGlobal = 0;
  let totalAcceptedGlobal = 0;
  let totalRejectedGlobal = 0;
  let totalPendingGlobal = 0;
  let totalPhasesWithChanges = 0;

  phaseTabs.forEach((tab) => {
    const tabChanges = tab.changes || [];
    if (tabChanges.length > 0) {
      totalPhasesWithChanges++;
    }
    if (tab.impact_level === "sin_cambio") return;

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
    : diffHighlightHtml(
        activePhase.original_content,
        activePhase.proposed_content,
        "current",
        activeChanges,
        activeDecisionsMap,
      );

  const rightHtml = isNoChange
    ? ""
    : diffHighlightHtml(
        activePhase.proposed_content,
        activePhase.original_content,
        "proposed",
        activeChanges,
        activeDecisionsMap,
      );

  // Final apply handler
  const handleFinalApplySubmit = () => {
    // 1. Primary document
    const primaryKey = `${primaryDocKey}_${primarySpecId || "global"}`;
    const primaryDecisionsMap = decisions[primaryKey] || {};
    const primaryChanges = proposal.changes || [];
    // Changes that are NOT explicitly rejected are accepted
    const primaryAccepted = primaryChanges.filter(
      (_, idx) => primaryDecisionsMap[idx] !== "rejected",
    );
    const primaryAllRejected = primaryChanges.length > 0 && primaryAccepted.length === 0;

    const synthesizedPrimaryContent = primaryAllRejected
      ? currentContent
      : proposal.proposed_content;

    // 2. Downstream Impacts
    const synthesizedImpacts: DownstreamImpact[] = (proposal.downstream_impacts || []).map(
      (imp) => {
        const phaseKey = `${imp.doc_key}_${imp.spec_id || "global"}`;
        const impDecisionsMap = decisions[phaseKey] || {};
        const impChanges = imp.changes || [];
        // Changes that are NOT explicitly rejected are accepted
        const impAccepted = impChanges.filter(
          (_, idx) => impDecisionsMap[idx] !== "rejected",
        );
        const impAllRejected = impChanges.length > 0 && impAccepted.length === 0;

        return {
          ...imp,
          impact_level: impAllRejected ? "sin_cambio" : imp.impact_level,
          changes: impAccepted,
          proposed_content: impAllRejected ? imp.original_content : imp.proposed_content,
        };
      },
    );

    const finalSynthesizedProposal: ProposalData = {
      ...proposal,
      changes: primaryAccepted,
      proposed_content: synthesizedPrimaryContent,
      downstream_impacts: synthesizedImpacts,
    };

    onApply(finalSynthesizedProposal);
    onClose();
  };

  // Calculate specs impacted counts
  const totalSpecsCount = specs?.length || 0;
  const impactedSpecIds = new Set(
    (proposal?.downstream_impacts || [])
      .filter((imp) => imp.spec_id && imp.impact_level !== "sin_cambio")
      .map((imp) => imp.spec_id),
  );
  const impactedSpecsCount = impactedSpecIds.size;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-2 sm:p-4 animate-in fade-in duration-200">
      {/* Custom Ultra-Thin Scrollbar */}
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

      <div className="flex h-[94vh] w-[98vw] max-w-[1580px] flex-col rounded-2xl bg-white shadow-2xl overflow-hidden border border-slate-200/80">
        {/* Top Header */}
        <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-50/95 px-5 py-2.5 shrink-0 gap-4">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="grid h-8.5 w-8.5 shrink-0 place-items-center rounded-xl bg-indigo-600 text-white shadow-xs">
              <FileDiff className="h-4 w-4 shrink-0" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <h3 className="text-[13px] font-bold text-slate-900 tracking-tight shrink-0">
                  Revisión de Propuesta Multi-Fase
                </h3>
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 border border-indigo-200/60 shrink-0">
                  {impactedSpecsCount > 0
                    ? `${impactedSpecsCount} de ${totalSpecsCount || impactedSpecsCount} especificaciones impactadas`
                    : `${totalPhasesWithChanges || 1} fases con cambios`}
                </span>
              </div>
              <p
                className="text-[11px] text-slate-500 font-normal mt-0.5 leading-snug line-clamp-1 max-w-3xl"
                title={proposal.summary}
              >
                {proposal.summary}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {/* Global Bulk Accept */}
            <button
              onClick={handleAcceptAllGlobal}
              className="flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-indigo-700 transition-all cursor-pointer whitespace-nowrap shrink-0"
              title="Aceptar todos los cambios en todas las fases con un clic"
            >
              <CheckCheck className="h-3.5 w-3.5 shrink-0" /> Aceptar Todo en Todas las Fases
            </button>

            {!isNoChange && (
              <div className="flex items-center rounded-xl bg-slate-200/60 p-1 text-xs font-medium text-slate-600 shrink-0">
                <button
                  onClick={() => setViewMode("split")}
                  className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 transition-all whitespace-nowrap ${
                    viewMode === "split"
                      ? "bg-white text-slate-900 shadow-xs font-semibold"
                      : "hover:text-slate-900 text-slate-500"
                  }`}
                >
                  <ArrowLeftRight className="h-3 w-3" /> Split-View
                </button>
                <button
                  onClick={() => setViewMode("proposed")}
                  className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1 transition-all whitespace-nowrap ${
                    viewMode === "proposed"
                      ? "bg-white text-slate-900 shadow-xs font-semibold"
                      : "hover:text-slate-900 text-slate-500"
                  }`}
                >
                  <Eye className="h-3 w-3" /> Vista Previa
                </button>
              </div>
            )}

            <button
              onClick={onClose}
              className="grid h-7.5 w-7.5 place-items-center rounded-lg text-slate-400 hover:bg-slate-200/60 hover:text-slate-700 transition shrink-0"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Modal Body: Left Inspector Sidebar + Right Content Workspace */}
        <div ref={containerRef} className="flex flex-1 min-h-0 overflow-hidden relative">
          {/* ── Left Sidebar: Git-Style 2-Part Vertical Inspector (Resizable) ── */}
          <aside
            ref={sidebarRef}
            style={{ width: `${sidebarWidth}px` }}
            className="shrink-0 border-r border-slate-200/90 bg-slate-50/60 flex flex-col min-h-0 overflow-hidden relative select-none"
          >
            {/* Top Half: Impacted Phases & Specs Tree */}
            <div
              style={{ height: `${topHeightPercent}%` }}
              className="min-h-[120px] flex flex-col overflow-hidden bg-slate-50/40"
            >
              <div className="px-3.5 py-2 border-b border-slate-200/80 bg-slate-100/60 flex items-center justify-between shrink-0">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600 uppercase tracking-wider">
                  <Layers className="h-3 w-3 text-indigo-600" />
                  <span>Fases Impactadas</span>
                </div>
                <span className="text-[10px] font-medium text-indigo-700 bg-indigo-50/80 px-1.5 py-0.2 rounded border border-indigo-100">
                  {phaseTabs.length} fases
                </span>
              </div>

              <div className="flex-1 overflow-y-auto p-2.5 space-y-3 custom-thin-scroll">
                {/* Global Phases Group */}
                <div>
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 uppercase tracking-wider mb-1 px-1">
                    <Layers className="h-3 w-3 text-indigo-600" />
                    <span>Fases globales</span>
                  </div>

                  <div className="space-y-0.5">
                    {globalTabs.map((tab) => {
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
                          className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-xs transition-all cursor-pointer text-left ${
                            isActive
                              ? "bg-white text-indigo-950 shadow-xs border border-indigo-200 font-semibold"
                              : "hover:bg-slate-200/50 text-slate-700 font-normal"
                          }`}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            {tab.impact_level === "source" ? (
                              isTabResolved ? (
                                <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-600 shadow-2xs" />
                              ) : (
                                <span className="h-2 w-2 shrink-0 rounded-full bg-indigo-600 shadow-2xs" />
                              )
                            ) : tab.impact_level === "sin_cambio" ? (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-slate-300" />
                            ) : isTabResolved ? (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-600 shadow-2xs" />
                            ) : (
                              <span className="h-2 w-2 shrink-0 rounded-full bg-amber-500 shadow-2xs" />
                            )}
                            <span className="truncate">{tab.label}</span>
                          </div>

                          <div className="shrink-0">
                            {tab.impact_level === "sin_cambio" ? (
                              <span className="text-[10px] text-slate-500 font-normal bg-slate-200/70 px-2 py-0.5 rounded-full">
                                Sin cambios
                              </span>
                            ) : isTabResolved ? (
                              <span className="text-[10px] font-semibold text-emerald-800 bg-emerald-100/90 px-2 py-0.5 rounded-full border border-emerald-200/60 flex items-center gap-1">
                                <Check className="h-3 w-3 text-emerald-600" /> listo
                              </span>
                            ) : (
                              <span className="text-[10px] font-semibold text-amber-900 bg-amber-100/90 px-2 py-0.5 rounded-full border border-amber-200/60 flex items-center gap-1">
                                <AlertCircle className="h-3 w-3 text-amber-800 shrink-0" /> {tPend}{" "}
                                pend.
                              </span>
                            )}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Specifications Tree Group */}
                <div>
                  <div className="flex items-center justify-between text-[11px] font-semibold text-slate-700 uppercase tracking-wider mb-1 px-1">
                    <div className="flex items-center gap-1.5">
                      <FolderTree className="h-3 w-3 text-indigo-600" />
                      <span>Especificaciones</span>
                    </div>
                    {specs && specs.length > 0 && (
                      <span className="text-[10px] text-slate-500 font-normal">
                        {impactedSpecsCount}/{specs.length} impactadas
                      </span>
                    )}
                  </div>

                  {specs && specs.length > 0 ? (
                    <div className="space-y-1">
                      {specs.map((spec) => {
                        const isExpanded = !!expandedSpecs[spec.id];
                        const specImpacts = phaseTabs.filter((t) => t.spec_id === spec.id);
                        let specPendingTotal = 0;
                        let specChangesTotal = 0;
                        specImpacts.forEach((si) => {
                          const siChanges = si.changes || [];
                          specChangesTotal += siChanges.length;
                          const sDecMap = decisions[si.key] || {};
                          let sAcc = 0;
                          let sRej = 0;
                          siChanges.forEach((_, idx) => {
                            const dec = sDecMap[idx] || "pending";
                            if (dec === "accepted") sAcc++;
                            else if (dec === "rejected") sRej++;
                          });
                          specPendingTotal += Math.max(0, siChanges.length - sAcc - sRej);
                        });

                        return (
                          <div
                            key={spec.id}
                            className="rounded-lg bg-slate-100/40 p-0.5 border border-slate-200/50"
                          >
                            {/* Spec Node Header */}
                            <button
                              onClick={() => toggleSpecExpand(spec.id)}
                              className="w-full flex items-center justify-between gap-1.5 px-2 py-1 text-[11px] font-medium text-slate-800 hover:bg-slate-200/50 rounded transition-colors cursor-pointer text-left"
                            >
                              <div className="flex items-center gap-1.5 min-w-0">
                                {isExpanded ? (
                                  <ChevronDown className="h-3 w-3 text-slate-400 shrink-0" />
                                ) : (
                                  <ChevronRight className="h-3 w-3 text-slate-400 shrink-0" />
                                )}
                                <span className="truncate font-medium" title={spec.name}>
                                  {spec.name}
                                </span>
                              </div>

                              <div className="shrink-0">
                                {specChangesTotal > 0 ? (
                                  specPendingTotal > 0 ? (
                                    <span className="text-[9px] font-semibold text-amber-900 bg-amber-100/90 px-2 py-0.5 rounded-full border border-amber-200/60 flex items-center gap-1">
                                      <AlertCircle className="h-2.5 w-2.5 text-amber-800 shrink-0" />{" "}
                                      {specPendingTotal} pend.
                                    </span>
                                  ) : (
                                    <span className="text-[9px] font-semibold text-emerald-800 bg-emerald-100/90 px-2 py-0.5 rounded-full border border-emerald-200/60 flex items-center gap-1">
                                      <Check className="h-2.5 w-2.5 text-emerald-600" /> listo
                                    </span>
                                  )
                                ) : (
                                  <span className="text-[9px] text-slate-400 font-normal">
                                    Sin cambios
                                  </span>
                                )}
                              </div>
                            </button>

                            {/* Spec Subphases Tree */}
                            {isExpanded && (
                              <div className="pl-3.5 pr-1 py-0.5 space-y-0.5 border-l border-indigo-200 ml-2.5 mt-0.5">
                                {specSubphaseKeys.map((subKey) => {
                                  const matchingTabKey = `${subKey}_${spec.id}`;
                                  const subTab = phaseTabs.find((t) => t.key === matchingTabKey);
                                  const isSubActive = activePhaseKey === matchingTabKey;
                                  const subLabel = SUBPHASE_LABELS[subKey] || subKey;

                                  const subChanges = subTab?.changes || [];
                                  const subDecisionsMap = subTab ? decisions[subTab.key] || {} : {};
                                  let subAcc = 0;
                                  let subRej = 0;
                                  subChanges.forEach((_, idx) => {
                                    const dec = subDecisionsMap[idx] || "pending";
                                    if (dec === "accepted") subAcc++;
                                    else if (dec === "rejected") subRej++;
                                  });
                                  const subPend = Math.max(0, subChanges.length - subAcc - subRej);

                                  return (
                                    <button
                                      key={subKey}
                                      onClick={() => {
                                        if (subTab) {
                                          setActivePhaseKey(subTab.key);
                                        }
                                      }}
                                      className={`w-full flex items-center justify-between px-2 py-0.5 rounded text-[10px] transition-all ${
                                        isSubActive
                                          ? "bg-white text-indigo-950 font-semibold shadow-2xs border border-indigo-200"
                                          : subTab
                                            ? "hover:bg-slate-200/50 text-slate-700 font-normal cursor-pointer"
                                            : "text-slate-400 cursor-default opacity-75 font-normal"
                                      }`}
                                    >
                                      <div className="flex items-center gap-1.5 min-w-0">
                                        <span
                                          className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                                            subChanges.length > 0
                                              ? subPend > 0
                                                ? "bg-amber-500"
                                                : "bg-emerald-600"
                                              : "bg-slate-300"
                                          }`}
                                        />
                                        <span className="truncate">{subLabel}</span>
                                      </div>

                                      {subTab && subChanges.length > 0 ? (
                                        subPend > 0 ? (
                                          <span className="text-[9px] font-semibold text-amber-900 bg-amber-100 px-1.5 py-0.2 rounded-full border border-amber-200/60 flex items-center gap-0.5">
                                            <AlertCircle className="h-2.5 w-2.5 text-amber-800 shrink-0" />{" "}
                                            {subPend} pend.
                                          </span>
                                        ) : (
                                          <span className="text-[9px] font-semibold text-emerald-800 bg-emerald-100 px-1.5 py-0.2 rounded-full border border-emerald-200/60 flex items-center gap-0.5">
                                            <Check className="h-2.5 w-2.5 text-emerald-600" /> listo
                                          </span>
                                        )
                                      ) : (
                                        <span className="text-[9px] text-slate-400">—</span>
                                      )}
                                    </button>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="p-2 rounded-lg bg-slate-100 text-[10px] text-slate-500 italic font-normal">
                      Las especificaciones detalladas se estructuran a partir del Roadmap Maestro.
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* ── Distinct Draggable Separator between Top & Bottom Half ── */}
            <div
              onMouseDown={startVerticalDrag}
              className="h-2.5 bg-slate-200/90 hover:bg-indigo-300 border-y border-slate-300/80 cursor-row-resize flex items-center justify-center transition-colors group select-none shrink-0"
              title="Arrastrar para ajustar altura de paneles"
            >
              <GripHorizontal className="h-3 w-3 text-slate-400 group-hover:text-indigo-700" />
            </div>

            {/* Bottom Half: Changes List of Active Phase */}
            <div className="flex-1 min-h-[120px] flex flex-col bg-white overflow-hidden">
              <div className="px-3.5 py-2 border-b border-slate-200/80 bg-slate-50/90 flex items-center justify-between shrink-0">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 uppercase tracking-wider">
                  <Sparkles className="h-3 w-3 text-indigo-600" />
                  <span>Cambios en esta fase</span>
                </div>
                <span className="text-[10px] font-semibold text-slate-600 bg-slate-100 px-1.5 py-0.2 rounded-full border border-slate-200">
                  {activeChanges.length}
                </span>
              </div>

              <div className="flex-1 overflow-y-auto p-2 space-y-1 custom-thin-scroll">
                {activeChanges.length === 0 ? (
                  <div className="flex flex-col items-center justify-center h-full text-center p-3 text-slate-400">
                    <CheckCircle2 className="h-5 w-5 text-emerald-500 mb-1" />
                    <span className="text-[11px] font-medium text-slate-600">
                      Sin modificaciones en esta fase
                    </span>
                    <span className="text-[10px] text-slate-400 mt-0.5 font-normal">
                      Esta sección se mantiene alineada con el documento actual.
                    </span>
                  </div>
                ) : (
                  activeChanges.map((c, i) => {
                    const dec = activeDecisionsMap[i] || "pending";
                    const isAcc = dec === "accepted";
                    const isRej = dec === "rejected";

                    const actionTag =
                      c.action === "add" ? "ADD" : c.action === "delete" ? "DEL" : "EDIT";
                    const actionBadgeClass =
                      c.action === "add"
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : c.action === "delete"
                          ? "bg-rose-50 text-rose-700 border-rose-200"
                          : "bg-indigo-50 text-indigo-700 border-indigo-200";

                    return (
                      <button
                        key={i}
                        onClick={() => handleScrollToChange(i)}
                        className={`w-full flex items-start gap-2 p-1.5 rounded-lg border text-left transition-all cursor-pointer shadow-2xs ${
                          isAcc
                            ? "bg-emerald-50/50 border-emerald-200 text-emerald-950"
                            : isRej
                              ? "bg-rose-50/50 border-rose-200 text-rose-950 opacity-75"
                              : "bg-white hover:bg-slate-50 border-slate-200 text-slate-800"
                        }`}
                        title="Hacer clic para ir directamente al bloque en el editor"
                      >
                        <span
                          className={`inline-block px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase shrink-0 border ${actionBadgeClass}`}
                        >
                          {actionTag}
                        </span>

                        <div className="flex-1 min-w-0">
                          <div
                            className={`text-[11px] font-medium truncate ${
                              isRej ? "line-through text-rose-800" : "text-slate-900"
                            }`}
                          >
                            {c.section}
                          </div>
                          {c.detail && (
                            <div className="text-[10px] text-slate-500 truncate font-normal">
                              {c.detail}
                            </div>
                          )}
                        </div>

                        <div className="shrink-0 pt-0.5">
                          {isAcc ? (
                            <span className="text-emerald-700 font-bold text-xs">✓</span>
                          ) : isRej ? (
                            <span className="text-rose-700 font-bold text-xs">✕</span>
                          ) : (
                            <span className="h-1.5 w-1.5 rounded-full bg-amber-500 inline-block animate-pulse" />
                          )}
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          </aside>

          {/* ── Distinct Draggable Vertical Separator between Sidebar and Main Content ── */}
          <div
            onMouseDown={startHorizontalDrag}
            className="w-1.5 bg-slate-200/90 hover:bg-indigo-400 cursor-col-resize flex items-center justify-center transition-colors group select-none shrink-0"
            title="Arrastrar para ajustar ancho del panel lateral"
          >
            <GripVertical className="h-3 w-3 text-slate-400 group-hover:text-indigo-800" />
          </div>

          {/* ── Right Content Area: Comparison Viewer ── */}
          <main className="flex-1 min-w-0 flex flex-col overflow-hidden bg-slate-50/20">
            {/* Top Subheader: Active Phase Metrics & Bulk Actions */}
            {!isNoChange && activeChanges.length > 0 && (
              <div className="border-b border-slate-200/80 bg-white px-5 py-2 flex items-center justify-between gap-4 shrink-0 text-xs shadow-2xs">
                <div className="flex items-center gap-2 text-slate-800 min-w-0">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
                  <span className="font-semibold text-slate-900 truncate">
                    Secciones Afectadas ({activePhase.label}):
                  </span>
                  <span className="text-[11px] text-slate-500 font-normal shrink-0">
                    ({activeAcceptedCount} Aceptados · {activeRejectedCount} Rechazados ·{" "}
                    <span
                      className={
                        activePendingCount > 0 ? "font-semibold text-amber-600" : "text-slate-500"
                      }
                    >
                      {activePendingCount} Pendientes
                    </span>
                    )
                  </span>
                </div>

                {/* Bulk Actions for Active Phase */}
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => handleAcceptAllInPhase(activePhase.key)}
                    className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-600 hover:text-white font-medium transition cursor-pointer text-[11px] shadow-2xs"
                  >
                    <CheckCheck className="h-3 w-3" /> Aceptar Todos en esta fase
                  </button>
                  <button
                    onClick={() => handleRejectAllInPhase(activePhase.key)}
                    className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-50 text-rose-800 border border-rose-200 hover:bg-rose-600 hover:text-white font-medium transition cursor-pointer text-[11px] shadow-2xs"
                  >
                    <Ban className="h-3 w-3" /> Rechazar Todos en esta fase
                  </button>
                </div>
              </div>
            )}

            {/* Main Diff Content */}
            <div className="flex-1 overflow-hidden">
              {isNoChange ? (
                /* No changes needed view */
                <div className="flex flex-col h-full overflow-hidden bg-white">
                  <div className="bg-slate-100/70 border-b border-slate-200 px-6 py-2.5 text-xs font-semibold text-slate-700 flex items-center justify-between shrink-0">
                    <div className="flex items-center gap-2 text-slate-700">
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      <span>Contenido Actual de {activePhase.label} — Sin Cambios Necesarios</span>
                    </div>
                    <span className="text-[10px] text-slate-500 font-normal bg-slate-200/70 px-2 py-0.5 rounded">
                      Evaluado por IA como Compatible
                    </span>
                  </div>

                  {activePhase.reasoning && (
                    <div className="bg-slate-50 border-b border-slate-200/70 px-6 py-2 text-xs text-slate-600 italic font-normal">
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
                /* Split-View Side by Side */
                <div className="grid h-full grid-cols-[1fr_auto_1fr] overflow-hidden">
                  {/* Left Pane: Current Version */}
                  <div className="flex flex-col h-full overflow-hidden bg-white">
                    <div className="bg-slate-100/70 border-b border-slate-200/80 px-5 py-2 text-xs font-semibold text-slate-700 flex items-center justify-between shrink-0">
                      <div className="flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-slate-400" />
                        <span className="font-semibold text-slate-800">
                          Versión Actual ({activePhase.label})
                        </span>
                      </div>
                      <span className="text-[10px] text-slate-500 font-normal bg-slate-200/70 px-2 py-0.2 rounded">
                        Base de Datos
                      </span>
                    </div>
                    <div
                      ref={leftPaneRef}
                      onScroll={handleScrollLeft}
                      className="flex-1 overflow-y-auto p-6 sm:p-8 kosmo-scroll"
                    >
                      <div
                        className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                        dangerouslySetInnerHTML={{ __html: leftHtml }}
                      />
                    </div>
                  </div>

                  {/* Center Divider */}
                  <div className="w-[3px] bg-slate-200/90 relative flex items-center justify-center shrink-0">
                    <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 left-1/2 z-10 grid h-6 w-6 place-items-center rounded-full bg-white border border-slate-300 shadow-xs text-slate-500">
                      <ArrowLeftRight className="h-3 w-3 text-indigo-600" />
                    </div>
                  </div>

                  {/* Right Pane: Proposed Version with Inline Action Controls */}
                  <div className="flex flex-col h-full overflow-hidden bg-white">
                    <div className="bg-emerald-50/50 border-b border-emerald-100/80 px-5 py-2 text-xs font-semibold text-emerald-950 flex items-center justify-between shrink-0">
                      <div className="flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-emerald-600" />
                        <span className="font-semibold text-emerald-950">
                          Versión Propuesta ({activePhase.label})
                        </span>
                      </div>
                    </div>

                    <div
                      ref={rightPaneRef}
                      onScroll={handleScrollRight}
                      onClick={handleRightPaneClick}
                      className="flex-1 overflow-y-auto p-6 sm:p-8 kosmo-scroll"
                    >
                      <div
                        className="markdown-body prose max-w-none text-slate-800 text-sm leading-relaxed"
                        dangerouslySetInnerHTML={{ __html: rightHtml }}
                      />
                    </div>
                  </div>
                </div>
              ) : (
                /* Full Markdown Preview */
                <div className="h-full overflow-y-auto p-8 w-full kosmo-scroll">
                  <div className="mb-6 p-3.5 bg-indigo-50/70 border border-indigo-200/80 rounded-xl text-xs font-medium text-indigo-900 flex items-center gap-2.5 shadow-2xs">
                    <Eye className="h-4 w-4 shrink-0 text-indigo-600" />
                    <span>
                      Vista previa del documento {activePhase.label} con los cambios aceptados.
                    </span>
                  </div>
                  <div
                    className="markdown-body prose max-w-none bg-white p-8 rounded-2xl border border-slate-200/90 shadow-sm w-full"
                    dangerouslySetInnerHTML={{
                      __html: formatToHtml(activePhase.proposed_content),
                    }}
                  />
                </div>
              )}
            </div>
          </main>
        </div>

        {/* Footer Actions & Gatekeeping Button */}
        <div className="flex items-center justify-between border-t border-slate-200/80 bg-slate-50/95 px-5 py-2.5 shrink-0">
          <button
            onClick={() => {
              if (onDiscard) onDiscard(proposal);
              onClose();
            }}
            className="flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50/80 px-3.5 py-1.5 text-xs font-medium text-rose-700 shadow-2xs hover:bg-rose-600 hover:text-white hover:border-rose-600 transition-all duration-200 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" /> Descartar Toda la Propuesta
          </button>

          <div className="flex items-center gap-3">
            {!isAllGlobalResolved ? (
              <div className="flex items-center gap-2.5">
                <span className="text-xs text-amber-700 font-medium bg-amber-50 border border-amber-200/80 px-2.5 py-1 rounded-lg flex items-center gap-1.5">
                  <AlertCircle className="h-3.5 w-3.5 text-amber-600 animate-pulse" />
                  Resuelve todos los cambios en el texto ({totalPendingGlobal} pendientes)
                </span>
                <button
                  disabled
                  className="flex items-center gap-1.5 rounded-xl bg-slate-200 px-5 py-2 text-xs font-semibold text-slate-400 shadow-none cursor-not-allowed opacity-80"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Aplicar Propuesta Final
                </button>
              </div>
            ) : (
              <button
                onClick={handleFinalApplySubmit}
                className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 active:scale-98 transition-all duration-150 cursor-pointer"
              >
                <Check className="h-3.5 w-3.5" />
                Aplicar Propuesta Final ({totalAcceptedGlobal} Aceptados / {totalRejectedGlobal}{" "}
                Rechazados)
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
